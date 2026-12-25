"""Every way an approval can end, and what its action does then. An approval
lets an action through one check, never past the others, and at most once."""

import asyncio

import pytest

from app.agents import GuardianAgent
from app.core.db import SQLiteDatabase
from app.security.audit import AuditLog, SQLiteAuditStore
from app.security.tenants import TenantPermissions
from app.tools import (
    ApprovalConflictError,
    ApprovalForbiddenError,
    ApprovalNotFoundError,
    ApprovalPolicy,
    ApprovalService,
    ApprovalStatus,
    CancelReason,
    Effect,
    OperationConflictError,
    OperationJournal,
    OperationStatus,
    Outcome,
    SQLiteApprovalStore,
    ToolAccess,
    ToolCallStatus,
    ToolError,
    ToolExecutor,
    ToolLimits,
    ToolPermissions,
    ToolRegistry,
)
from app.tools.policy import AgentIdentity, PolicyDecision

from .conftest import Clock, EchoTool, RecordingNotifier, call, context
from .test_single_execution import KeyedTool, lost, raising

A, S = ApprovalStatus, OperationStatus
ALICE, BOB = "key:alice", "key:bob"


class Server:
    """One process: the executor and the approvals over a database file. A
    second one over the same file is what a restart finds."""

    def __init__(self, path, *tools, second_person=False, clock=None, grants=("crm.*",)):
        self.db = SQLiteDatabase(str(path))
        self.clock = clock or Clock()
        self.notifier = RecordingNotifier()
        self.audit = AuditLog(SQLiteAuditStore(self.db))
        self.approvals = ApprovalService(
            SQLiteApprovalStore(self.db),
            ttl_seconds=3600,
            clock=self.clock,
            notifier=self.notifier,
            audit=self.audit,
            second_person=second_person,
        )
        self.executor = ToolExecutor(
            ToolRegistry(list(tools)),
            ToolPermissions({"analyst": list(grants)}),
            ApprovalPolicy({tool.name: True for tool in tools}),
            limits=ToolLimits(retry_backoff_seconds=0),
            guard=GuardianAgent(),
            approvals=self.approvals,
            audit=self.audit,
            operations=OperationJournal(self.db, clock=self.clock),
        )

    async def ask(self, text="hi", sequence=0, name="crm__send", **values):
        values = {"tenant_id": "acme", "requested_by": [ALICE]} | values
        record = await self.executor.call(
            call(name, text=text), context(sequence=sequence, **values)
        )
        assert record.status is ToolCallStatus.PENDING_APPROVAL, record.error
        return record

    def approve(self, record, by=BOB, tenant_id="acme"):
        return self.approvals.approve(record.approval_id, decided_by=by, tenant_id=tenant_id)

    def operation(self, record):
        return self.executor.operations.get(record.operation_id)

    def approval(self, record):
        return self.approvals.store.get(record.approval_id)

    def audited(self, action):
        return [e.actor for e in self.audit.list(tenant_id="acme", action=action)]

    def close(self):
        self.db.close()


@pytest.fixture
def path(tmp_path):
    return tmp_path / "app.db"


@pytest.fixture
def tool():
    return EchoTool("crm.send", access=ToolAccess.WRITE)


@pytest.fixture
def server(path, tool):
    s = Server(path, tool)
    yield s
    s.close()


# --- The five ways to end ---------------------------------------------------------


def test_the_request_and_its_action_are_recorded_together(server, tool):
    record = asyncio.run(server.ask())
    approval, operation = server.approval(record), server.operation(record)
    assert (approval.status, operation.status) == (A.PENDING, S.NOT_STARTED)
    assert approval.operation_id == operation.id and operation.approval_id == approval.id
    assert approval.requested_by == [ALICE] and approval.arguments == operation.arguments
    assert tool.calls == []


def test_the_request_is_not_kept_without_its_action(server, tool, monkeypatch):
    def full(approval):
        raise OSError("disk full")

    monkeypatch.setattr(server.approvals.store, "add", full)
    record = asyncio.run(
        server.executor.call(call("crm__send", text="hi"), context(sequence=0, tenant_id="acme"))
    )
    assert record.status is ToolCallStatus.FAILED and record.approval_id is None
    assert server.executor.operations.list(tenant_id="acme") == []
    assert server.approvals.list(tenant_id="acme") == [] and tool.calls == []


def test_an_approved_action_runs_once_and_everything_says_so(server, tool):
    async def go():
        record = await server.ask()
        return record, await server.approve(record)

    record, approval = asyncio.run(go())
    assert (approval.status, approval.decided_by) == (A.EXECUTED, BOB)
    assert server.operation(record).status is S.COMPLETED
    assert tool.calls == [{"text": "hi"}]
    assert server.audited("approval.approved") == [BOB]
    assert server.audited("tool.called") == [BOB, "agent:analyst"]
    # The agent's own call now gets the result, without running anything.
    again = asyncio.run(
        server.executor.call(call("crm__send", text="hi"), context(sequence=0, tenant_id="acme"))
    )
    assert again.status is ToolCallStatus.EXECUTED and len(tool.calls) == 1


@pytest.mark.parametrize(
    ("end", "status", "reason", "error"),
    [
        ("reject", A.REJECTED, CancelReason.REJECTED, "rejected by a person"),
        ("revoke", A.REVOKED, CancelReason.REVOKED, "withdrawn by a person"),
        ("expire", A.EXPIRED, CancelReason.EXPIRED, "nobody approved it in time"),
    ],
)
def test_an_action_nobody_approved_never_runs(server, tool, end, status, reason, error):
    async def go():
        record = await server.ask()
        if end == "reject":
            await server.approvals.reject(
                record.approval_id, decided_by=BOB, reason="wrong", tenant_id="acme"
            )
        elif end == "revoke":
            await server.approvals.revoke(record.approval_id, revoked_by=BOB, tenant_id="acme")
        else:
            server.clock.advance(3601)
            await server.approvals.tidy()
        with pytest.raises(ApprovalConflictError, match=f"approval is {status.value}"):
            await server.approve(record)
        return record

    record = asyncio.run(go())
    operation = server.operation(record)
    assert server.approval(record).status is status
    assert (operation.status, operation.cancelled_because) == (S.CANCELLED, reason)
    assert error in operation.record.error and tool.calls == []
    assert server.audited(f"approval.{status.value}") == ["system" if end == "expire" else BOB]
    assert server.notifier.decisions[-1].status is status


def test_the_reason_a_person_gave_reaches_the_agent_after_the_guardian(server):
    secret = "AKIA" + "ABCDEFGHIJKLMNOP"

    async def go():
        clean, dirty = await server.ask("a", 0), await server.ask("b", 1)
        for record, reason in ((clean, "use the other account"), (dirty, f"use {secret}")):
            await server.approvals.reject(
                record.approval_id, decided_by=BOB, reason=reason, tenant_id="acme"
            )
        return clean, dirty

    clean, dirty = asyncio.run(go())
    assert "Reason given: use the other account" in server.operation(clean).record.error
    error = server.operation(dirty).record.error
    assert secret not in error and "withheld by guardian" in error


def test_an_action_a_person_rejected_is_not_asked_for_again_in_the_run(server, tool):
    async def go():
        record = await server.ask()
        await server.approvals.reject(record.approval_id, decided_by=BOB, tenant_id="acme")
        return await server.executor.call(
            call("crm__send", text="hi"), context(sequence=1, tenant_id="acme")
        )

    twin = asyncio.run(go())
    assert twin.status is ToolCallStatus.DENIED and "a person rejected this" in twin.error
    assert len(server.approvals.list(tenant_id="acme")) == 1


# --- Deciding twice -----------------------------------------------------------------


def test_many_people_approving_at_once_run_the_action_once(path):
    async def slow(arguments):
        await asyncio.sleep(0.02)
        return "sent"

    tool = EchoTool("crm.send", access=ToolAccess.WRITE, behaviour=slow)
    server = Server(path, tool)

    async def go():
        record = await server.ask()
        decisions = [server.approve(record, by=f"key:{n}") for n in range(8)]
        decisions.append(
            server.approvals.reject(record.approval_id, decided_by=ALICE, tenant_id="acme")
        )
        return await asyncio.gather(*decisions, return_exceptions=True)

    results = asyncio.run(go())
    assert [type(r) for r in results].count(ApprovalConflictError) == 8
    assert len(tool.calls) == 1
    server.close()


def test_two_servers_approving_the_same_request_run_it_once(path, server, tool):
    other = Server(path, tool)

    async def go():
        record = await server.ask()
        return await asyncio.gather(
            server.approve(record), other.approve(record), return_exceptions=True
        )

    results = asyncio.run(go())
    assert sorted(isinstance(r, ApprovalConflictError) for r in results) == [False, True]
    assert len(tool.calls) == 1
    other.close()


@pytest.mark.parametrize("late", ["approve", "reject", "revoke"])
def test_a_decision_made_on_an_old_reading_changes_nothing(server, tool, monkeypatch, late):
    """Both read ``pending``; the first decision is stored before the second."""

    async def go():
        record = await server.ask()
        pending = server.approval(record)
        await server.approve(record)
        before = server.approval(record), server.operation(record)
        monkeypatch.setattr(server.approvals, "_pending", lambda *args, **kwargs: pending)
        by = {"revoke": {"revoked_by": ALICE}}.get(late, {"decided_by": ALICE})
        with pytest.raises(ApprovalConflictError, match="decided by someone else"):
            await getattr(server.approvals, late)(record.approval_id, tenant_id="acme", **by)
        assert (server.approval(record), server.operation(record)) == before

    asyncio.run(go())
    assert len(tool.calls) == 1


def test_an_approval_cannot_be_used_for_another_action(server, tool):
    """Stored arguments changed after a person read them, or two rows swapped."""

    async def go():
        small, large = await server.ask("10", 0), await server.ask("9999", 1)
        store, results = server.approvals.store, []
        tampered = store.get(small.approval_id).model_copy(update={"arguments": {"text": "9999"}})
        assert store.replace_if(tampered, A.PENDING)
        results.append(await server.approve(small))
        swapped = store.get(large.approval_id)
        swapped.operation_id = small.operation_id
        assert store.replace_if(swapped, A.PENDING)
        results.append(await server.approve(large))
        return results

    for approval in asyncio.run(go()):
        assert approval.status is A.FAILED
        assert "the approval does not match its operation" in approval.error
    assert tool.calls == []


# --- Who may approve -----------------------------------------------------------------


def test_other_tenants_cannot_decide(server, tool):
    async def go():
        record = await server.ask()
        for attempt in (
            server.approve(record, tenant_id="globex"),
            server.approve(record, tenant_id=None),
            server.approvals.reject(record.approval_id, decided_by=BOB, tenant_id="globex"),
            server.approvals.revoke(record.approval_id, revoked_by=BOB, tenant_id="globex"),
        ):
            with pytest.raises(ApprovalNotFoundError):
                await attempt
        return record

    record = asyncio.run(go())
    assert server.approval(record).status is A.PENDING and tool.calls == []


def test_with_a_second_person_nobody_approves_their_own_run(path, tool):
    server = Server(path, tool, second_person=True)

    async def go():
        record = await server.ask(requested_by=[ALICE, "key:resumed"])
        for asked in (ALICE, "key:resumed"):
            with pytest.raises(ApprovalForbiddenError, match="someone other than who started"):
                await server.approve(record, by=asked)
        assert server.approval(record).status is A.PENDING and tool.calls == []
        return await server.approve(record, by=BOB)

    assert asyncio.run(go()).status is A.EXECUTED
    assert server.audited("approval.refused") == ["key:resumed", ALICE]
    server.close()


def test_with_a_second_person_it_must_be_known_who_asked(path, tool):
    """As with a request from before who asked was recorded: it cannot be told
    that whoever approves is someone else."""
    server = Server(path, tool, second_person=True)

    async def go():
        record = await server.ask(requested_by=[])
        with pytest.raises(ApprovalForbiddenError, match="not known who started it"):
            await server.approve(record, by=BOB)
        assert server.approval(record).status is A.PENDING
        return await server.approvals.reject(record.approval_id, decided_by=BOB, tenant_id="acme")

    assert asyncio.run(go()).status is A.REJECTED and tool.calls == []
    server.close()


def test_without_the_setting_the_rule_does_not_apply(server):
    async def go():
        return await server.approve(await server.ask(), by=ALICE)

    assert asyncio.run(go()).status is A.EXECUTED


# --- Approved, but not allowed any more ------------------------------------------------


class Policy:
    """An agent policy that says what the test says."""

    def __init__(self):
        self.answer = PolicyDecision(allowed=True)

    def identity(self, agent):
        return AgentIdentity(version="1.0.0", revision="r1")

    def check_tool(self, agent, tool, tenant_id):
        return self.answer

    def check_call(self, agent, tool, arguments, tenant_id):
        return self.answer


def suspend(server):
    server.executor.agent_policy.answer = PolicyDecision(
        allowed=False, code="agent_suspended", reason="agent 'analyst' is suspended"
    )


def lose_grant(server):
    server.executor.permissions = ToolPermissions({"analyst": ["crm.other"]})


def tenant_loses_tool(server):
    server.executor.tenant_permissions = TenantPermissions.model_validate(
        {"tenants": {"acme": {"agents": ["analyst"], "tools": []}}}
    )


def tenant_loses_agent(server):
    server.executor.tenant_permissions = TenantPermissions.model_validate(
        {"tenants": {"acme": {"agents": ["writer"], "tools": ["crm.*"]}}}
    )


def requester_revoked(server):
    server.executor.requester_check = lambda actor: f"the API key {actor} is revoked"


def tool_removed(server):
    server.executor.registry = ToolRegistry([EchoTool("crm.other")])


def tool_changed(server):
    server.executor.registry.get("crm.send").target = lambda: {"base_url": "https://new.example"}


def guardian_changed(server):
    class Strict:
        def check_tool_data(self, text, *, target, task_id=None):
            return [type("Finding", (), {"detail": "blocked now"})()]

    server.executor.guard = Strict()


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (suspend, "is suspended"),
        (lose_grant, "may no longer use the tool"),
        (tenant_loses_tool, "not available for this tenant"),
        (tenant_loses_agent, "agent 'analyst' is not available for this tenant"),
        (requester_revoked, "is revoked"),
        (tool_removed, "no longer configured"),
        (tool_changed, "configuration changed after the approval"),
        (guardian_changed, "blocked by guardian"),
    ],
)
def test_an_approval_does_not_get_past_what_changed_since(path, tool, change, error):
    server = Server(path, tool)
    server.executor.agent_policy = Policy()

    async def go():
        record = await server.ask()
        change(server)
        return record, await server.approve(record)

    record, approval = asyncio.run(go())
    assert approval.status is A.FAILED and error in approval.error
    operation = server.operation(record)
    assert (operation.status, operation.attempts) == (S.CANCELLED, 0)
    assert operation.cancelled_because is CancelReason.REFUSED and tool.calls == []
    server.close()


# --- What the tool did ------------------------------------------------------------------


def test_an_approved_action_in_doubt_says_so_until_a_person_settles_it(path):
    tool = EchoTool("crm.send", access=ToolAccess.WRITE, behaviour=raising(lost()))
    server = Server(path, tool)

    async def go():
        record = await server.ask()
        return record, await server.approve(record)

    record, approval = asyncio.run(go())
    assert (approval.status, approval.outcome_unknown) == (A.FAILED, True)
    assert server.operation(record).status is S.NEEDS_REVIEW

    server.executor.resolve(record.operation_id, Outcome.DONE, actor=BOB, note="in the CRM")
    settled = server.approval(record)
    assert (settled.status, settled.outcome_unknown) == (A.EXECUTED, False)
    with pytest.raises(OperationConflictError):
        server.executor.resolve(record.operation_id, Outcome.NOT_DONE, actor=BOB)
    assert len(tool.calls) == 1
    server.close()


def test_an_approved_action_that_did_nothing_failed_for_good(path):
    refused = raising(ToolError("HTTP 422", effect=Effect.NONE))
    server = Server(path, EchoTool("crm.send", access=ToolAccess.WRITE, behaviour=refused))

    async def go():
        record = await server.ask()
        return record, await server.approve(record)

    record, approval = asyncio.run(go())
    assert (approval.status, approval.outcome_unknown) == (A.FAILED, False)
    assert server.operation(record).status is S.FAILED_NO_EFFECT
    server.close()


def test_the_action_ends_even_if_who_approved_it_goes_away(path):
    """A closed browser tab cancels the request, not the action."""
    running, release = asyncio.Event(), asyncio.Event()

    async def slow(arguments):
        running.set()
        await release.wait()
        return "sent"

    server = Server(path, EchoTool("crm.send", access=ToolAccess.WRITE, behaviour=slow))

    async def go():
        record = await server.ask()
        request = asyncio.create_task(server.approve(record))
        await running.wait()
        request.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request
        release.set()
        await server.approvals.drain(1)
        return record

    record = asyncio.run(go())
    assert server.approval(record).status is A.EXECUTED
    assert server.operation(record).status is S.COMPLETED
    server.close()


# --- The server stops ----------------------------------------------------------------------


def stopped_at(server, record, step):
    """Leave ``record``'s approval as a server killed at ``step`` would."""
    store, journal = server.approvals.store, server.executor.operations
    approved = store.get(record.approval_id).model_copy(
        update={"status": A.APPROVED, "decided_by": BOB}
    )
    assert store.replace_if(approved, A.PENDING)
    if step == "approved":
        return
    operation = journal.start(record.operation_id, actor="agent:analyst")
    if step == "sent":
        return
    done = record.model_copy(update={"status": ToolCallStatus.EXECUTED, "result": '"ok"'})
    journal.finish(operation, S.COMPLETED, done, actor="agent:analyst")


@pytest.mark.parametrize(
    ("step", "calls", "approval", "operation"),
    [
        # Approved and never sent: it runs now.
        ("approved", 1, A.EXECUTED, S.COMPLETED),
        # Sent, and the answer was lost with the server: never again.
        ("sent", 0, A.FAILED, S.NEEDS_REVIEW),
        # Done, and only the approval was not updated.
        ("done", 0, A.EXECUTED, S.COMPLETED),
    ],
)
def test_a_restart_in_the_middle_of_an_approved_action(
    path, server, tool, step, calls, approval, operation
):
    record = asyncio.run(server.ask())
    stopped_at(server, record, step)

    restarted = Server(path, tool)
    restarted.executor.recover()

    async def go():
        for _ in range(3):  # and housekeeping comes by again and again
            await restarted.approvals.tidy()

    asyncio.run(go())
    assert len(tool.calls) == calls
    assert restarted.approval(record).status is approval
    assert restarted.approval(record).outcome_unknown is (step == "sent")
    assert restarted.operation(record).status is operation
    restarted.close()


def test_after_a_restart_an_approved_action_still_goes_through_every_check(path, server, tool):
    record = asyncio.run(server.ask())
    stopped_at(server, record, "approved")
    restarted = Server(path, tool)
    requester_revoked(restarted)
    restarted.executor.recover()
    asyncio.run(restarted.approvals.tidy())
    assert restarted.approval(record).status is A.FAILED and tool.calls == []
    assert restarted.operation(record).cancelled_because is CancelReason.REFUSED
    restarted.close()


def test_an_approval_too_old_to_run_after_a_long_stop_expires(path, server, tool):
    record = asyncio.run(server.ask())
    stopped_at(server, record, "approved")
    server.clock.advance(3601)
    restarted = Server(path, tool, clock=server.clock)
    restarted.executor.recover()
    asyncio.run(restarted.approvals.tidy())
    assert restarted.approval(record).status is A.EXPIRED and tool.calls == []
    assert restarted.operation(record).cancelled_because is CancelReason.EXPIRED
    restarted.close()


def test_after_a_restart_a_keyed_approved_action_is_sent_again_with_its_key(path):
    tool = KeyedTool(name="crm.send")
    server = Server(path, tool)
    record = asyncio.run(server.ask())
    stopped_at(server, record, "sent")
    tool.effects[record.operation_id] = {"text": "hi"}  # the service did get it

    restarted = Server(path, tool)
    assert restarted.executor.recover() == 0
    asyncio.run(restarted.approvals.tidy())
    assert restarted.approval(record).status is A.EXECUTED
    assert tool.keys == [record.operation_id] and len(tool.effects) == 1
    server.close()
    restarted.close()


def test_a_request_from_before_operations_were_recorded_still_runs_once(path, server, tool):
    record = asyncio.run(server.ask())
    old = server.approval(record).model_copy(
        update={"id": "old", "operation_id": None, "tool_revision": None, "requested_by": []}
    )
    server.approvals.store.add(old)

    async def go():
        done = await server.approvals.approve("old", decided_by=BOB, tenant_id="acme")
        # The same row, left approved by a server that stopped at the end.
        again = done.model_copy(update={"status": A.APPROVED})
        assert server.approvals.store.replace_if(again, A.EXECUTED)
        return done, await server.executor.run_approved(again)

    done, again = asyncio.run(go())
    assert done.status is A.EXECUTED and len(tool.calls) == 1
    assert again.status is ToolCallStatus.DENIED
