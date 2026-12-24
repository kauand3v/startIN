"""The operations journal: states, claims, recovery. No tool runs here."""

import sqlite3
import threading

import pytest

from app.core.db import SQLiteDatabase
from app.tools import (
    CancelReason,
    OperationConflictError,
    OperationJournal,
    OperationNotFoundError,
    OperationStatus,
    Outcome,
    ToolAccess,
    ToolCallRecord,
    ToolCallStatus,
)
from app.tools.operations import SETTLED, operation_key

from .conftest import Clock, EchoTool, context

SEND = EchoTool("crm.send", access=ToolAccess.WRITE)
FIND = EchoTool("crm.find")
S = OperationStatus


@pytest.fixture
def db(tmp_path):
    database = SQLiteDatabase(str(tmp_path / "app.db"))
    yield database
    database.close()


@pytest.fixture
def journal(db):
    return OperationJournal(db, clock=Clock())


def record(status=ToolCallStatus.EXECUTED, **values) -> ToolCallRecord:
    return ToolCallRecord(tool="crm.send", status=status, **values)


def new(journal, sequence=0, text="hi", tool=SEND, **values):
    return journal.create(tool, {"text": text}, context(sequence=sequence, **values))


def started(journal, **values):
    operation = journal.start(new(journal, **values).id, actor="agent:analyst")
    assert operation is not None
    return operation


def history(journal, operation) -> list[str]:
    return [event.to_status.value for event in journal.events(operation.id)]


# --- Identity -------------------------------------------------------------------


def test_a_call_is_named_by_where_it_stands_in_the_first_run_of_the_chain():
    first = context(sequence=2)
    resumed = first.model_copy(update={"run_id": "run-9", "origin_run_id": "run-1"})
    assert operation_key(first) == operation_key(resumed) == "run-1/task-1/2"
    # Whoever does not count its calls gets no name: each is a new action.
    assert operation_key(context()) is None


def test_only_one_action_can_take_a_place(journal):
    operation = new(journal)
    with pytest.raises(OperationConflictError):
        new(journal, text="something else")
    assert journal.find(context(sequence=0)).id == operation.id
    assert journal.find(context(sequence=1)) is None
    assert journal.find(context()) is None
    assert len(journal.list()) == 1


def test_operations_of_other_tenants_are_not_listed(journal):
    ours = new(journal, tenant_id="acme")
    new(journal, sequence=1, tenant_id="globex")
    assert [o.id for o in journal.list(tenant_id="acme")] == [ours.id]
    assert journal.list(tenant_id=None) == []
    assert journal.list(tenant_id="acme", run_id="run-1", status=S.NOT_STARTED) != []
    assert journal.list(tenant_id="acme", run_id="run-2") == []


# --- States ---------------------------------------------------------------------


def test_an_operation_is_recorded_before_and_after_it_runs(journal):
    operation = started(journal)
    assert (operation.status, operation.attempts) == (S.IN_PROGRESS, 1)
    assert operation.started_at is not None and operation.finished_at is None

    done = journal.finish(operation, S.COMPLETED, record(result="ok"), actor="agent:analyst")

    assert done.settled and done.record.result == "ok" and done.finished_at is not None
    assert history(journal, done) == ["not_started", "in_progress", "completed"]
    assert [e.actor for e in journal.events(done.id)] == ["agent:analyst"] * 3


def reach(journal, status):
    """An operation in ``status``."""
    if status is S.NOT_STARTED:
        return new(journal)
    if status is S.CANCELLED:
        operation = new(journal)
        return journal.cancel(operation.id, CancelReason.REJECTED, actor="key:b", error="no")
    operation = started(journal)
    if status is S.IN_PROGRESS:
        return operation
    ended = S.UNKNOWN if status is S.NEEDS_REVIEW else status
    operation = journal.finish(operation, ended, record(), actor="agent:analyst")
    return journal.needs_review(operation.id) if status is S.NEEDS_REVIEW else operation


@pytest.mark.parametrize("status", list(S))
def test_only_what_was_never_sent_can_be_started(journal, status):
    operation = reach(journal, status)
    claimed = journal.start(operation.id, actor="x")
    assert (claimed is not None) is (status is S.NOT_STARTED)


@pytest.mark.parametrize("status", list(S))
def test_only_an_unknown_outcome_can_be_sent_again(journal, status):
    operation = reach(journal, status)
    claimed = journal.start(operation.id, actor="x", again=True)
    assert (claimed is not None) is (status is S.UNKNOWN)
    if claimed is not None:
        assert claimed.attempts == 2 and claimed.started_at == operation.started_at


@pytest.mark.parametrize("status", list(S))
def test_only_what_was_never_sent_can_be_cancelled(journal, status):
    operation = reach(journal, status)
    cancelled = journal.cancel(operation.id, CancelReason.EXPIRED, actor="system", error="late")
    assert (cancelled is not None) is (status is S.NOT_STARTED)
    if cancelled is not None:
        assert cancelled.record.status is ToolCallStatus.DENIED
        assert cancelled.record.error == "late"


@pytest.mark.parametrize("status", list(S))
@pytest.mark.parametrize("outcome", list(Outcome))
def test_a_person_can_only_settle_what_is_in_doubt(journal, status, outcome):
    operation = reach(journal, status)
    if status not in (S.UNKNOWN, S.NEEDS_REVIEW):
        with pytest.raises(OperationConflictError, match="nothing to resolve"):
            journal.resolve(operation.id, outcome, actor="key:b")
        assert journal.get(operation.id) == operation
        return
    settled = journal.resolve(operation.id, outcome, actor="key:b", note="asked them")
    assert settled.status is (S.COMPLETED if outcome is Outcome.DONE else S.FAILED_NO_EFFECT)
    assert (settled.resolved_by, settled.resolution, settled.note) == (
        "key:b",
        outcome,
        "asked them",
    )
    assert settled.attempts == operation.attempts  # nothing was sent


@pytest.mark.parametrize("status", sorted(SETTLED))
def test_a_settled_operation_does_not_change(journal, status):
    operation = reach(journal, status)
    late = operation.model_copy(update={"status": S.IN_PROGRESS})
    assert journal.finish(late, S.UNKNOWN, record(), actor="x") is None
    assert journal.needs_review(operation.id) is None
    assert journal.get(operation.id) == operation


def test_only_an_action_cancelled_because_its_run_stopped_can_be_asked_for_again(journal):
    for sequence, reason in enumerate(CancelReason):
        operation = new(journal, sequence=sequence)
        journal.cancel(operation.id, reason, actor="system", error="x")
        reopened = journal.reopen(operation.id, actor="agent:analyst")
        assert (reopened is not None) is (reason is CancelReason.RUN_ENDED)
        if reopened is not None:
            assert reopened.status is S.NOT_STARTED and reopened.record is None


def test_a_late_answer_counts_until_a_person_settles_the_operation(journal):
    slow = started(journal)
    journal.finish(slow, S.UNKNOWN, record(ToolCallStatus.UNKNOWN), actor="x")
    journal.needs_review(slow.id)
    assert journal.finish(slow, S.COMPLETED, record(result="late"), actor="x").settled

    other = started(journal, sequence=1)
    journal.finish(other, S.UNKNOWN, record(ToolCallStatus.UNKNOWN), actor="x")
    journal.resolve(other.id, Outcome.NOT_DONE, actor="key:b")
    assert journal.finish(other, S.COMPLETED, record(), actor="x") is None
    assert journal.get(other.id).status is S.FAILED_NO_EFFECT


def test_the_answer_of_an_earlier_attempt_does_not_settle_a_later_one(journal):
    first = started(journal)
    journal.finish(first, S.UNKNOWN, record(ToolCallStatus.UNKNOWN), actor="x")
    second = journal.start(first.id, actor="x", again=True)
    assert journal.finish(first, S.FAILED_NO_EFFECT, record(), actor="x") is None
    assert journal.finish(second, S.COMPLETED, record(), actor="x").attempts == 2


def test_resolving_what_does_not_exist_is_an_error(journal):
    with pytest.raises(OperationNotFoundError):
        journal.resolve("nope", Outcome.DONE, actor="key:b")
    assert journal.start("nope", actor="x") is None
    assert journal.cancel("nope", CancelReason.EXPIRED, actor="x", error="x") is None
    assert journal.reopen("nope", actor="x") is None


# --- Same action under another name --------------------------------------------


def test_what_a_person_rejected_or_nobody_can_tell_stands_in_the_way(journal):
    def twin(text, **values):
        return journal.standing_in_the_way("crm.send", {"text": text}, context(**values))

    rejected = new(journal, sequence=0, text="a")
    journal.cancel(rejected.id, CancelReason.REJECTED, actor="key:b", error="no")
    doubtful = started(journal, sequence=1, text="b")
    journal.finish(doubtful, S.UNKNOWN, record(ToolCallStatus.UNKNOWN), actor="x")
    done = started(journal, sequence=2, text="c")
    journal.finish(done, S.COMPLETED, record(), actor="x")
    expired = new(journal, sequence=3, text="d")
    journal.cancel(expired.id, CancelReason.EXPIRED, actor="system", error="late")

    assert twin("a").id == rejected.id and twin("b").id == doubtful.id
    assert twin("c") is None and twin("d") is None
    # In the runs that resume it as well, and in no other.
    resumed = context().model_copy(update={"run_id": "run-2", "origin_run_id": "run-1"})
    assert journal.standing_in_the_way("crm.send", {"text": "a"}, resumed) is not None
    other = context().model_copy(update={"run_id": "run-3"})
    assert journal.standing_in_the_way("crm.send", {"text": "a"}, other) is None


# --- Concurrency and storage ----------------------------------------------------


def test_one_caller_gets_the_operation_whatever_the_connection(tmp_path):
    """Sixteen threads with a connection each: what several processes would do."""
    path = str(tmp_path / "app.db")
    first = SQLiteDatabase(path)
    operation = new(OperationJournal(first))
    barrier, claims = threading.Barrier(16), []

    def claim():
        own = SQLiteDatabase(path)
        journal = OperationJournal(own)
        barrier.wait()
        claims.append(journal.start(operation.id, actor="x"))
        own.close()

    threads = [threading.Thread(target=claim) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    first.close()

    assert len(claims) == 16
    assert [c.attempts for c in claims if c is not None] == [1]


def test_a_claim_is_on_the_disk_when_start_returns(db, journal):
    """``synchronous=FULL`` for the claim, and back to what it was after it."""
    seen = []
    execute = db.execute

    def spy(sql, *args):
        if sql.startswith("UPDATE tool_operations"):
            seen.append(db.query_one("PRAGMA synchronous")[0])
        return execute(sql, *args)

    normal = db.query_one("PRAGMA synchronous")[0]
    db.execute = spy
    operation = journal.start(new(journal).id, actor="x")
    journal.finish(operation, S.COMPLETED, record(), actor="x")
    db.execute = execute

    assert seen == [2, 2]  # 2: FULL
    assert db.query_one("PRAGMA synchronous")[0] == normal


def test_several_changes_are_kept_together_or_not_at_all(journal):
    operation = new(journal)
    with pytest.raises(RuntimeError), journal.atomic():
        journal.cancel(operation.id, CancelReason.REVOKED, actor="key:b", error="x")
        new(journal, sequence=1)
        raise RuntimeError("the other store failed")
    assert journal.get(operation.id) == operation
    assert history(journal, operation) == ["not_started"]
    assert len(journal.list()) == 1


def test_listeners_hear_of_every_change_and_cannot_break_one(journal):
    heard = []

    def broken(operation):
        raise RuntimeError("listener bug")

    journal.subscribe(broken)
    journal.subscribe(lambda operation: heard.append(operation.status.value))
    operation = started(journal)
    journal.finish(operation, S.COMPLETED, record(), actor="x")
    assert heard == ["not_started", "in_progress", "completed"]


# --- After a stop ---------------------------------------------------------------


def test_what_was_in_progress_when_the_server_stopped_is_in_doubt(tmp_path):
    path = str(tmp_path / "app.db")
    before = SQLiteDatabase(path)
    journal = OperationJournal(before)
    write, read = started(journal), started(journal, sequence=1, tool=FIND)
    waiting = new(journal, sequence=2)
    done = started(journal, sequence=3)
    journal.finish(done, S.COMPLETED, record(), actor="x")
    # Written off just before the stop, and not left to a person yet.
    written_off = started(journal, sequence=4)
    journal.finish(written_off, S.UNKNOWN, record(ToolCallStatus.UNKNOWN), actor="x")

    after = SQLiteDatabase(path)  # as a new process sees it: nothing was closed
    journal = OperationJournal(after)
    doubtful = journal.recover()

    assert {o.id for o in doubtful} == {write.id, written_off.id}
    assert journal.get(write.id).status is S.UNKNOWN
    assert "may or may not have happened" in journal.get(write.id).record.error
    assert journal.get(write.id).record.status is ToolCallStatus.UNKNOWN
    # A read changes nothing, so there is nothing to be unsure of.
    assert journal.get(read.id).status is S.FAILED_NO_EFFECT
    assert journal.get(waiting.id).status is S.NOT_STARTED
    assert journal.get(done.id).status is S.COMPLETED
    assert history(journal, write)[-1] == "unknown"
    before.close()
    after.close()


def test_the_journal_refuses_a_place_taken_in_the_database_itself(db, journal):
    """The rule is the table's, not only the code's."""
    new(journal)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO tool_operations (id, key, tool, access, tool_revision, arguments, "
            "fingerprint, agent, status, created_at) SELECT 'other', key, tool, access, "
            "tool_revision, arguments, fingerprint, agent, status, created_at "
            "FROM tool_operations"
        )


def test_without_a_database_the_journal_still_protects_the_process():
    journal = OperationJournal()
    operation = started(journal)
    assert journal.start(operation.id, actor="x") is None
