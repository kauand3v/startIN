"""Waiting runs, operations, revoked approvals and repeated requests over HTTP.
Agents call tools through a scripted model; tools are fakes."""

import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.agents import AgentRegistry, LLMAgent
from app.memory import SQLiteRunStore
from app.orchestration import OrchestrationSettings, Orchestrator, Planner
from app.tools import OperationJournal, ToolAccess, ToolError
from tests.runtime.conftest import ScriptedClient
from tests.runtime.test_tool_agent import tool_reply
from tests.test_auth_api import World as AuthWorld
from tests.test_auth_api import bearer, wait
from tests.tools.conftest import EchoTool, make_executor

RUNS, APPROVALS, OPERATIONS = "/api/v1/runs", "/api/v1/approvals", "/api/v1/operations"
BODY = {"objective": "Send it", "agent": "analyst"}


class World(AuthWorld):
    def __init__(self, tmp_path, replies=None, *, held=True, behaviour=None):
        super().__init__(tmp_path)
        self.send = EchoTool("crm.send", access=ToolAccess.WRITE, behaviour=behaviour)
        self.executor = make_executor(
            [self.send],
            {"analyst": ["crm.*"]},
            approvals=self.approvals,
            overrides={"crm.send": held},
        )
        self.executor.audit = self.audit
        self.executor.metrics = self.metrics
        self.executor.operations = OperationJournal(self.db)
        self.approvals.operations = self.executor.operations
        self.executor.requester_check = self.keys.refused
        self.model = ScriptedClient(replies or [tool_reply(("crm__send", {"text": "hi"})), "Sent."])
        agent = LLMAgent("analyst", "d", "p", self.model, toolbox=self.executor.toolbox("analyst"))
        self.orchestrator = Orchestrator(
            AgentRegistry([agent]),
            Planner(ScriptedClient()),
            settings=OrchestrationSettings(review_results=False),
            store=SQLiteRunStore(self.db),
            audit=self.audit,
            metrics=self.metrics,
        )
        self.member = self.keys.create("acme", "mia", role="member")
        self.viewer = self.keys.create("acme", "vic", role="viewer")
        self.approver = self.keys.create("acme", "april", role="approver")

    def waiting(self, c, key=None):
        key = key or self.member
        run = c.post(RUNS, json=BODY, headers=bearer(key)).json()
        return wait(c, run["id"], bearer(key), ("waiting",))


@pytest.fixture
def make(tmp_path):
    worlds = []

    def factory(*args, **kwargs):
        worlds.append(World(tmp_path, *args, **kwargs))
        return worlds[-1]

    yield factory
    for world in worlds:
        world.db.close()


async def lost(arguments):
    raise ToolError("connection lost")


# --- Waiting and going on -------------------------------------------------------


def test_a_run_waits_and_goes_on_by_itself_once_approved(make):
    world = make()
    with world.client() as c:
        run = world.waiting(c)
        (approval_id,) = run["approval_requests"]
        assert run["waiting_for"] == [
            {
                "task_id": "task-1",
                "tool": "crm.send",
                "operation_id": run["tasks"][0]["tool_calls"][0]["operation_id"],
                "approval_id": approval_id,
                "reason": "approval",
            }
        ]
        resumed = c.post(f"{RUNS}/{run['id']}/resume", headers=bearer(world.member))
        approved = c.post(f"{APPROVALS}/{approval_id}/approve", headers=bearer(world.approver))
        done = wait(c, run["id"], bearer(world.member))
        again = c.post(f"{APPROVALS}/{approval_id}/approve", headers=bearer(world.approver))
        metrics = world.metrics.registry.get_sample_value

    assert resumed.status_code == 409 and "status waiting" in resumed.json()["detail"]
    assert approved.json()["status"] == "executed"
    assert done["status"] == "completed" and done["output"] == "Sent."
    assert again.status_code == 409 and len(world.send.calls) == 1
    assert metrics("koreai_runs_total", {"status": "completed"}) == 1
    # Nothing internal is served.
    assert not {"trace", "request_key", "request_digest", "reply_to"} & set(done)


def test_a_waiting_run_does_not_use_up_the_limit_and_can_be_cancelled(make):
    world = make(
        [tool_reply(("crm__send", {"text": "a"})), tool_reply(("crm__send", {"text": "b"}))]
    )
    with world.client(runs_max_active_per_tenant=1, runs_api_max_active=1) as c:
        first, second = world.waiting(c), world.waiting(c)
        cancelled = c.post(f"{RUNS}/{first['id']}/cancel", headers=bearer(world.member))
        approval = c.get(
            f"{APPROVALS}/{first['approval_requests'][0]}", headers=bearer(world.member)
        ).json()
    assert second["status"] == "waiting"
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert (approval["status"], approval["decided_by"]) == ("revoked", "system")
    assert world.send.calls == []


def test_a_revoked_request_does_not_run_and_the_run_goes_on(make):
    world = make()
    with world.client() as c:
        run = world.waiting(c)
        url = f"{APPROVALS}/{run['approval_requests'][0]}/revoke"
        by_member = c.post(url, headers=bearer(world.member))
        by_other_tenant = c.post(url, headers=bearer(world.bob))
        revoked = c.post(url, json={"reason": "wrong contact"}, headers=bearer(world.approver))
        again = c.post(url, headers=bearer(world.approver))
        done = wait(c, run["id"], bearer(world.member))
    assert (by_member.status_code, by_other_tenant.status_code) == (403, 404)
    assert revoked.json()["status"] == "revoked" and revoked.json()["reason"] == "wrong contact"
    assert revoked.json()["decided_by"] == f"key:{world.approver.key.id}"
    assert again.status_code == 409
    assert done["status"] == "completed" and world.send.calls == []


def test_nobody_approves_their_own_run_with_a_second_person(make):
    world = make()
    world.approvals.second_person = True
    with world.client() as c:
        run = world.waiting(c, world.alice)
        url = f"{APPROVALS}/{run['approval_requests'][0]}/approve"
        own = c.post(url, headers=bearer(world.alice))
        other = c.post(url, headers=bearer(world.approver))
    assert own.status_code == 403 and "someone other than who started" in own.json()["detail"]
    assert other.json()["status"] == "executed" and len(world.send.calls) == 1


def test_a_revoked_key_gets_nothing_more_done(make):
    world = make()
    with world.client() as c:
        run = world.waiting(c)
        world.keys.revoke(world.member.key.id)
        approved = c.post(
            f"{APPROVALS}/{run['approval_requests'][0]}/approve", headers=bearer(world.approver)
        ).json()
        done = wait(c, run["id"], bearer(world.viewer))
    assert approved["status"] == "failed"
    assert approved["error"] == "not run: the API key that asked for it is revoked"
    assert done["status"] == "failed" and world.send.calls == []


def test_only_known_active_keys_get_work_done(make):
    keys = make().keys
    issued = keys.create("acme", "temp", role="member")
    actor = f"key:{issued.key.id}"
    assert keys.refused(actor) is None
    keys.revoke(issued.key.id)
    assert keys.refused(actor) == "the API key that asked for it is revoked"
    assert keys.refused("key:000000000000") == "the API key that asked for it is unknown"
    # Those that are not keys cannot be looked up here.
    assert keys.refused("slack:U1") is keys.refused("shared-key") is None

    keys.get = None  # and one that cannot be read is refused
    assert "could not be checked" in keys.refused(actor)


# --- Operations --------------------------------------------------------------------


def test_an_action_in_doubt_is_listed_and_settled_by_a_person(make):
    world = make(held=False, behaviour=lost)
    with world.client() as c:
        run = world.waiting(c)
        (listed,) = c.get(
            OPERATIONS, params={"status": "needs_review"}, headers=bearer(world.viewer)
        ).json()
        url = f"{OPERATIONS}/{listed['id']}"
        detail = c.get(url, headers=bearer(world.viewer)).json()
        body = {"outcome": "done", "note": "found it in the CRM"}
        by_member = c.post(f"{url}/resolve", json=body, headers=bearer(world.member))
        invalid = c.post(f"{url}/resolve", json={"outcome": "retry"}, headers=bearer(world.alice))
        resolved = c.post(f"{url}/resolve", json=body, headers=bearer(world.approver))
        again = c.post(f"{url}/resolve", json=body, headers=bearer(world.approver))
        done = wait(c, run["id"], bearer(world.member))

    assert run["waiting_for"][0]["reason"] == "review"
    assert (listed["tool"], listed["run_id"], listed["attempts"]) == ("crm.send", run["id"], 1)
    assert [e["to_status"] for e in detail["events"]] == [
        "not_started",
        "in_progress",
        "unknown",
        "needs_review",
    ]
    assert (by_member.status_code, invalid.status_code) == (403, 422)
    assert resolved.json()["status"] == "completed"
    assert resolved.json()["resolved_by"] == f"key:{world.approver.key.id}"
    assert again.status_code == 409
    assert done["status"] == "completed" and len(world.send.calls) == 1
    doubts = world.metrics.registry.get_sample_value(
        "koreai_operations_in_doubt_total", {"tool": "crm.send"}
    )
    assert doubts == 1


def test_operations_belong_to_their_tenant(make):
    world = make()
    with world.client() as c:
        run = world.waiting(c)
        operation_id = run["waiting_for"][0]["operation_id"]
        ours = c.get(OPERATIONS, params={"run_id": run["id"]}, headers=bearer(world.alice)).json()
        theirs = c.get(OPERATIONS, headers=bearer(world.bob)).json()
        read = c.get(f"{OPERATIONS}/{operation_id}", headers=bearer(world.bob))
        settle = c.post(
            f"{OPERATIONS}/{operation_id}/resolve",
            json={"outcome": "done"},
            headers=bearer(world.bob),
        )
        own = c.post(
            f"{OPERATIONS}/{operation_id}/resolve",
            json={"outcome": "done"},
            headers=bearer(world.alice),
        )
        missing = c.get(f"{OPERATIONS}/nope", headers=bearer(world.alice))
        anonymous = c.get(OPERATIONS)
    assert [o["id"] for o in ours] == [operation_id] and theirs == []
    assert read.status_code == settle.status_code == missing.status_code == 404
    # Resolving is not a way to skip the approval of an action nobody sent.
    assert own.status_code == 409 and anonymous.status_code == 401
    assert world.send.calls == []


# --- The same request again -----------------------------------------------------------


def start(c, key, idempotency_key, **body):
    return c.post(
        RUNS, json=BODY | body, headers=bearer(key) | {"Idempotency-Key": idempotency_key}
    )


def test_the_same_request_again_gets_the_same_run(make):
    world = make(["One.", "Two."])
    with world.client() as c:
        first = start(c, world.member, "abc")
        wait(c, first.json()["id"], bearer(world.member))
        again = start(c, world.member, "abc")
        different = start(c, world.member, "abc", objective="Something else")
        listed = c.get(RUNS, headers=bearer(world.member)).json()
    assert first.status_code == again.status_code == 202
    assert first.json()["id"] == again.json()["id"] and len(listed) == 1
    assert "Idempotent-Replayed" not in first.headers
    assert again.headers["Idempotent-Replayed"] == "true"
    assert again.json()["status"] == "completed"
    assert different.status_code == 422 and "another request" in different.json()["detail"]


def test_two_requests_at_once_with_images_start_one_run(make, monkeypatch):
    """Images are looked up while other requests are served: both find no run yet."""
    both = asyncio.Barrier(2)

    async def meet(*args, **kwargs):
        await both.wait()
        return []

    monkeypatch.setattr("app.api.routes.runs.resolve_attachments", meet)
    world = make(["One.", "Two."])
    with world.client(runs_api_max_active=1) as c, ThreadPoolExecutor(2) as pool:
        answers = list(
            pool.map(lambda _: start(c, world.member, "abc", attachments=["a" * 32]), range(2))
        )
        wait(c, answers[0].json()["id"], bearer(world.member))
        listed = c.get(RUNS, headers=bearer(world.member)).json()
    assert [r.status_code for r in answers] == [202, 202] and len(listed) == 1
    assert {r.json()["id"] for r in answers} == {listed[0]["id"]}
    assert sorted(r.headers.get("Idempotent-Replayed", "") for r in answers) == ["", "true"]


def test_a_key_belongs_to_who_used_it(make):
    world = make(["One.", "Two.", "Three."])
    with world.client() as c:
        ids = {start(c, key, "abc").json()["id"] for key in (world.member, world.alice, world.bob)}
        assert len(ids) == 3
        for key in (world.member, world.bob):
            for run_id in ids & {r["id"] for r in c.get(RUNS, headers=bearer(key)).json()}:
                wait(c, run_id, bearer(key))


def test_a_refused_request_does_not_use_up_its_key(make):
    world = make(["One."])
    with world.client(runs_max_active_per_tenant=1) as c:
        world.orchestrator.accepting = False
        refused = start(c, world.member, "abc")
        world.orchestrator.accepting = True
        accepted = start(c, world.member, "abc")
        wait(c, accepted.json()["id"], bearer(world.member))
    assert refused.status_code == 503 and accepted.status_code == 202
    assert "Idempotent-Replayed" not in accepted.headers


def test_a_key_is_remembered_after_a_restart(make):
    world = make(["One."])
    with world.client() as c:
        first = start(c, world.member, "abc").json()
        wait(c, first["id"], bearer(world.member))
    world.orchestrator.store = SQLiteRunStore(world.db)
    world.orchestrator.accepting = True
    with world.client() as c:
        assert start(c, world.member, "abc").json()["id"] == first["id"]


def test_the_key_itself_is_not_stored(make):
    world = make(["One."])
    with world.client() as c:
        run = start(c, world.member, "my-idempotency-key").json()
        wait(c, run["id"], bearer(world.member))
    rows = world.db.query("SELECT request_key, data FROM runs")
    assert all("my-idempotency-key" not in str(tuple(row)) for row in rows)


# --- Compatibility ----------------------------------------------------------------------


def test_the_openapi_has_the_new_contract(make):
    with make().client() as c:
        spec = c.get("/openapi.json").json()
    paths, schemas = spec["paths"], spec["components"]["schemas"]
    for path, method in (
        ("/api/v1/approvals/{approval_id}/revoke", "post"),
        ("/api/v1/operations", "get"),
        ("/api/v1/operations/{operation_id}", "get"),
        ("/api/v1/operations/{operation_id}/resolve", "post"),
    ):
        assert method in paths[path]
    headers = [p["name"] for p in paths["/api/v1/runs"]["post"]["parameters"]]
    assert "Idempotency-Key" in [h.title() for h in headers] or "idempotency-key" in headers
    assert "waiting" in schemas["RunStatus"]["enum"] and "waiting" in schemas["TaskStatus"]["enum"]
    assert "unknown" in schemas["ToolCallStatus"]["enum"]
    assert "revoked" in schemas["ApprovalStatus"]["enum"]
    # A client written for the previous version sends the same requests.
    assert "idempotency_key" not in schemas["RunRequest"]["properties"]
