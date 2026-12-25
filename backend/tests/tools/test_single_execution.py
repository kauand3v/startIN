"""An action runs once: the same call made again, failures of every kind, and
two callers at the same time. The services the tools reach are fakes that count
what happened to them."""

import asyncio

import pytest

from app.agents import GuardianAgent
from app.core.db import SQLiteDatabase
from app.security.audit import AuditLog, InMemoryAuditStore
from app.tools import (
    ApprovalPolicy,
    ApprovalService,
    Effect,
    InMemoryApprovalStore,
    OperationJournal,
    OperationStatus,
    Outcome,
    ToolAccess,
    ToolCallStatus,
    ToolError,
    ToolExecutor,
    ToolLimits,
    ToolPermissions,
    ToolRegistry,
)

from .conftest import EchoTool, call, context

EXECUTED, FAILED, DENIED, UNKNOWN = (
    ToolCallStatus.EXECUTED,
    ToolCallStatus.FAILED,
    ToolCallStatus.DENIED,
    ToolCallStatus.UNKNOWN,
)


class KeyedTool(EchoTool):
    """A write whose service recognises the key of a request it already got:
    ``effects`` is what it did, ``keys`` what it was sent."""

    idempotency_window = 3600.0

    def __init__(self, *failures, name="crm.pay"):
        super().__init__(name, access=ToolAccess.WRITE)
        self.failures = list(failures)
        self.keys: list[str] = []
        self.effects: dict[str, dict] = {}

    async def perform(self, arguments, *, idempotency_key):
        self.keys.append(idempotency_key)
        failure = self.failures.pop(0) if self.failures else None
        if isinstance(failure, ToolError) and failure.effect is Effect.NONE:
            raise failure
        self.effects.setdefault(idempotency_key, arguments)
        if failure is not None:
            raise failure
        return {"paid": arguments}


def lost(message="connection lost"):
    return ToolError(message)


def nothing(message="HTTP 422"):
    return ToolError(message, effect=Effect.NONE)


def raising(*errors):
    """A behaviour that raises each error in turn, then answers."""
    left = list(errors)

    async def behaviour(arguments):
        if left:
            raise left.pop(0)
        return {"ok": True}

    return behaviour


def write(behaviour=None, name="crm.send") -> EchoTool:
    return EchoTool(name, access=ToolAccess.WRITE, behaviour=behaviour)


def executor(*tools, journal=None, held=False, **limits) -> ToolExecutor:
    """The analyst may use every tool; writes need no approval unless ``held``."""
    return ToolExecutor(
        ToolRegistry(list(tools)),
        ToolPermissions({"analyst": ["crm.*"]}),
        ApprovalPolicy({tool.name: held for tool in tools}),
        limits=ToolLimits(**{"retry_backoff_seconds": 0} | limits),
        guard=GuardianAgent(),
        approvals=ApprovalService(InMemoryApprovalStore()),
        audit=AuditLog(InMemoryAuditStore()),
        operations=journal,
    )


def at(sequence=0, **values):
    return context(sequence=sequence, tenant_id="acme", **values)


def send(text="hi"):
    return call("crm__send", text=text)


def pay(text="10"):
    return call("crm__pay", text=text)


def the_operation(ex):
    (operation,) = ex.operations.list(tenant_id="acme")
    return operation


# --- The same call again --------------------------------------------------------


def test_the_same_call_again_gets_the_first_result_and_runs_nothing():
    tool = write()
    ex = executor(tool)

    async def go():
        return [await ex.call(send(), at()) for _ in range(3)]

    first, *again = asyncio.run(go())
    assert first.status is EXECUTED and tool.calls == [{"text": "hi"}]
    assert [r.result for r in again] == [first.result] * 2
    assert {r.operation_id for r in again} == {first.operation_id}


def test_the_same_action_twice_on_purpose_runs_twice():
    """Two steps of the task that say the same are two actions."""
    tool = write()
    ex = executor(tool)

    async def go():
        await ex.call(send(), at(0))
        await ex.call(send(), at(1))

    asyncio.run(go())
    assert len(tool.calls) == 2


def test_another_action_cannot_take_the_place_of_a_recorded_one():
    tool = write()
    ex = executor(tool)

    async def go():
        await ex.call(send("hi"), at())
        return await ex.call(send("other"), at())

    record = asyncio.run(go())
    assert record.status is DENIED and "another action is recorded" in record.error
    assert tool.calls == [{"text": "hi"}]


def test_the_same_call_at_the_same_time_runs_once():
    release = asyncio.Event()

    async def slow(arguments):
        await release.wait()
        return "sent"

    tool = write(slow)
    ex = executor(tool)

    async def go():
        calls = [asyncio.create_task(ex.call(send(), at())) for _ in range(10)]
        await asyncio.sleep(0.02)
        release.set()
        return await asyncio.gather(*calls)

    records = asyncio.run(go())
    assert len(tool.calls) == 1
    # The one that ran it knows; to the others it was in progress, so unknown.
    assert sorted(r.status.value for r in records) == ["executed"] + ["unknown"] * 9


def test_two_processes_with_the_same_call_run_it_once(tmp_path):
    """Two executors with a connection each to the same database."""
    tool = write()
    dbs = [SQLiteDatabase(str(tmp_path / "app.db")) for _ in range(2)]
    first, second = (executor(tool, journal=OperationJournal(db)) for db in dbs)

    async def go():
        return await asyncio.gather(first.call(send(), at()), second.call(send(), at()))

    records = asyncio.run(go())
    assert len(tool.calls) == 1 and EXECUTED in [r.status for r in records]
    for db in dbs:
        db.close()


def test_a_read_is_not_an_operation_and_may_be_made_again():
    tool = EchoTool("crm.find")
    ex = executor(tool)

    async def go():
        for _ in range(2):
            await ex.call(call("crm__find", text="x"), at())

    asyncio.run(go())
    assert len(tool.calls) == 2 and ex.operations.list(tenant_id="acme") == []


# --- Failures ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "status", "operation"),
    [
        (nothing(), FAILED, OperationStatus.FAILED_NO_EFFECT),
        (lost(), UNKNOWN, OperationStatus.NEEDS_REVIEW),
        # A bug in the tool says nothing about what it did before it.
        (RuntimeError("bug"), UNKNOWN, OperationStatus.NEEDS_REVIEW),
        (ToolError("sent, unreadable answer", effect=Effect.DONE), EXECUTED, "completed"),
    ],
)
def test_a_failure_is_recorded_for_what_it_did_and_the_call_is_not_repeated(
    error, status, operation
):
    tool = write(raising(error))
    ex = executor(tool)

    async def go():
        return await ex.call(send(), at()), await ex.call(send(), at())

    first, again = asyncio.run(go())
    assert (first.status, again.status) == (status, status)
    assert the_operation(ex).status == operation
    assert len(tool.calls) == 1
    if status is UNKNOWN:
        assert "may or may not have happened" in again.error


def test_a_timeout_leaves_the_outcome_unknown_and_nothing_is_sent_again():
    async def hang(arguments):
        await asyncio.sleep(30)

    tool = write(hang)
    ex = executor(tool, timeout_seconds=0.05)

    async def go():
        return await ex.call(send(), at()), await ex.call(send(), at())

    first, again = asyncio.run(go())
    assert first.status is again.status is UNKNOWN
    assert "timed out after 0.05s; the action may or may not have happened" in first.error
    assert len(tool.calls) == 1
    assert the_operation(ex).status is OperationStatus.NEEDS_REVIEW


def test_a_call_interrupted_while_it_runs_still_gets_its_answer_recorded():
    """A cancelled task (time limit, cancelled run, shutdown) does not unsend
    what was sent, so the answer is waited for a moment and written down."""
    running = asyncio.Event()

    async def slow(arguments):
        running.set()
        await asyncio.sleep(0.05)
        return "sent"

    tool = write(slow)
    ex = executor(tool)

    async def go():
        task = asyncio.create_task(ex.call(send(), at()))
        await running.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return await ex.call(send(), at())

    again = asyncio.run(go())
    assert again.status is EXECUTED and again.result == '"sent"'
    assert len(tool.calls) == 1


def test_a_call_interrupted_without_an_answer_is_in_doubt(monkeypatch):
    monkeypatch.setattr("app.tools.executor.INTERRUPTED_GRACE_SECONDS", 0.02)
    running = asyncio.Event()

    async def hang(arguments):
        running.set()
        await asyncio.sleep(30)

    ex = executor(write(hang))

    async def go():
        task = asyncio.create_task(ex.call(send(), at()))
        await running.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert the_operation(ex).status is OperationStatus.NEEDS_REVIEW


def test_the_same_action_in_doubt_cannot_be_asked_for_under_another_name():
    tool = write(raising(lost()))
    ex = executor(tool)

    async def go():
        await ex.call(send(), at(0))
        return await ex.call(send(), at(1)), await ex.call(send("another"), at(2))

    twin, other = asyncio.run(go())
    assert twin.status is DENIED and "a person must check it first" in twin.error
    assert twin.operation_id is None
    assert other.status is EXECUTED
    assert tool.calls == [{"text": "hi"}, {"text": "another"}]


def test_a_person_settles_what_is_in_doubt_and_nothing_is_sent():
    tool = write(raising(lost(), lost()))
    ex = executor(tool)

    async def go():
        done = await ex.call(send("a"), at(0))
        not_done = await ex.call(send("b"), at(1))
        ex.resolve(done.operation_id, Outcome.DONE, actor="key:b")
        ex.resolve(not_done.operation_id, Outcome.NOT_DONE, actor="key:b")
        again = [await ex.call(send("a"), at(0)), await ex.call(send("b"), at(1))]
        # It did not happen, so it may be asked for again: a new action.
        return *again, await ex.call(send("b"), at(2))

    done, not_done, new = asyncio.run(go())
    assert done.status is EXECUTED and "A person checked" in done.result
    assert not_done.status is FAILED and "did not happen" in not_done.error
    assert new.status is EXECUTED
    assert [c["text"] for c in tool.calls] == ["a", "b", "b"]
    audited = [e.actor for e in ex.audit.list(tenant_id="acme", action="operation.resolved")]
    assert audited == ["key:b", "key:b"]


# --- Failures of the journal itself -----------------------------------------------


@pytest.mark.parametrize("step", ["create", "start"])
def test_an_action_that_cannot_be_recorded_is_not_run(monkeypatch, step):
    tool = write()
    ex = executor(tool)

    def full(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(ex.operations, step, full)
    record = asyncio.run(ex.call(send(), at()))
    assert record.status is FAILED and "could not be recorded first" in record.error
    assert tool.calls == []


def test_an_action_whose_end_cannot_be_recorded_is_never_sent_again(tmp_path, monkeypatch):
    """It happened and the database would not take it: the gap no journal can
    close. The operation stays in progress and is in doubt after a restart."""
    monkeypatch.setattr("app.tools.executor._JOURNAL_RETRY_SECONDS", 0)
    db = SQLiteDatabase(str(tmp_path / "app.db"))
    tool = write()
    ex = executor(tool, journal=OperationJournal(db))
    finish, attempts = ex.operations.finish, []

    def broken(*args, **kwargs):
        attempts.append(1)
        raise OSError("disk full")

    monkeypatch.setattr(ex.operations, "finish", broken)

    async def go():
        return await ex.call(send(), at()), await ex.call(send(), at())

    first, again = asyncio.run(go())
    assert first.status is EXECUTED  # the run that did it knows
    assert again.status is UNKNOWN and len(tool.calls) == 1 and len(attempts) == 3
    assert the_operation(ex).status is OperationStatus.IN_PROGRESS

    monkeypatch.setattr(ex.operations, "finish", finish)
    restarted = executor(tool, journal=OperationJournal(db))
    assert restarted.recover() == 1
    record = asyncio.run(restarted.call(send(), at()))
    assert record.status is UNKNOWN and len(tool.calls) == 1
    db.close()


def test_a_short_failure_to_record_the_end_is_retried(monkeypatch):
    monkeypatch.setattr("app.tools.executor._JOURNAL_RETRY_SECONDS", 0)
    ex = executor(write())
    finish, failures = ex.operations.finish, [OSError("locked"), OSError("locked")]

    def flaky(*args, **kwargs):
        if failures:
            raise failures.pop()
        return finish(*args, **kwargs)

    monkeypatch.setattr(ex.operations, "finish", flaky)
    asyncio.run(ex.call(send(), at()))
    assert the_operation(ex).status is OperationStatus.COMPLETED


# --- Services that recognise a key --------------------------------------------------


def test_an_unknown_outcome_is_sent_again_with_the_same_key():
    tool = KeyedTool(lost(), lost("read timeout"))
    ex = executor(tool)
    record = asyncio.run(ex.call(pay(), at()))

    assert record.status is EXECUTED
    assert tool.keys == [record.operation_id] * 3 and len(tool.effects) == 1
    assert the_operation(ex).attempts == 3


def test_attempts_are_limited_and_then_a_person_must_check():
    tool = KeyedTool(*[lost() for _ in range(9)])
    ex = executor(tool, idempotent_attempts=2)

    async def go():
        return await ex.call(pay(), at()), await ex.call(pay(), at())

    first, again = asyncio.run(go())
    assert first.status is again.status is UNKNOWN
    assert len(tool.keys) == 2
    assert the_operation(ex).status is OperationStatus.NEEDS_REVIEW


def test_nothing_happened_at_first_is_final_but_not_after_a_doubt():
    refused = KeyedTool(nothing())
    ex = executor(refused)
    assert asyncio.run(ex.call(pay(), at())).status is FAILED
    assert len(refused.keys) == 1

    # The second attempt did nothing; the first one may have.
    doubtful = KeyedTool(lost(), nothing(), nothing(), nothing())
    ex = executor(doubtful)
    assert asyncio.run(ex.call(pay(), at())).status is UNKNOWN
    assert the_operation(ex).status is OperationStatus.NEEDS_REVIEW


def test_nothing_is_sent_again_once_the_service_may_have_forgotten_the_key(monkeypatch):
    tool = KeyedTool(lost(), lost())
    monkeypatch.setattr(KeyedTool, "idempotency_window", 0.0)
    ex = executor(tool)
    assert asyncio.run(ex.call(pay(), at())).status is UNKNOWN
    assert len(tool.keys) == 1


def test_permission_lost_between_two_attempts_stops_the_second():
    tool = KeyedTool(lost(), lost())
    ex = executor(tool)
    answers = iter([None, "the API key that asked for it is revoked"])
    ex.requester_check = lambda actor: next(answers)
    record = asyncio.run(ex.call(pay(), at(requested_by=["key:a"])))

    assert record.status is UNKNOWN and len(tool.keys) == 1
    operation = the_operation(ex)
    assert operation.status is OperationStatus.NEEDS_REVIEW
    assert ex.operations.events(operation.id)[-1].note == (
        "not run: the API key that asked for it is revoked"
    )


def test_after_a_restart_only_a_keyed_action_is_sent_again(tmp_path):
    db = SQLiteDatabase(str(tmp_path / "app.db"))
    journal = OperationJournal(db)
    keyed, plain = KeyedTool(), write()
    for sequence, (tool, text) in enumerate([(keyed, "10"), (plain, "hi")]):
        operation = journal.create(tool, {"text": text}, at(sequence))
        journal.start(operation.id, actor="agent:analyst")

    ex = executor(keyed, plain, journal=OperationJournal(db))
    assert ex.recover() == 1

    async def go():
        return await ex.call(pay(), at(0)), await ex.call(send(), at(1))

    paid, sent = asyncio.run(go())
    assert paid.status is EXECUTED and len(keyed.effects) == 1
    assert sent.status is UNKNOWN and plain.calls == []
    db.close()


def test_a_keyed_action_whose_configuration_changed_is_not_sent_again(tmp_path):
    db = SQLiteDatabase(str(tmp_path / "app.db"))
    journal = OperationJournal(db)
    keyed = KeyedTool()
    operation = journal.create(keyed, {"text": "10"}, at())
    journal.start(operation.id, actor="agent:analyst")

    moved = KeyedTool()
    moved.target = lambda: {"base_url": "https://elsewhere.example"}
    ex = executor(moved, journal=OperationJournal(db))
    assert ex.recover() == 1
    assert asyncio.run(ex.call(pay(), at())).status is UNKNOWN
    assert moved.keys == []
    db.close()
