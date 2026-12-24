"""Agent governance over HTTP: who sees which agents, suspending them for one's
own tenant only, and what a run and the usage say afterwards. Agents, tools and
the LLM are fakes, so nothing calls a model or the network."""

import asyncio

import pytest

from app.agents import AgentRegistry, LLMAgent
from app.governance import ALL_TENANTS
from app.security.tenants import TenantPermissions
from app.tools import ToolAccess
from tests.governance.conftest import definition, governance, grant
from tests.runtime.conftest import FakeAgent, ScriptedClient
from tests.test_auth_api import World, bearer, wait
from tests.tools.conftest import EchoTool, call, context, make_executor

AGENTS = "/api/v1/agents"
SEND = {"tools": ["crm.send"], "arguments": {"text": ["hello"]}}


class GovernedWorld(World):
    """``World`` with an agent policy, and a tool that belongs to globex."""

    def __init__(self, tmp_path, agents=None):
        super().__init__(tmp_path)
        self.policy = governance(agents, db=self.db, audit=self.audit)
        self.private = EchoTool("vault.read")
        self.private.tenant_id = "globex"
        self.executor = make_executor(
            [self.send, self.private],
            {"analyst": ["crm.*", "vault.*"]},
            approvals=self.approvals,
        )
        self.executor.audit = self.audit
        self.executor.agent_policy = self.policy
        analyst = LLMAgent(
            "analyst",
            "Analyses. Tools: every tool of every tenant",
            "You analyse.",
            ScriptedClient(handler=lambda r: "done"),
            toolbox=self.executor.toolbox("analyst"),
            planner_description="Analyses.",
        )
        self.orchestrator.agents = AgentRegistry([analyst, FakeAgent("creative")])
        self.orchestrator.governance = self.policy
        self.viewer = self.keys.create("acme", "vic", role="viewer")
        self.approver = self.keys.create("acme", "april", role="approver")

    def factory(self, settings):
        services = super().factory(settings)
        services.governance = self.policy
        return services


@pytest.fixture
def make_world(tmp_path):
    worlds = []

    def make(agents=None):
        worlds.append(GovernedWorld(tmp_path, agents))
        return worlds[-1]

    yield make
    for world in worlds:
        world.db.close()


def start(c, key, agent="analyst"):
    return c.post("/api/v1/runs", json={"objective": "o", "agent": agent}, headers=bearer(key))


def suspend(c, key, agent="analyst", reason="odd notes"):
    return c.post(f"{AGENTS}/{agent}/suspend", json={"reason": reason}, headers=bearer(key))


def reinstate(c, key, agent="analyst"):
    return c.post(f"{AGENTS}/{agent}/reinstate", headers=bearer(key))


def test_an_agent_shows_who_it_is_and_what_it_may_do(make_world):
    world = make_world(
        {"analyst": definition(grants=[SEND], data_scope=["conversation"], max_risk="write")}
    )
    with world.client() as c:
        listed = c.get(AGENTS, headers=bearer(world.viewer)).json()
        analyst = c.get(f"{AGENTS}/analyst", headers=bearer(world.viewer)).json()

    assert [a["name"] for a in listed] == ["analyst", "creative"] and listed[0] == analyst
    revision = world.policy.identity("analyst").revision
    assert analyst == {
        "name": "analyst",
        "description": "Analyses.",
        "status": "active",
        "registered": True,
        "version": "1.0.0",
        "revision": revision,
        "owner": "Sales operations",
        "organization": "Example Ltd",
        "purpose": "Keeps the CRM tidy.",
        "environments": ["test"],
        "expires_at": None,
        "data_scope": ["conversation"],
        "max_risk": "write",
        "tools": [
            {
                "name": "crm.send",
                "access": "write",
                "risk": "write",
                "requires_approval": True,
                "limited_arguments": ["text"],  # which values is not said
                "expires_at": None,
            }
        ],
        "suspensions": [],
    }
    creative = listed[1]
    assert (creative["status"], creative["registered"]) == ("agent_not_registered", False)
    assert creative["data_scope"] == [] and creative["tools"] == []


def test_without_a_registry_agents_are_listed_as_not_registered_and_work(make_world):
    world = make_world()
    with world.client() as c:
        analyst = c.get(f"{AGENTS}/analyst", headers=bearer(world.viewer)).json()
        started = start(c, world.alice)
        body = wait(c, started.json()["id"], bearer(world.alice))
    assert (analyst["status"], analyst["registered"]) == ("active", False)
    assert analyst["version"] is analyst["data_scope"] is analyst["max_risk"] is None
    assert [t["name"] for t in analyst["tools"]] == ["crm.send"]
    assert body["status"] == "completed" and body["tasks"][0]["agent_revision"] is None


def test_a_tenant_does_not_see_the_tools_or_agents_of_others(make_world):
    world = make_world()
    world.orchestrator.tenant_permissions = TenantPermissions.model_validate(
        {"tenants": {"acme": {"agents": ["analyst"]}}}
    )
    with world.client() as c:
        acme = c.get(AGENTS, headers=bearer(world.alice))
        globex = c.get(AGENTS, headers=bearer(world.bob)).json()
        hidden = [
            c.get(f"{AGENTS}/creative", headers=bearer(world.alice)),
            suspend(c, world.alice, agent="creative"),
            reinstate(c, world.alice, agent="creative"),
            suspend(c, world.alice, agent="nobody"),
        ]
    assert [a["name"] for a in acme.json()] == ["analyst"] and "vault" not in acme.text
    assert "vault.read" in [t["name"] for t in globex[0]["tools"]]
    assert {(r.status_code, r.json()["detail"]) for r in hidden} == {(404, "agent not found")}
    assert world.policy.store.suspensions() == []


def test_an_admin_suspends_and_reinstates_an_agent_for_the_tenant_only(make_world):
    world = make_world()
    with world.client() as c:
        stopped = suspend(c, world.alice)
        again = suspend(c, world.alice, reason="another reason")
        refused, others = start(c, world.alice), start(c, world.bob)
        creative = start(c, world.alice, agent="creative")
        back = reinstate(c, world.alice)
        allowed = start(c, world.alice)
        nothing = reinstate(c, world.alice)

    actor = f"key:{world.alice.key.id}"
    assert stopped.status_code == again.status_code == 200
    assert stopped.json()["status"] == "agent_suspended"
    (suspension,) = stopped.json()["suspensions"]
    assert (suspension["reason"], suspension["suspended_by"]) == ("odd notes", actor)
    assert not suspension["by_operator"]
    assert again.json()["suspensions"] == [suspension]  # the first one is kept

    assert refused.status_code == 403
    assert refused.json()["detail"] == "agent 'analyst' is suspended"
    assert others.status_code == creative.status_code == 202
    assert back.json()["status"] == "active" and allowed.status_code == 202
    assert (nothing.status_code, nothing.json()["detail"]) == (409, "the agent is not suspended")

    actions = [(e.action, e.actor) for e in world.audit.list(tenant_id="acme", action="agent.")]
    assert actions == [
        ("agent.reinstated", actor),
        ("agent.denied", actor),
        ("agent.suspended", actor),
    ]
    assert world.audit.list(tenant_id="globex", action="agent.") == []


def test_a_tenant_cannot_lift_the_operators_suspension_nor_read_its_reason(make_world):
    world = make_world()
    world.policy.suspend("analyst", scope=ALL_TENANTS, reason="leak at globex", actor="cli")
    with world.client() as c:
        seen = c.get(f"{AGENTS}/analyst", headers=bearer(world.alice))
        refused = reinstate(c, world.alice)
        own = suspend(c, world.alice).json()
        lifted = reinstate(c, world.alice).json()
        run = start(c, world.alice)

    assert seen.json()["status"] == "agent_suspended" and "globex" not in seen.text
    (suspension,) = seen.json()["suspensions"]
    assert suspension["by_operator"] and suspension["suspended_by"] is None
    assert refused.status_code == 409 and "operator" in refused.json()["detail"]
    assert [s["by_operator"] for s in own["suspensions"]] == [True, False]
    assert lifted["status"] == "agent_suspended"  # still, for everyone
    assert run.status_code == 403


def test_only_admins_suspend_and_a_reason_is_needed(make_world):
    world = make_world()
    with world.client() as c:
        for key in (world.viewer, world.approver):
            assert suspend(c, key).status_code == 403
            assert reinstate(c, key).status_code == 403
        assert c.get(AGENTS).status_code == 401
        assert suspend(c, world.alice, reason="").status_code == 422
        assert suspend(c, world.alice, reason="   ").status_code == 422
        assert suspend(c, world.alice, reason="x" * 501).status_code == 422
        other = c.post(
            f"{AGENTS}/analyst/suspend",
            json={"reason": "x", "tenant_id": "globex"},
            headers=bearer(world.alice) | {"X-Tenant-ID": "globex"},
        )
    assert other.status_code == 403  # the key acts for acme
    assert world.policy.store.suspensions() == []


def test_the_shared_key_names_the_tenant_it_suspends_for(make_world):
    world = make_world()
    key = "s" * 40
    with world.client(auth_mode="shared_key", runs_api_key=key) as c:
        without = c.post(
            f"{AGENTS}/analyst/suspend", json={"reason": "x"}, headers={"X-API-Key": key}
        )
        everything = c.get(AGENTS, headers={"X-API-Key": key})
        named = c.post(
            f"{AGENTS}/analyst/suspend",
            json={"reason": "x"},
            headers={"X-API-Key": key, "X-Tenant-ID": "acme"},
        )
    assert without.status_code == 422 and named.status_code == 200
    assert "vault.read" in everything.text
    assert [s.scope for s in world.policy.store.suspensions()] == ["acme"]


def test_a_held_call_of_a_suspended_agent_does_not_run_when_approved(make_world):
    world = make_world({"analyst": definition(grants=[SEND])})
    held = asyncio.run(
        world.executor.call(call("crm__send", text="hello"), context(tenant_id="acme"))
    )
    with world.client() as c:
        suspend(c, world.alice)
        done = c.post(
            f"/api/v1/approvals/{held.approval_id}/approve", headers=bearer(world.approver)
        )
    assert done.status_code == 200
    assert done.json()["status"] == "failed" and "is suspended" in done.json()["error"]
    assert done.json()["agent_revision"] == world.policy.identity("analyst").revision
    assert world.send.calls == []


def test_the_tools_list_names_only_the_agents_that_may_call_each_tool(make_world):
    world = make_world({"analyst": definition(grants=[grant("vault.read")])})
    with world.client() as c:
        (send,) = c.get("/api/v1/tools", headers=bearer(world.alice)).json()
    assert (send["name"], send["agents"]) == ("crm.send", [])
    assert world.send.access is ToolAccess.WRITE
