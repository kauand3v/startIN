"""Runs that wait for a person, go on, fail, are resumed and survive restarts,
without doing any action twice.

:class:`Process` is one server process over a database file; another one over
the same file is what a restart finds (nothing is closed in between, as after
``kill -9``). Models are scripts and tools count what they did."""

import asyncio
import json

import pytest

from app.agents import AgentRegistry, GuardianAgent, KnowledgeAgent, LLMAgent
from app.agents.llm_agent import TOOLS_NOTICE
from app.core.db import SQLiteDatabase
from app.core.llm import LLMError, ProviderUnavailableError, ToolCall
from app.core.llm.errors import error_for_status
from app.knowledge import RetrievedChunk
from app.memory import ConversationStore, SQLiteRunStore
from app.orchestration import (
    Housekeeping,
    InMemoryRunStore,
    OrchestrationSettings,
    Orchestrator,
    Planner,
    RunStatus,
    TaskStatus,
)
from app.security.audit import AuditLog, SQLiteAuditStore
from app.tools import (
    ApprovalConflictError,
    ApprovalPolicy,
    ApprovalService,
    ApprovalStatus,
    Effect,
    OperationJournal,
    OperationStatus,
    Outcome,
    SQLiteApprovalStore,
    ToolAccess,
    ToolError,
    ToolExecutor,
    ToolLimits,
    ToolPermissions,
    ToolRegistry,
)
from tests.governance.conftest import definition, governance, grant
from tests.tools.conftest import Clock, EchoTool

from .conftest import ScriptedClient
from .test_engine_recovery import plan_json
from .test_tool_agent import tool_reply

ALICE, BOB = "key:alice", "key:bob"
BROKEN = LLMError("mock", "bad request")  # not transient: the task fails


def send(text="hi", tool="crm__send"):
    return tool_reply((tool, {"text": text}))


class Process:
    """``held``: whether ``crm.send`` needs approval. ``scripts``: what each
    agent's model answers, in order."""

    def __init__(self, path, *, held=True, tools=None, policy=None, retriever=None, **scripts):
        self.db = SQLiteDatabase(str(path))
        self.send, self.find = tools or (
            EchoTool("crm.send", access=ToolAccess.WRITE),
            EchoTool("crm.find"),
        )
        self.clock = Clock()
        self.audit = AuditLog(SQLiteAuditStore(self.db))
        self.memory = ConversationStore(self.db)
        self.store = SQLiteRunStore(self.db)
        self.approvals = ApprovalService(
            SQLiteApprovalStore(self.db), ttl_seconds=3600, clock=self.clock, audit=self.audit
        )
        self.executor = ToolExecutor(
            ToolRegistry([self.send, self.find]),
            ToolPermissions({"analyst": ["crm.*"], "writer": ["crm.*"]}),
            ApprovalPolicy({"crm.send": held}),
            limits=ToolLimits(retry_backoff_seconds=0),
            guard=GuardianAgent(),
            approvals=self.approvals,
            audit=self.audit,
            operations=OperationJournal(self.db),
            agent_policy=policy,
        )
        self.models = {
            name: ScriptedClient(scripts.get(name, ())) for name in ("planner", "analyst", "writer")
        }
        prompt = f"prompt\n{TOOLS_NOTICE}"
        agents = [
            LLMAgent(name, "d", prompt, self.models[name], toolbox=self.executor.toolbox(name))
            for name in ("analyst", "writer")
        ]
        if retriever is not None:
            agents[0] = KnowledgeAgent(
                "analyst",
                "d",
                prompt,
                self.models["analyst"],
                retriever=retriever,
                toolbox=self.executor.toolbox("analyst"),
            )
        self.told = []
        self.orch = Orchestrator(
            AgentRegistry(agents),
            Planner(self.models["planner"]),
            store=self.store,
            memory=self.memory,
            audit=self.audit,
            governance=policy,
            settings=OrchestrationSettings(
                review_results=False, task_retry_backoff_seconds=0, run_timeout_seconds=30
            ),
        )

        async def listener(run):
            self.told.append(run.status.value)

        self.orch.add_listener(listener)

    # What the server does when it starts, in the same order.
    def recover(self):
        self.executor.recover()
        self.store.recover()
        self.orch.recover()
        return self

    async def housekeeping(self):
        await Housekeeping(self.orch).run_once()
        await self.settle()

    async def settle(self):
        """Until nothing is running."""
        for _ in range(3):
            await asyncio.sleep(0)
        while self.orch.active_runs:  # noqa: ASYNC110 - runs work in the background
            await asyncio.sleep(0.001)
        await asyncio.sleep(0)

    async def start(self, *, agent="analyst", actor=ALICE, **values):
        run = self.orch.submit("o", agent=agent, tenant_id="acme", actor=actor, **values)
        await self.settle()
        return run

    async def resume(self, run, actor=ALICE):
        resumed = self.orch.resume(run, actor=actor)
        await self.settle()
        return resumed

    async def approve(self, run, by=BOB):
        for approval_id in run.approval_requests:
            await self.approvals.approve(approval_id, decided_by=by, tenant_id="acme")
        await self.settle()
        return self.store.get(run.id)

    def the_approval(self, run):
        (approval_id,) = run.approval_requests
        return self.approvals.store.get(approval_id)

    def operations(self):
        found = self.executor.operations.list(tenant_id="acme")
        return [(o.status, o.attempts) for o in reversed(found)]

    def asked(self, agent="analyst"):
        return [request.messages for request, _ in self.models[agent].requests]

    def audited(self, *actions):
        return [
            e.action
            for e in reversed(self.audit.list(tenant_id="acme", limit=1000))
            if e.action in actions
        ]


@pytest.fixture
def path(tmp_path):
    return tmp_path / "app.db"


def statuses(run):
    return [call.status.value for task in run.tasks for call in task.tool_calls]


DONE, DOUBT = (OperationStatus.COMPLETED, 1), (OperationStatus.NEEDS_REVIEW, 1)


# --- Approve, and the run goes on -----------------------------------------------


def test_a_run_waits_for_an_approval_and_goes_on_from_the_same_point(path):
    p = Process(path, analyst=[send(), "Sent."])
    finished = []

    async def on_finish(run):
        finished.append(run.status.value)

    async def go():
        conversation = p.memory.create("acme").id
        run = await p.start(conversation_id=conversation, on_finish=on_finish)

        assert run.status is RunStatus.WAITING and p.send.calls == []
        assert p.orch.active_runs_for("acme") == 0  # it holds no slot
        (wait,) = run.waiting_for
        approval = p.the_approval(run)
        assert (wait.reason, wait.approval_id) == ("approval", approval.id)
        assert wait.operation_id == approval.operation_id
        assert p.memory.messages("acme", conversation) == [] and finished == []
        # The model has not been asked for anything while nobody decided.
        assert len(p.asked()) == 1

        run = await p.approve(run)
        return run, conversation

    run, conversation = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and run.output == "Sent."
    assert p.send.calls == [{"text": "hi"}] and p.operations() == [DONE]
    assert statuses(run) == ["executed"] and run.waiting_for == []
    # One conversation with the model: what it asked for, then what came of it.
    first, second = p.asked()
    assert second[: len(first)] == first
    assert second[-2].tool_calls[0].name == "crm__send"
    assert json.loads(second[-1].content)["status"] == "executed"
    assert run.usage.total_tokens == 30 and run.tasks[0].attempts == 2
    assert run.waited_seconds > 0
    assert p.told == ["waiting", "completed"] and finished == ["completed"]
    assert len(p.memory.messages("acme", conversation)) == 2
    trail = ("run.waiting", "approval.approved", "tool.called", "run.continued")
    assert p.audited(*trail) == [
        "tool.called",  # held
        "run.waiting",
        "approval.approved",
        "tool.called",  # done
        "run.continued",
    ]


@pytest.mark.parametrize("end", ["reject", "revoke", "expire"])
def test_without_the_approval_the_run_goes_on_knowing_it_was_not_done(path, end):
    p = Process(path, analyst=[send(), "Not sent."])

    async def go():
        run = await p.start()
        approval = p.the_approval(run)
        if end == "reject":
            await p.approvals.reject(approval.id, decided_by=BOB, tenant_id="acme")
        elif end == "revoke":
            await p.approvals.revoke(approval.id, revoked_by=BOB, tenant_id="acme")
        else:
            p.clock.advance(3601)
            await p.housekeeping()
        await p.settle()
        return run

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and run.output == "Not sent."
    assert p.send.calls == [] and statuses(run) == ["denied"]
    told = json.loads(p.asked()[-1][-1].content)
    assert told["status"] == "denied" and "error" in told


def test_calls_already_made_in_the_turn_are_not_made_again(path):
    """A read that ran and a write that waits, asked for in one answer."""
    both = tool_reply(("crm__find", {"text": "a"}), ("crm__send", {"text": "b"}))
    p = Process(path, analyst=[both, "Done."])

    async def go():
        run = await p.start()
        assert statuses(run) == ["executed", "pending_approval"]
        return await p.approve(run)

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and statuses(run) == ["executed"] * 2
    assert len(p.find.calls) == len(p.send.calls) == 1
    assert [m.name for m in p.asked()[-1][-2:]] == ["crm__find", "crm__send"]


def test_the_run_goes_on_only_when_every_call_is_decided(path):
    two = tool_reply(("crm__send", {"text": "a"}), ("crm__send", {"text": "b"}))
    p = Process(path, analyst=[two, "Done."])

    async def go():
        run = await p.start()
        first, second = run.approval_requests
        await p.approvals.approve(first, decided_by=BOB, tenant_id="acme")
        await p.settle()
        assert run.status is RunStatus.WAITING
        assert [w.approval_id for w in run.waiting_for] == [second]
        await p.approvals.reject(second, decided_by=BOB, tenant_id="acme")
        await p.settle()
        return run

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and statuses(run) == ["executed", "denied"]
    assert p.send.calls == [{"text": "a"}]


def test_other_tasks_go_on_meanwhile_and_dependent_ones_wait(path):
    plan = plan_json(("t1", "analyst", []), ("t2", "writer", []), ("t3", "writer", ["t1"]))
    p = Process(path, planner=[plan], analyst=[send(), "Sent."], writer=["Aside.", "After."])

    async def go():
        run = await p.start(agent=None)
        assert [t.status.value for t in run.tasks] == ["waiting", "succeeded", "pending"]
        return await p.approve(run)

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED, run.error
    assert [t.output for t in run.tasks] == ["Sent.", "Aside.", "After."]
    assert len(p.asked("writer")) == 2 and "Sent." in p.asked("writer")[1][-1].content
    assert p.send.calls == [{"text": "hi"}]


def test_a_decision_made_while_other_tasks_work_is_not_missed(path):
    """The approval comes before the run had the time to pause."""
    plan = plan_json(("t1", "analyst", []), ("t2", "writer", []))
    p = Process(path, planner=[plan], analyst=[send(), "Sent."])
    release = asyncio.Event()

    async def slow(request, model=None):
        await release.wait()
        return await original(request, model)

    p.models["writer"].replies = ["Aside."]
    original = p.models["writer"].chat
    p.models["writer"].chat = slow

    async def go():
        run = p.orch.submit("o", tenant_id="acme", actor=ALICE)
        while not run.approval_requests:  # noqa: ASYNC110 - the task runs in the background
            await asyncio.sleep(0.001)
        assert run.status is RunStatus.RUNNING
        await p.approvals.approve(run.approval_requests[0], decided_by=BOB, tenant_id="acme")
        release.set()
        await p.settle()
        return run

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and len(p.send.calls) == 1
    assert p.told == ["completed"]


def test_several_waits_in_a_row(path):
    p = Process(path, analyst=[send("a"), send("b"), "Both sent."])

    async def go():
        run = await p.start()
        run = await p.approve(run)
        assert run.status is RunStatus.WAITING and p.send.calls == [{"text": "a"}]
        return await p.approve(run)

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and len(p.asked()) == 3
    assert p.send.calls == [{"text": "a"}, {"text": "b"}]
    assert p.told == ["waiting", "waiting", "completed"]


# --- Failing, and being resumed -------------------------------------------------


def test_resuming_a_failed_run_does_not_repeat_what_it_did(path):
    """The defect this was built for: the first run sent the message and then
    failed; the one that resumes it must not send it again."""
    p = Process(path, held=False, analyst=[send(), BROKEN, "Sent."])

    async def go():
        failed = await p.start()
        assert failed.status is RunStatus.FAILED and len(p.send.calls) == 1
        return failed, await p.resume(failed)

    failed, resumed = asyncio.run(go())
    assert resumed.status is RunStatus.COMPLETED and resumed.output == "Sent."
    assert p.send.calls == [{"text": "hi"}] and p.operations() == [DONE]
    assert [c.reused for c in resumed.tasks[0].tool_calls] == [True]
    # The model was not asked again what to do, only what comes next.
    assert json.loads(p.asked()[-1][-1].content)["status"] == "executed"
    assert (resumed.origin_run_id, failed.resumed_by) == (failed.id, resumed.id)


def test_a_chain_of_resumed_runs_does_each_action_once(path):
    p = Process(
        path, held=False, analyst=[send("a"), BROKEN, send("b"), BROKEN, BROKEN, "All done."]
    )

    async def go():
        run = await p.start()
        for _ in range(3):
            run = await p.resume(run)
        return run

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED
    assert p.send.calls == [{"text": "a"}, {"text": "b"}]
    assert run.requested_by == [ALICE] * 4


def test_a_task_retried_after_an_outage_does_not_repeat_what_it_did(path):
    down = ProviderUnavailableError("mock", "HTTP 503")
    p = Process(path, held=False, analyst=[send(), down, "Sent."])
    run = asyncio.run(p.start())
    assert run.status is RunStatus.COMPLETED and run.tasks[0].attempts == 2
    assert p.send.calls == [{"text": "hi"}]


def test_waiting_for_a_person_does_not_use_up_the_retries(path):
    down = ProviderUnavailableError("mock", "HTTP 503")
    p = Process(path, analyst=[send(), down, "Sent."])

    async def go():
        return await p.approve(await p.start())

    run = asyncio.run(go())
    (task,) = run.tasks
    assert run.status is RunStatus.COMPLETED and run.output == "Sent."
    assert len(task.retry_errors) == 1 and "HTTP 503" in task.retry_errors[0]
    assert p.send.calls == [{"text": "hi"}]


def test_going_on_after_a_wait_gives_no_retries_back(path):
    down = ProviderUnavailableError("mock", "HTTP 503")
    p = Process(path, analyst=[down, send(), down, "never asked for"])

    async def go():
        return await p.approve(await p.start())

    run = asyncio.run(go())
    assert run.status is RunStatus.FAILED and len(run.tasks[0].retry_errors) == 1
    assert p.send.calls == [{"text": "hi"}] and p.operations() == [DONE]


def test_an_action_that_certainly_did_nothing_is_told_not_repeated(path):
    async def refused(arguments):
        raise ToolError("HTTP 422 from crm", effect=Effect.NONE)

    tools = (EchoTool("crm.send", ToolAccess.WRITE, refused), EchoTool("crm.find"))
    p = Process(path, held=False, tools=tools, analyst=[send(), BROKEN, "It was refused."])

    async def go():
        return await p.resume(await p.start())

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and len(p.send.calls) == 1
    assert p.operations() == [(OperationStatus.FAILED_NO_EFFECT, 1)]


@pytest.mark.parametrize("found", list(Outcome))
def test_an_unknown_outcome_stops_the_run_until_a_person_says(path, found):
    async def lost(arguments):
        raise ToolError("connection lost")

    tools = (EchoTool("crm.send", ToolAccess.WRITE, lost), EchoTool("crm.find"))
    p = Process(path, held=False, tools=tools, analyst=[send(), "Understood."])

    async def go():
        run = await p.start()
        assert run.status is RunStatus.WAITING and statuses(run) == ["unknown"]
        (wait,) = run.waiting_for
        assert (wait.reason, wait.approval_id) == ("review", None)
        await p.housekeeping()  # time alone settles nothing
        assert run.status is RunStatus.WAITING and p.operations() == [DOUBT]
        p.executor.resolve(wait.operation_id, found, actor=BOB)
        await p.settle()
        return run

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and len(p.send.calls) == 1
    done = found is Outcome.DONE
    assert statuses(run) == ["executed" if done else "failed"]
    told = json.loads(p.asked()[-1][-1].content)
    assert "A person checked" in (told["result"] if done else told["error"])


def test_an_approved_action_in_doubt_is_shown_as_such(path):
    """The run says that it waits for a review, not for the approval it got."""

    async def lost(arguments):
        raise ToolError("connection lost")

    tools = (EchoTool("crm.send", ToolAccess.WRITE, lost), EchoTool("crm.find"))
    p = Process(path, tools=tools, analyst=[send(), "Understood."])

    async def go():
        return await p.approve(await p.start())

    run = asyncio.run(go())
    assert run.status is RunStatus.WAITING and p.operations() == [DOUBT]
    assert [w.reason for w in run.waiting_for] == ["review"]
    assert statuses(run) == ["unknown"] and run.approval_requests == []


def test_after_a_restart_during_an_approved_action_the_run_asks_for_a_review(path):
    sending = asyncio.Event()

    async def never(arguments):
        sending.set()
        await asyncio.sleep(3600)

    tools = (EchoTool("crm.send", ToolAccess.WRITE, never), EchoTool("crm.find"))
    before = Process(path, tools=tools, analyst=[send()])
    after = Process(path, analyst=["It was sent."])

    async def go():
        run = await before.start()
        approval = before.the_approval(run)
        approving = asyncio.ensure_future(
            before.approvals.approve(approval.id, decided_by=BOB, tenant_id="acme")
        )
        await sending.wait()
        # The first process is gone. The server recovers before its loop runs, so
        # nothing listens to the journal yet.
        await asyncio.to_thread(after.recover)
        await after.housekeeping()
        approving.cancel()
        waiting = after.store.get(run.id)
        assert waiting.status is RunStatus.WAITING and after.operations() == [DOUBT]
        assert [w.reason for w in waiting.waiting_for] == ["review"]
        assert statuses(waiting) == ["unknown"] and waiting.approval_requests == []
        after.executor.resolve(waiting.waiting_for[0].operation_id, Outcome.DONE, actor=BOB)
        await after.settle()
        return after.store.get(run.id)

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and run.output == "It was sent."
    assert after.send.calls == [] and statuses(run) == ["executed"]


def test_a_run_is_resumed_once(path):
    p = Process(path, held=False, analyst=[send(), BROKEN, "Sent.", "Sent."])

    async def go():
        failed = await p.start()
        p.orch.resume(failed)
        with pytest.raises(ValueError, match="already resumed by run"):
            p.orch.resume(failed)
        # Nor through another copy of it, read from the database.
        with pytest.raises(ValueError, match="already resumed by run"):
            p.orch.resume(SQLiteRunStore(p.db).get(failed.id))
        await p.settle()

    asyncio.run(go())
    assert len(p.send.calls) == 1


def test_two_requests_that_read_the_same_failed_run_resume_it_once(path):
    """Each read it before the other resumed it, as two HTTP requests can."""
    p = Process(path, held=False, analyst=[send(), BROKEN, "Sent.", "Sent."])

    async def go():
        failed = await p.start()
        first, second = p.store.get(failed.id), p.store.get(failed.id)
        assert first is not second
        resumed = await p.resume(first, actor=ALICE)
        with pytest.raises(ValueError, match=f"already resumed by run {resumed.id}"):
            p.orch.resume(second, actor=BOB)
        return failed, resumed

    failed, resumed = asyncio.run(go())
    assert resumed.status is RunStatus.COMPLETED and len(p.send.calls) == 1
    assert p.store.get(failed.id).resumed_by == resumed.id
    assert {run.id for run in p.store.list(tenant_id="acme")} == {failed.id, resumed.id}


@pytest.mark.parametrize("persistent", [True, False])
def test_the_store_lets_one_run_take_over_another(path, persistent):
    p = Process(path, held=False, analyst=[send(), BROKEN])
    if not persistent:
        p.store = p.orch.store = InMemoryRunStore()
    failed = asyncio.run(p.start())
    stale = failed.model_copy(deep=True)
    one, two = (p.orch.create_run("o", tenant_id="acme") for _ in range(2))
    assert p.store.take_over(failed, one) is True
    assert p.store.take_over(stale, two) is False
    assert p.store.get(failed.id).resumed_by == one.id and stale.resumed_by is None
    # The progress went to the first, and stays with it.
    assert p.store.checkpoint(one.id, "task-1") is not None
    assert p.store.checkpoint(two.id, "task-1") is None


def test_a_run_from_before_progress_was_saved_is_not_resumed_if_it_acted(path):
    """Its record says a write was called, and nothing says how far it got."""
    p = Process(path, held=False, analyst=[send(), BROKEN, "x"])

    async def go():
        failed = await p.start()
        p.db.execute("DELETE FROM run_checkpoints")
        p.db.execute("DELETE FROM tool_operation_events")
        p.db.execute("DELETE FROM tool_operations")
        with pytest.raises(ValueError, match="could repeat that. Start a new run instead"):
            p.orch.resume(failed)
        return failed

    failed = asyncio.run(go())
    assert failed.resumed_by is None and len(p.send.calls) == 1


def test_a_run_that_only_read_before_progress_was_saved_can_be_resumed(path):
    p = Process(path, analyst=[send(tool="crm__find"), BROKEN, "Found."])

    async def go():
        failed = await p.start()
        p.db.execute("DELETE FROM run_checkpoints")
        return await p.resume(failed)

    assert asyncio.run(go()).status is RunStatus.COMPLETED


def test_no_tool_is_called_when_the_progress_cannot_be_saved(path, monkeypatch):
    p = Process(path, held=False, analyst=[send(), "x"])

    def full(*args):
        raise OSError("disk full")

    monkeypatch.setattr(p.store, "save_checkpoint", full)
    run = asyncio.run(p.start())
    assert run.status is RunStatus.FAILED and p.send.calls == []
    assert "stopped before calling tools: its progress was not saved" in run.error


# --- A run that ends while it waits ---------------------------------------------


def test_when_a_run_cannot_succeed_its_approvals_are_withdrawn_and_asked_for_again(path):
    plan = plan_json(("t1", "analyst", []), ("t2", "writer", []))
    p = Process(path, planner=[plan], analyst=[send(), "Sent."], writer=[BROKEN, "Aside."])

    async def go():
        failed = await p.start(agent=None)
        assert failed.status is RunStatus.FAILED
        ((first),) = p.approvals.list(tenant_id="acme")
        assert first.status is ApprovalStatus.REVOKED and first.decided_by == "system"
        with pytest.raises(ApprovalConflictError):
            await p.approvals.approve(first.id, decided_by=BOB, tenant_id="acme")

        resumed = await p.resume(failed)
        assert resumed.status is RunStatus.WAITING
        second = p.the_approval(resumed)
        # The same action, for which a person is asked again.
        assert second.id != first.id and second.operation_id == first.operation_id
        assert second.run_id == resumed.id
        return await p.approve(resumed)

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED, run.error
    assert p.send.calls == [{"text": "hi"}] and p.operations() == [DONE]
    assert len(p.asked()) == 2


def test_cancelling_a_waiting_run_withdraws_what_it_asked_for(path):
    p = Process(path, analyst=[send()])

    async def go():
        run = await p.start()
        approval = p.the_approval(run)
        cancelled = await p.orch.cancel(run.id, actor=ALICE)
        with pytest.raises(ApprovalConflictError, match="is revoked"):
            await p.approvals.approve(approval.id, decided_by=BOB, tenant_id="acme")
        await p.settle()
        assert await p.orch.cancel(run.id, actor=ALICE) is None  # already ended
        return cancelled

    run = asyncio.run(go())
    assert run.status is RunStatus.CANCELLED and run.error == f"cancelled by {ALICE}"
    assert run.tasks[0].status is TaskStatus.FAILED and run.waiting_for == []
    assert p.send.calls == [] and p.told == ["waiting", "cancelled"]
    assert p.audited("run.cancelled") == ["run.cancelled"]


def test_an_approved_action_that_runs_while_its_run_is_cancelled_is_still_recorded(path):
    release, running = asyncio.Event(), asyncio.Event()

    async def slow(arguments):
        running.set()
        await release.wait()
        return "sent"

    tools = (EchoTool("crm.send", ToolAccess.WRITE, slow), EchoTool("crm.find"))
    p = Process(path, tools=tools, analyst=[send()])

    async def go():
        run = await p.start()
        approving = asyncio.create_task(p.approve(run))
        await running.wait()
        await p.orch.cancel(run.id, actor=ALICE)
        release.set()
        await approving
        return SQLiteRunStore(p.db).get(run.id)

    run = asyncio.run(go())
    assert run.status is RunStatus.CANCELLED and statuses(run) == ["executed"]
    assert len(p.send.calls) == 1


# --- The server restarts --------------------------------------------------------


def test_a_waiting_run_survives_a_restart(path):
    before = Process(path, analyst=[send()])
    run = asyncio.run(before.start())

    after = Process(path, analyst=["Sent."]).recover()

    async def go():
        await after.housekeeping()
        waiting = after.store.get(run.id)
        assert waiting.status is RunStatus.WAITING and waiting is not run
        return await after.approve(waiting)

    done = asyncio.run(go())
    assert done.status is RunStatus.COMPLETED and done.output == "Sent."
    assert after.send.calls == [{"text": "hi"}] and before.send.calls == []
    # The conversation it goes on with is the one the stopped server saved.
    assert after.asked()[0][:-1][-1].tool_calls[0].name == "crm__send"
    assert done.usage.total_tokens == 30 and after.told == ["completed"]


def test_a_decision_made_while_the_server_was_down_is_taken_up(path):
    """Decided by another process over the same database (no run there)."""
    before = Process(path, analyst=[send()])
    run = asyncio.run(before.start())
    other = Process(path)
    other.orch.accepting = False

    async def decide():
        await other.approvals.reject(run.approval_requests[0], decided_by=BOB, tenant_id="acme")

    asyncio.run(decide())
    after = Process(path, analyst=["Not sent."]).recover()
    asyncio.run(after.housekeeping())
    assert after.store.get(run.id).output == "Not sent." and after.send.calls == []


def test_a_restart_between_the_action_and_the_answer_does_not_repeat_it(path):
    """The tool ran, the model was thinking, the server was killed."""
    before = Process(path, held=False)
    thinking = asyncio.Event()

    async def chat(request, model=None):
        if request.messages[-1].role != "tool":
            return send()
        thinking.set()
        await asyncio.Event().wait()

    before.models["analyst"].chat = chat
    after = Process(path, held=False, analyst=["Sent."])

    async def go():
        run = before.orch.submit("o", agent="analyst", tenant_id="acme", actor=ALICE)
        await thinking.wait()
        after.recover()
        failed = after.store.get(run.id)
        assert failed.status is RunStatus.FAILED and "server stopped" in failed.error
        resumed = await after.resume(failed)
        await before.orch.aclose()
        return resumed

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and run.output == "Sent."
    assert len(before.send.calls) == 1 and after.send.calls == []


def test_a_restart_during_the_action_asks_a_person_before_going_on(path, monkeypatch):
    monkeypatch.setattr("app.tools.executor.INTERRUPTED_GRACE_SECONDS", 0)
    running = asyncio.Event()

    async def hang(arguments):
        running.set()
        await asyncio.Event().wait()

    tools = (EchoTool("crm.send", ToolAccess.WRITE, hang), EchoTool("crm.find"))
    before = Process(path, held=False, tools=tools, analyst=[send()])
    after = Process(path, held=False, analyst=["It was sent."])

    async def go():
        run = before.orch.submit("o", agent="analyst", tenant_id="acme", actor=ALICE)
        await running.wait()
        after.recover()
        assert after.audited("operation.needs_review") == ["operation.needs_review"]
        resumed = await after.resume(after.store.get(run.id))
        assert resumed.status is RunStatus.WAITING
        assert [w.reason for w in resumed.waiting_for] == ["review"]
        assert after.send.calls == []
        after.executor.resolve(resumed.waiting_for[0].operation_id, Outcome.DONE, actor=BOB)
        await after.settle()
        await before.orch.aclose()
        return resumed

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and run.output == "It was sent."
    assert after.send.calls == [] and len(before.send.calls) == 1


def test_a_restart_before_the_run_paused_withdraws_the_request_and_asks_again(path):
    """Killed after the approval was asked for, before the run was waiting."""
    before = Process(path, analyst=[send()])
    paused = asyncio.Event()

    def never(run):
        paused.set()
        raise asyncio.CancelledError  # stop there, leaving what is stored

    async def first():
        run = before.orch.create_run("o", tenant_id="acme", actor=ALICE)
        update = before.store.update
        before.store.update = lambda r: update(r) if r.status is not RunStatus.FAILED else None
        before.approvals.run_ended = lambda run_id, reason: []
        before.orch._suspend = never
        with pytest.raises(asyncio.CancelledError):
            await before.orch.execute(run, agent="analyst")
        return run

    run = asyncio.run(first())
    assert paused.is_set() and before.approvals.list(tenant_id="acme")[0].status == "pending"

    after = Process(path, analyst=["Sent."]).recover()
    (withdrawn,) = after.approvals.list(tenant_id="acme")
    assert withdrawn.status is ApprovalStatus.REVOKED

    async def go():
        resumed = await after.resume(after.store.get(run.id))
        assert resumed.status is RunStatus.WAITING
        return await after.approve(resumed)

    done = asyncio.run(go())
    assert done.status is RunStatus.COMPLETED and len(after.send.calls) == 1


def test_a_waiting_run_is_taken_up_by_one_process_only(path):
    first = Process(path, analyst=[send(), "Sent."])
    run = asyncio.run(first.start())
    second = Process(path, analyst=["Sent."])

    async def go():
        # Decided without any of the two hearing of it.
        for p in (first, second):
            p.orch.accepting = False
        await second.approvals.approve(run.approval_requests[0], decided_by=BOB, tenant_id="acme")
        await second.settle()
        for p in (first, second):
            p.orch.accepting = True
        (seen_waiting,) = second.store.waiting()
        first.orch.continue_ready()
        second.orch._go_on(seen_waiting)  # it had looked before the first took it
        second.orch.continue_ready()
        await first.settle()
        await second.settle()

    asyncio.run(go())
    asked = len(first.asked()) - 1 + len(second.asked())
    assert asked == 1 and len(first.send.calls) + len(second.send.calls) == 1
    assert first.audited("run.continued") == ["run.continued"]


# --- Things that changed while it waited ----------------------------------------


REGISTERED = {
    "analyst": definition(grants=[grant("crm.*")], data_scope=["documents", "conversation"]),
    "writer": definition(grants=[grant("crm.*")]),
}


def governed(path, policy, **values):
    p = Process(path, policy=policy, **values)
    policy.register(["analyst", "writer"], p.executor.registry, p.executor.permissions)
    return p


def test_a_suspended_agent_does_not_act_nor_go_on(path):
    policy = governance(REGISTERED)
    p = governed(path, policy, analyst=[send(), "never asked"])

    async def go():
        run = await p.start()
        policy.suspend("analyst", scope="acme", reason="incident", actor="ops")
        return await p.approve(run)

    run = asyncio.run(go())
    assert run.status is RunStatus.FAILED and p.send.calls == []
    assert "stopped by the agent policy: agent 'analyst' is suspended" in run.error
    assert statuses(run) == ["denied"] and len(p.asked()) == 1


def test_a_permission_lost_meanwhile_stops_the_action_and_the_agent_is_told(path):
    p = Process(path, analyst=[send(), "I may not send it."])

    async def go():
        run = await p.start()
        p.executor.permissions = ToolPermissions({"analyst": ["crm.find"]})
        return await p.approve(run)

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and p.send.calls == []
    assert statuses(run) == ["denied"]
    assert "may no longer use the tool" in p.asked()[-1][-1].content


def test_nothing_goes_on_for_someone_whose_key_was_revoked(path):
    p = Process(path, analyst=[send(), "never asked"])
    revoked = set()
    p.executor.requester_check = lambda a: "the API key is revoked" if a in revoked else None

    async def go():
        run = await p.start()
        revoked.add(ALICE)
        return await p.approve(run)

    run = asyncio.run(go())
    assert run.status is RunStatus.FAILED and p.send.calls == []
    assert run.error == "not continued: the API key is revoked"
    assert run.tasks[0].status is TaskStatus.FAILED and len(p.asked()) == 1


def test_whoever_resumes_a_run_answers_for_it(path):
    """The key that started it was revoked; someone else takes it over."""
    p = Process(path, analyst=[send(), "never", "Sent."])
    revoked = {ALICE}

    async def go():
        run = await p.start()
        p.executor.requester_check = lambda a: "the API key is revoked" if a in revoked else None
        failed = await p.approve(run)
        assert failed.status is RunStatus.FAILED
        p.models["analyst"].replies = ["Sent."]
        return await p.resume(failed, actor=BOB)

    run = asyncio.run(go())
    # The refused action is settled: it is told, not asked for again.
    assert run.status is RunStatus.COMPLETED and run.requested_by == [ALICE, BOB]
    assert p.send.calls == [] and statuses(run) == ["denied"]


def test_data_the_agent_may_no_longer_have_is_not_given_back_to_it(path):
    """What it was given is in the saved conversation."""
    policy = governance(REGISTERED)
    p = governed(path, policy, analyst=[send(), "never asked"])

    async def go():
        conversation = p.memory.create("acme").id
        p.memory.record_turn(
            "acme", conversation, run_id="r0", objective="earlier", output="secret", citations=[]
        )
        run = await p.start(conversation_id=conversation)
        assert run.status is RunStatus.WAITING, run.error
        narrower = governance(
            REGISTERED | {"analyst": definition(grants=[grant("crm.*")], data_scope=[])}
        )
        narrower.register(["analyst", "writer"], p.executor.registry, p.executor.permissions)
        p.orch.governance = p.executor.agent_policy = narrower
        return await p.approve(run)

    run = asyncio.run(go())
    assert run.status is RunStatus.FAILED and len(p.asked()) == 1
    assert "may no longer be given its conversation" in run.error


@pytest.mark.parametrize("change", [{"agent": "writer"}, {"tenant_id": "globex"}])
def test_the_progress_of_another_agent_or_tenant_is_never_used(path, change):
    p = Process(path, analyst=[send(), "never asked"])

    async def go():
        run = await p.start()
        saved = p.store.checkpoint(run.id, "task-1")
        p.store.save_checkpoint(run.id, "task-1", saved.model_copy(update=change))
        return await p.approve(run)

    run = asyncio.run(go())
    assert run.status is RunStatus.FAILED and len(p.asked()) == 1
    assert "belongs to another agent or tenant" in run.error


@pytest.mark.parametrize(
    ("lose", "error"),
    [
        ("DELETE FROM run_checkpoints", "saved progress is missing"),
        ("DELETE FROM tool_operations", "the record of its call to crm.send is missing"),
    ],
)
def test_a_run_whose_records_are_gone_stops_instead_of_guessing(path, lose, error):
    p = Process(path, analyst=[send(), "never asked"])

    async def go():
        run = await p.start()
        p.db.execute("DELETE FROM tool_operation_events")
        if "checkpoints" in lose:
            p.db.execute(lose)
            return await p.approve(run)
        p.db.execute(lose)
        await p.housekeeping()
        return run

    run = asyncio.run(go())
    assert run.status is RunStatus.FAILED and error in run.error and len(p.asked()) == 1


# --- Limits ---------------------------------------------------------------------


def test_the_time_spent_waiting_does_not_count_but_the_work_before_does(path):
    p = Process(path, analyst=[send(), "Sent."])
    p.orch.settings = p.orch.settings.model_copy(update={"run_timeout_seconds": 0.3})

    async def go():
        run = await p.start()
        await asyncio.sleep(0.4)
        return await p.approve(run)

    assert asyncio.run(go()).status is RunStatus.COMPLETED

    async def used_up():
        p.models["analyst"].replies = [send("b"), "never asked"]
        run = await p.start()
        run.active_seconds = 0.3
        return await p.approve(run)

    run = asyncio.run(used_up())
    assert run.status is RunStatus.FAILED and "RUN_TIMEOUT_SECONDS" in run.error


def test_the_token_budget_holds_across_a_wait(path):
    p = Process(path, analyst=[send(), "never asked"])
    p.orch.settings = p.orch.settings.model_copy(update={"run_max_tokens": 15})
    run = asyncio.run(p.start())
    assert run.status is RunStatus.FAILED and "token budget exceeded" in run.error
    assert p.approvals.list(tenant_id="acme")[0].status is ApprovalStatus.REVOKED


def test_the_limit_of_calls_holds_across_a_wait(path):
    p = Process(path, analyst=[send(str(n)) for n in range(4)])
    p.executor.limits = ToolLimits(max_calls_per_task=2)

    async def go():
        run = await p.start()
        while run.status is RunStatus.WAITING:
            await p.approve(run)
        return run

    run = asyncio.run(go())
    assert len(p.send.calls) == 2 and statuses(run).count("denied") == 2


# --- What is kept ---------------------------------------------------------------


def checkpoints(p):
    return [tuple(row) for row in p.db.query("SELECT run_id, task_id FROM run_checkpoints")]


def test_the_progress_is_dropped_once_the_task_is_done(path):
    p = Process(path, analyst=[send(), "Sent."])

    async def go():
        run = await p.start()
        assert checkpoints(p) == [(run.id, "task-1")]
        await p.approve(run)

    asyncio.run(go())
    assert checkpoints(p) == []


def test_deleting_a_conversation_drops_the_progress_that_quotes_it(path):
    p = Process(path, held=False, analyst=[send(), BROKEN, send("b"), BROKEN])

    async def go():
        doomed, kept = p.memory.create("acme").id, p.memory.create("acme").id
        await p.start(conversation_id=doomed)
        other = await p.start(conversation_id=kept)
        assert len(checkpoints(p)) == 2
        p.memory.delete("acme", doomed)
        p.orch.conversation_deleted("acme", doomed)
        return other

    other = asyncio.run(go())
    assert checkpoints(p) == [(other.id, "task-1")]


def test_a_run_waiting_when_its_conversation_is_deleted_drops_it_at_the_end(path):
    p = Process(path, analyst=[send(), BROKEN])

    async def go():
        conversation = p.memory.create("acme").id
        run = await p.start(conversation_id=conversation)
        p.memory.delete("acme", conversation)
        p.orch.conversation_deleted("acme", conversation)
        assert len(checkpoints(p)) == 1  # it still needs it
        return await p.approve(run)

    assert asyncio.run(go()).status is RunStatus.FAILED
    assert checkpoints(p) == []


def test_an_agent_that_read_documents_goes_on_with_the_same_passages(path):
    class Library:
        searches = 0

        async def retrieve(self, tenant_id, query, *, top_k=None):
            self.searches += 1
            return [
                RetrievedChunk(
                    chunk_id="c1",
                    document_id="d1",
                    filename="notice.pdf",
                    page=3,
                    chunk_index=0,
                    text="The deadline is Friday.",
                    score=0.9,
                )
            ]

    library = Library()
    p = Process(path, retriever=library, analyst=[send(), "Friday [S1]."])

    async def go():
        return await p.approve(await p.start())

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED, run.error
    assert library.searches == 1  # not searched again
    assert [(c.page, c.excerpt) for c in run.citations] == [(3, "The deadline is Friday.")]


# --- Without a database ---------------------------------------------------------


def test_with_runs_in_memory_everything_but_restarts_works_the_same(path):
    p = Process(path, analyst=[send(), "Sent."])
    p.orch.store = p.store = InMemoryRunStore()

    async def go():
        return await p.approve(await p.start())

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and len(p.send.calls) == 1


# --- What the Guardian blocks is not stored -------------------------------------

SECRET = "ghp_" + "a" * 40


def everything_stored(p):
    return "\n".join(p.db._conn.iterdump())


@pytest.mark.parametrize(
    "blocked",
    [
        ToolCall(id="c1", name="crm__send", arguments={"text": f"use {SECRET}"}),
        ToolCall(id="c1", name="crm__send", invalid_arguments=f'{{"text": "{SECRET}'),
        ToolCall(id="c1", name="crm__no_such_tool", arguments={"token": SECRET}),
    ],
    ids=["arguments", "not-json", "unknown-tool"],
)
def test_arguments_the_guardian_blocks_are_not_kept_while_a_run_waits(path, blocked):
    reply = send()
    reply.content = f"I will use {SECRET}."
    reply.tool_calls.append(blocked)
    p = Process(path, analyst=[reply, "Sent one."])

    async def go():
        run = await p.start()
        assert run.status is RunStatus.WAITING
        assert p.store.checkpoint(run.id, "task-1") is not None
        assert SECRET not in everything_stored(p)
        return await p.approve(run)

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and p.send.calls == [{"text": "hi"}]
    assert sorted(statuses(run)) == ["denied", "executed"]
    assert SECRET not in everything_stored(p)


def test_a_blocked_call_is_not_made_with_other_arguments_after_a_crash(path):
    """The server stops after the model asked and before any call was made: the
    arguments were not kept, and the call is refused, not made without them."""
    anything = {"type": "object"}
    tools = (EchoTool("crm.send", ToolAccess.WRITE, schema=anything), EchoTool("crm.find"))
    before = Process(path, held=False, tools=tools, analyst=[send(f"use {SECRET}")])
    after = Process(path, held=False, tools=tools, analyst=["I could not."])

    async def crash(call, context):
        raise RuntimeError("the server stopped here")

    before.executor.call = crash

    async def go():
        failed = await before.start()
        assert failed.status is RunStatus.FAILED and SECRET not in everything_stored(before)
        return await after.resume(after.store.get(failed.id))

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and run.output == "I could not."
    assert tools[0].calls == [] and statuses(run) == ["denied"]


def test_what_the_guardian_lets_pass_is_kept_as_it_was(path):
    reply = send("hello")
    reply.content = "Sending it."
    p = Process(path, analyst=[reply])
    run = asyncio.run(p.start())
    asked = p.store.checkpoint(run.id, "task-1").messages[-1]
    assert asked.content == "Sending it." and asked.tool_calls == reply.tool_calls


def replying(result=None, error=None):
    """The tools, with a ``crm.send`` that answers this."""

    class Replying(EchoTool):
        async def invoke(self, arguments):
            self.calls.append(arguments)
            if error is not None:
                raise error
            return result

    return Replying("crm.send", access=ToolAccess.WRITE), EchoTool("crm.find")


@pytest.mark.parametrize(
    "answer",
    [
        {"result": {"token": SECRET}},
        {"error": ToolError(f"bad token {SECRET}", effect=Effect.NONE)},
        {"error": ToolError(f"no answer for {SECRET}")},
        {"error": RuntimeError(f"crashed with {SECRET}")},
    ],
    ids=["result", "refused", "in-doubt", "crash"],
)
def test_a_credential_the_external_system_answers_with_is_not_stored(path, answer):
    p = Process(path, tools=replying(**answer), analyst=[send(), "Asked."])

    async def go():
        run = await p.approve(await p.start())
        assert SECRET not in everything_stored(p)
        for operation in p.executor.operations.list(tenant_id="acme"):
            if not operation.settled:
                p.executor.resolve(operation.id, Outcome.DONE, actor=BOB)
        await p.settle()
        return p.store.get(run.id)

    run = asyncio.run(go())
    assert run.status is RunStatus.COMPLETED and len(p.send.calls) == 1
    assert SECRET not in everything_stored(p)
    assert all(SECRET not in message.content for asked in p.asked() for message in asked)


def test_a_credential_in_the_answer_of_an_agent_is_not_stored(path):
    p = Process(path, analyst=[send(), f"The token is {SECRET}."])
    p.orch.guardian = GuardianAgent()

    async def go():
        return await p.approve(await p.start())

    run = asyncio.run(go())
    assert run.status is RunStatus.FAILED and "blocked by guardian" in run.error
    assert SECRET not in everything_stored(p)


@pytest.mark.parametrize("where", ["planner", "analyst"])
@pytest.mark.parametrize(
    "error",
    [
        error_for_status("mock", 401, f'{{"error": "invalid key {SECRET}"}}'),
        error_for_status("mock", 503, f"upstream refused {SECRET}"),
    ],
    ids=["refused", "unavailable"],
)
def test_a_credential_in_the_error_of_a_model_provider_is_not_stored(path, where, error):
    plan = plan_json(("a", "analyst", []))
    scripts = {"planner": [error] * 3, "analyst": ["x"]}
    if where == "analyst":
        scripts = {"planner": [plan], "analyst": [send(), error, error, error]}
    p = Process(path, **scripts)

    async def go():
        run = await p.start(agent=None)
        return await p.approve(run) if run.status is RunStatus.WAITING else run

    run = asyncio.run(go())
    assert run.status is RunStatus.FAILED and "[REDACTED]" in run.model_dump_json()
    assert SECRET not in everything_stored(p)


def test_a_credential_in_a_crash_is_not_stored(path):
    def crash(request):
        raise RuntimeError(f"cannot connect with {SECRET}")

    p = Process(path, analyst=[crash])
    run = asyncio.run(p.start())
    assert run.status is RunStatus.FAILED and "cannot connect with [REDACTED]" in run.error
    assert SECRET not in everything_stored(p)
