"""The operations journal: which external actions were started, and how they ended.

Every call that can change something outside, and every call a person had to
approve, is one **operation**. It is recorded before the tool runs and again
with what came of it, so an action that was already done is never done again
because a run was retried, resumed, or interrupted by a restart.

**Identity.** An operation is named by where it stands: the first run of the
chain (a resumed run keeps the name of the run it resumes), the task, and the
position of the call in the task's conversation. The agent saves that
conversation before it acts (:class:`app.agents.TaskCheckpoint`), so making
the same call again gives the same name, finds the operation and gets what is
recorded instead of a second action. ``Operation.id`` also serves as the
idempotency key for services that accept one.

**States.**

==================== =====================================================
``not_started``      Recorded; nothing was sent. May wait for an approval.
``in_progress``      Being sent, by one caller: starting is a
                     compare-and-set, written to the disk before the tool
                     runs.
``completed``        Done. Never sent again.
``failed_no_effect`` The attempt failed and certainly changed nothing.
``unknown``          Sent, and nobody can tell whether it happened (timeout,
                     lost connection, server stopped). Only sent again, with
                     the same key, to a service that recognises the key.
``needs_review``     As ``unknown``, and nothing can be done automatically:
                     a person must check and say (:meth:`resolve`).
``cancelled``        Never sent: rejected, expired, revoked, or refused when
                     it was about to run.
==================== =====================================================

What this does and does not guarantee. An operation is sent **at most once**
to a service that does not accept an idempotency key. It is not "exactly
once": between the moment a request leaves and the moment its answer is
written here there is a gap no local record can close, and a stop in that gap
leaves the operation ``unknown``, not repeated. With a key, how many times it
takes effect depends on the service keeping its promise.

Kept in SQLite, always: without a database the journal is a private in-memory
one, which protects a run's own retries but not across restarts.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from collections.abc import Callable, Collection, Sequence
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel

from app.core.db import SQLiteDatabase

from .base import Tool, ToolAccess, ToolCallRecord, ToolCallStatus, ToolContext, digest

logger = logging.getLogger(__name__)


class OperationStatus(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED_NO_EFFECT = "failed_no_effect"
    UNKNOWN = "unknown"
    NEEDS_REVIEW = "needs_review"
    CANCELLED = "cancelled"


#: The outcome is known and will not change.
SETTLED = frozenset(
    {
        OperationStatus.COMPLETED,
        OperationStatus.FAILED_NO_EFFECT,
        OperationStatus.CANCELLED,
    }
)
#: The action may have happened.
DOUBTFUL = frozenset({OperationStatus.UNKNOWN, OperationStatus.NEEDS_REVIEW})


class CancelReason(StrEnum):
    """Why an operation was never sent."""

    #: A person said no.
    REJECTED = "rejected"
    #: Nobody decided in time.
    EXPIRED = "expired"
    #: A person withdrew the request, or the approval, before it ran.
    REVOKED = "revoked"
    #: The checks made when it was about to run refused it.
    REFUSED = "refused"
    #: The run stopped while it waited. The only one that is not final: a run
    #: that resumes it asks again.
    RUN_ENDED = "run_ended"


class Outcome(StrEnum):
    """What a person found out about an operation in doubt."""

    DONE = "done"
    NOT_DONE = "not_done"


class OperationEvent(BaseModel):
    """One change of state. Events are only ever added."""

    at: datetime
    from_status: OperationStatus | None
    to_status: OperationStatus
    attempt: int
    actor: str
    note: str | None = None


class Operation(BaseModel):
    id: str
    #: Where the action stands (see the module docstring). Unique.
    key: str
    tool: str
    access: ToolAccess
    #: Fingerprint of the tool when the operation was recorded.
    tool_revision: str
    arguments: dict[str, Any]
    #: Of the tool and the arguments: what makes two actions the same.
    fingerprint: str
    agent: str
    agent_revision: str | None = None
    tenant_id: str | None = None
    #: The run that made the call last, and the first run of its chain.
    run_id: str | None = None
    origin_run_id: str | None = None
    task_id: str | None = None
    status: OperationStatus = OperationStatus.NOT_STARTED
    #: Times it was sent, or about to be.
    attempts: int = 0
    approval_id: str | None = None
    #: The call's outcome as the agent sees it, once there is one.
    record: ToolCallRecord | None = None
    cancelled_because: CancelReason | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    #: Who settled an operation in doubt, what they found and what they wrote.
    resolved_by: str | None = None
    resolution: Outcome | None = None
    note: str | None = None

    @property
    def settled(self) -> bool:
        return self.status in SETTLED


class OperationConflictError(RuntimeError):
    """The operation is not in a state that allows the change."""


class OperationNotFoundError(LookupError):
    pass


def fingerprint(tool: str, arguments: dict[str, Any]) -> str:
    return digest({"tool": tool, "arguments": arguments})


def operation_key(context: ToolContext) -> str | None:
    """The name of the call ``context`` describes, or ``None`` when the caller
    does not keep count of its calls (then every call is a new action)."""
    if context.run_id is None or context.task_id is None or context.sequence is None:
        return None
    return f"{context.origin_run_id or context.run_id}/{context.task_id}/{context.sequence}"


SCHEMA = """
CREATE TABLE IF NOT EXISTS tool_operations (
    id TEXT PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    tool TEXT NOT NULL,
    access TEXT NOT NULL,
    tool_revision TEXT NOT NULL,
    arguments TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    agent TEXT NOT NULL,
    agent_revision TEXT,
    tenant_id TEXT,
    run_id TEXT,
    origin_run_id TEXT,
    task_id TEXT,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    approval_id TEXT,
    record TEXT,
    cancelled_because TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    resolved_by TEXT,
    resolution TEXT,
    note TEXT
);
CREATE INDEX IF NOT EXISTS ix_tool_operations_tenant ON tool_operations (tenant_id, created_at);
CREATE INDEX IF NOT EXISTS ix_tool_operations_status ON tool_operations (status);
CREATE INDEX IF NOT EXISTS ix_tool_operations_run ON tool_operations (run_id);
CREATE INDEX IF NOT EXISTS ix_tool_operations_origin
    ON tool_operations (origin_run_id, fingerprint);
CREATE TABLE IF NOT EXISTS tool_operation_events (
    operation_id TEXT NOT NULL REFERENCES tool_operations (id),
    at TEXT NOT NULL,
    from_status TEXT,
    to_status TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    actor TEXT NOT NULL,
    note TEXT
);
CREATE INDEX IF NOT EXISTS ix_tool_operation_events
    ON tool_operation_events (operation_id);
"""

_INTERRUPTED = "interrupted: the server stopped while the tool was running"

#: Called after an operation changed state.
OperationListener = Callable[[Operation], None]


def _now() -> datetime:
    return datetime.now(UTC)


class OperationJournal:
    def __init__(
        self, db: SQLiteDatabase | None = None, *, clock: Callable[[], datetime] = _now
    ) -> None:
        self._db = db or SQLiteDatabase(":memory:")
        self._clock = clock
        self._listeners: list[OperationListener] = []
        self._db.executescript(SCHEMA)

    def atomic(self) -> AbstractContextManager[None]:
        """Several changes, all kept or none. Joined by the stores on the same database."""
        return self._db.transaction()

    def subscribe(self, listener: OperationListener) -> None:
        """Call ``listener`` after every change of state. It may be called
        inside :meth:`atomic`, before the change is final, so it must only
        note that something happened and read the operation again later."""
        self._listeners.append(listener)

    def now(self) -> datetime:
        """The time by the clock the journal is kept with."""
        return self._clock()

    # -- Reading ---------------------------------------------------------

    def get(self, operation_id: str) -> Operation | None:
        row = self._db.query_one("SELECT * FROM tool_operations WHERE id = ?", (operation_id,))
        return _load(row) if row else None

    def find(self, context: ToolContext) -> Operation | None:
        """The operation recorded for the call ``context`` describes, if any."""
        key = operation_key(context)
        if key is None:
            return None
        row = self._db.query_one("SELECT * FROM tool_operations WHERE key = ?", (key,))
        return _load(row) if row else None

    def list(
        self,
        *,
        tenant_id: str | None = None,
        status: OperationStatus | None = None,
        run_id: str | None = None,
        limit: int = 50,
    ) -> list[Operation]:
        """Operations of one tenant (``None``: runs without a tenant), most recent first."""
        clauses, params = ["tenant_id IS ?"], [tenant_id]
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        if run_id is not None:
            clauses.append("(run_id = ? OR origin_run_id = ?)")
            params += [run_id, run_id]
        rows = self._db.query(
            f"SELECT * FROM tool_operations WHERE {' AND '.join(clauses)} "  # noqa: S608
            "ORDER BY created_at DESC, id LIMIT ?",
            (*params, limit),
        )
        return [_load(row) for row in rows]

    def events(self, operation_id: str) -> Sequence[OperationEvent]:
        rows = self._db.query(
            "SELECT * FROM tool_operation_events WHERE operation_id = ? ORDER BY rowid",
            (operation_id,),
        )
        return [OperationEvent.model_validate(dict(row)) for row in rows]

    def for_task(self, origin_run_id: str, task_id: str) -> Sequence[Operation]:
        rows = self._db.query(
            "SELECT * FROM tool_operations WHERE origin_run_id = ? AND task_id = ? "
            "ORDER BY created_at, id",
            (origin_run_id, task_id),
        )
        return [_load(row) for row in rows]

    def standing_in_the_way(self, tool: str, arguments: dict[str, Any], context: ToolContext):
        """An operation of the same run, or of one it resumes, with the same
        tool and arguments, that a person rejected or whose outcome is not
        known: making the call again must not get around either."""
        origin = context.origin_run_id or context.run_id
        if origin is None:
            return None
        row = self._db.query_one(
            "SELECT * FROM tool_operations WHERE origin_run_id = ? AND fingerprint = ? "
            "AND (status IN (?, ?) OR cancelled_because = ?) ORDER BY created_at LIMIT 1",
            (
                origin,
                fingerprint(tool, arguments),
                OperationStatus.UNKNOWN.value,
                OperationStatus.NEEDS_REVIEW.value,
                CancelReason.REJECTED.value,
            ),
        )
        return _load(row) if row else None

    # -- Changing --------------------------------------------------------

    def create(
        self,
        tool: Tool,
        arguments: dict[str, Any],
        context: ToolContext,
        *,
        approval_id: str | None = None,
        agent_revision: str | None = None,
        key: str | None = None,
    ) -> Operation:
        """Record an action before anything is sent. Raises
        :class:`OperationConflictError` when the position is already taken."""
        operation = Operation(
            id=uuid.uuid4().hex,
            key=key or operation_key(context) or f"call/{uuid.uuid4().hex}",
            tool=tool.name,
            access=ToolAccess.WRITE if tool.can_write else ToolAccess.READ,
            tool_revision=tool.revision(),
            arguments=arguments,
            fingerprint=fingerprint(tool.name, arguments),
            agent=context.agent,
            agent_revision=agent_revision,
            tenant_id=context.tenant_id,
            run_id=context.run_id,
            origin_run_id=context.origin_run_id or context.run_id,
            task_id=context.task_id,
            approval_id=approval_id,
            created_at=self._clock(),
        )
        values = _dump(operation)
        with self._db.transaction():
            try:
                self._db.execute(
                    f"INSERT INTO tool_operations ({', '.join(values)}) "  # noqa: S608
                    f"VALUES ({', '.join('?' for _ in values)})",
                    tuple(values.values()),
                )
            except sqlite3.IntegrityError:
                raise OperationConflictError(
                    "an action is already recorded for this call"
                ) from None
            self._event(operation, None, f"agent:{context.agent}", None)
        self._changed(operation)
        return operation

    def start(self, operation_id: str, *, actor: str, again: bool = False) -> Operation | None:
        """Claim the operation for one attempt, on the disk before returning.

        ``None``: it is not there to be started (another caller has it, it is
        done, or it was cancelled), so the caller must not run the tool. With
        ``again``, one whose outcome is unknown can be started as well: only
        for a service that recognises its key.
        """
        allowed = {OperationStatus.UNKNOWN if again else OperationStatus.NOT_STARTED}
        return self._move(
            operation_id,
            allowed,
            OperationStatus.IN_PROGRESS,
            actor=actor,
            durable=True,
            attempt=True,
        )

    def finish(
        self,
        operation: Operation,
        status: OperationStatus,
        record: ToolCallRecord,
        *,
        actor: str,
        note: str | None = None,
    ) -> Operation | None:
        """Record how the attempt ``operation`` (as :meth:`start` returned it) ended.

        A late answer still counts when the outcome was already written off as
        unknown, unless a person settled it. ``None``: it no longer counts.
        """
        return self._move(
            operation.id,
            {
                OperationStatus.IN_PROGRESS,
                OperationStatus.UNKNOWN,
                OperationStatus.NEEDS_REVIEW,
            },
            status,
            actor=actor,
            note=note,
            only_attempt=operation.attempts,
            values={"record": record.model_dump_json()},
            durable=True,
        )

    def needs_review(self, operation_id: str, *, note: str | None = None) -> Operation | None:
        """Leave an operation whose outcome is unknown to a person."""
        return self._move(
            operation_id,
            {OperationStatus.UNKNOWN},
            OperationStatus.NEEDS_REVIEW,
            actor="system",
            note=note,
        )

    def cancel(
        self,
        operation_id: str,
        reason: CancelReason,
        *,
        actor: str,
        error: str,
        record: ToolCallRecord | None = None,
    ) -> Operation | None:
        """Settle an operation that was not started: it never will be."""
        current = self.get(operation_id)
        if current is None:
            return None
        record = record or ToolCallRecord(
            tool=current.tool,
            arguments=current.arguments,
            status=ToolCallStatus.DENIED,
            error=error,
            finished_at=self._clock(),
        )
        record.approval_id = current.approval_id
        record.operation_id = current.id
        return self._move(
            operation_id,
            {OperationStatus.NOT_STARTED},
            OperationStatus.CANCELLED,
            actor=actor,
            note=error,
            values={"record": record.model_dump_json(), "cancelled_because": reason.value},
        )

    def reopen(self, operation_id: str, *, actor: str) -> Operation | None:
        """Make an operation cancelled because its run stopped available again."""
        current = self.get(operation_id)
        if current is None or current.cancelled_because is not CancelReason.RUN_ENDED:
            return None
        return self._move(
            operation_id,
            {OperationStatus.CANCELLED},
            OperationStatus.NOT_STARTED,
            actor=actor,
            values={"record": None, "cancelled_because": None, "approval_id": None},
        )

    def hold(self, operation_id: str, approval_id: str) -> None:
        """Tie an operation that was not started to the approval it waits for."""
        self._db.execute(
            "UPDATE tool_operations SET approval_id = ? WHERE id = ? AND status = ?",
            (approval_id, operation_id, OperationStatus.NOT_STARTED.value),
        )

    def hand_over(self, operation_id: str, run_id: str) -> None:
        """The run that made the call is now ``run_id``: it resumed the one before."""
        self._db.execute(
            "UPDATE tool_operations SET run_id = ? WHERE id = ?", (run_id, operation_id)
        )

    def resolve(
        self, operation_id: str, outcome: Outcome, *, actor: str, note: str | None = None
    ) -> Operation:
        """Settle an operation in doubt with what a person found out.

        Nothing is sent: ``done`` records that the action happened, and
        ``not_done`` that it did not, so the agent may ask for it again (as a
        new operation, with its own approval). Raises
        :class:`OperationConflictError` when the outcome is not in doubt.
        """
        current = self.get(operation_id)
        if current is None:
            raise OperationNotFoundError("operation not found")
        done = outcome is Outcome.DONE
        record = ToolCallRecord(
            tool=current.tool,
            arguments=current.arguments,
            status=ToolCallStatus.EXECUTED if done else ToolCallStatus.FAILED,
            result="A person checked: the action was done. Its result was not received."
            if done
            else None,
            error=None if done else "A person checked: the action did not happen.",
            approval_id=current.approval_id,
            operation_id=current.id,
            started_at=current.started_at or self._clock(),
            finished_at=self._clock(),
        )
        resolved = self._move(
            operation_id,
            DOUBTFUL,
            OperationStatus.COMPLETED if done else OperationStatus.FAILED_NO_EFFECT,
            actor=actor,
            note=note,
            values={
                "record": record.model_dump_json(),
                "resolved_by": actor,
                "resolution": outcome.value,
                "note": note,
            },
        )
        if resolved is None:
            now = self.get(operation_id) or current
            raise OperationConflictError(f"operation is {now.status.value}: nothing to resolve")
        return resolved

    def recover(self) -> Sequence[Operation]:
        """Settle what a stopped server left in progress; call once, at startup,
        before anything runs. Returns the operations whose outcome is unknown,
        those it had not got to leave to a person included.

        A read has no effect to be unsure of. For an action, whether it
        happened is unknown.
        """
        rows = self._db.query(
            "SELECT * FROM tool_operations WHERE status = ?",
            (OperationStatus.IN_PROGRESS.value,),
        )
        doubtful = [
            _load(row)
            for row in self._db.query(
                "SELECT * FROM tool_operations WHERE status = ?", (OperationStatus.UNKNOWN.value,)
            )
        ]
        for operation in map(_load, rows):
            write = operation.access is ToolAccess.WRITE
            record = ToolCallRecord(
                tool=operation.tool,
                arguments=operation.arguments,
                status=ToolCallStatus.UNKNOWN if write else ToolCallStatus.FAILED,
                error=f"{_INTERRUPTED}; the action may or may not have happened"
                if write
                else _INTERRUPTED,
                approval_id=operation.approval_id,
                operation_id=operation.id,
                started_at=operation.started_at or self._clock(),
                finished_at=self._clock(),
            )
            done = self.finish(
                operation,
                OperationStatus.UNKNOWN if write else OperationStatus.FAILED_NO_EFFECT,
                record,
                actor="system",
                note=_INTERRUPTED,
            )
            if done is not None and write:
                doubtful.append(done)
        if rows:
            logger.warning(
                "operations interrupted by a restart count=%d doubtful=%d", len(rows), len(doubtful)
            )
        return doubtful

    def _move(
        self,
        operation_id: str,
        allowed: Collection[OperationStatus],
        to: OperationStatus,
        *,
        actor: str,
        note: str | None = None,
        values: dict[str, Any] | None = None,
        only_attempt: int | None = None,
        attempt: bool = False,
        durable: bool = False,
    ) -> Operation | None:
        """Compare-and-set of the state, with its event, in one transaction."""
        now = self._clock().isoformat()
        with self._db.transaction(durable=durable):
            before = self.get(operation_id)
            if (
                before is None
                or before.status not in allowed
                or (only_attempt is not None and before.attempts != only_attempt)
            ):
                return None
            changes: dict[str, Any] = {"status": to.value, **(values or {})}
            if attempt:
                changes["attempts"] = before.attempts + 1
                if before.started_at is None:
                    changes["started_at"] = now
            changes["finished_at"] = now if to in SETTLED else None
            assignments = ", ".join(f"{column} = ?" for column in changes)
            self._db.execute(
                f"UPDATE tool_operations SET {assignments} WHERE id = ?",  # noqa: S608
                (*changes.values(), operation_id),
            )
            after = self.get(operation_id)
            if after is None:  # pragma: no cover - updated just above
                return None
            self._event(after, before.status, actor, note)
        logger.info(
            "operation %s -> %s operation_id=%s tool=%s run_id=%s attempt=%d",
            before.status,
            to,
            after.id,
            after.tool,
            after.run_id,
            after.attempts,
        )
        self._changed(after)
        return after

    def _event(
        self,
        operation: Operation,
        before: OperationStatus | None,
        actor: str,
        note: str | None,
    ) -> None:
        self._db.execute(
            "INSERT INTO tool_operation_events (operation_id, at, from_status, to_status, "
            "attempt, actor, note) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                operation.id,
                self._clock().isoformat(),
                before.value if before else None,
                operation.status.value,
                operation.attempts,
                actor,
                note,
            ),
        )

    def _changed(self, operation: Operation) -> None:
        for listener in self._listeners:
            try:
                listener(operation)
            except Exception:
                logger.exception("operation listener failed operation_id=%s", operation.id)


_JSON_COLUMNS = ("arguments", "record")


def _dump(operation: Operation) -> dict[str, Any]:
    values = operation.model_dump(mode="json")
    for column in _JSON_COLUMNS:
        if values[column] is not None:
            values[column] = json.dumps(values[column], ensure_ascii=False)
    return values


def _load(row: sqlite3.Row) -> Operation:
    values = dict(row)
    for column in _JSON_COLUMNS:
        if values[column] is not None:
            values[column] = json.loads(values[column])
    return Operation.model_validate(values)
