"""Human approval of tool calls.

When an agent calls a tool that needs approval (see
:class:`~app.tools.registry.ApprovalPolicy` and, for runs that involve
images, :func:`~app.tools.registry.floor_requires_approval`), the call is **not run**. An
:class:`Approval` is stored with the exact tool and arguments, together with
the operation it is for (:mod:`app.tools.operations`), and the task that asked
waits. A human then approves or rejects it (``/api/v1/approvals`` or Slack
buttons):

- **approve**: the tool runs with exactly the stored arguments, after every
  check is made again (permission, agent policy, tenant, who asked, tool
  configuration, schema and Guardian): approving a call never lets it get
  around what the agent may do now. The approval ends ``executed`` (with the
  result) or ``failed`` (with the error);
- **reject**: nothing runs; the approval ends ``rejected``;
- **revoke**: the request is withdrawn before it was decided, by a person or
  because its run stopped; it ends ``revoked``;
- nobody decides within ``TOOL_APPROVAL_TTL_SECONDS``: it ends ``expired``.

Whatever the end, the operation is settled with it and the run that waits
goes on from the call that asked, with that outcome (see
:mod:`app.orchestration.engine`).

A request records whether images are involved (``run_has_images``,
``conversation_has_image_history``, ``image_labels``), so whoever decides
knows that it may come from text inside an image. It never holds an image,
text read from one or an attachment id.

Every decision is a compare-and-set on the stored status, so two people
approving at once run the tool once; the operation is claimed separately, so
nothing else can run it either. With an audit log, every decision is
recorded with who made it (``approval.approved``, ``approval.rejected``,
``approval.revoked``, ``approval.expired``). With ``second_person``
(``TOOL_APPROVAL_SECOND_PERSON``), whoever started or resumed the run cannot
approve what it asks for.

After a restart, an approval that was granted but whose tool had not started
runs then (if its deadline has not passed); one whose tool was running ends
``failed``, because whether the action happened is unknown, unless the
service recognises the operation's key and it can be sent again safely.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import uuid
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, Field

from app.core.db import SQLiteDatabase
from app.security.audit import AuditLog, AuditOutcome

from .base import Tool, ToolAccess, ToolCallRecord, ToolCallStatus, ToolContext
from .operations import DOUBTFUL, CancelReason, Operation, OperationJournal, OperationStatus
from .policy import AgentIdentity
from .provenance import TEXT_ONLY, ImageProvenance

logger = logging.getLogger(__name__)


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    #: Approved; the tool is running.
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    #: Withdrawn before anyone decided, by a person or because the run stopped.
    REVOKED = "revoked"
    EXECUTED = "executed"
    FAILED = "failed"


FINAL_STATUSES = frozenset(
    {
        ApprovalStatus.REJECTED,
        ApprovalStatus.EXPIRED,
        ApprovalStatus.REVOKED,
        ApprovalStatus.EXECUTED,
        ApprovalStatus.FAILED,
    }
)


def _now() -> datetime:
    return datetime.now(UTC)


class Approval(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    tool: str
    access: ToolAccess
    arguments: dict[str, Any]
    agent: str
    agent_version: str | None = Field(
        default=None,
        description="Version of the agent that asked, as registered then. Null: no registry.",
    )
    agent_revision: str | None = Field(
        default=None, description="Fingerprint of the agent's definition when it asked."
    )
    tenant_id: str | None = None
    run_id: str | None = None
    task_id: str | None = None
    operation_id: str | None = Field(
        default=None,
        description="The action it is for (``/api/v1/operations``). Null: requested before "
        "operations were recorded.",
    )
    requested_by: list[str] = Field(
        default_factory=list,
        description="Who started the run that asked, and who resumed it, in order.",
    )
    tool_revision: str | None = Field(
        default=None,
        description="Fingerprint of the tool (host, method, path, schema...) when it was asked "
        "for. The call is refused if the tool changed since.",
    )
    status: ApprovalStatus = ApprovalStatus.PENDING
    created_at: datetime = Field(default_factory=_now)
    expires_at: datetime
    decided_at: datetime | None = None
    #: Who decided: ``key:<id>`` (an API key), ``shared-key`` (the shared
    #: RUNS_API_KEY) or ``slack:<user id>``.
    decided_by: str | None = None
    reason: str | None = None
    result: str | None = None
    error: str | None = None
    outcome_unknown: bool = Field(
        default=False,
        description="The tool ran, but nobody can tell whether the action happened: a person "
        "must check (``operation_id``).",
    )
    finished_at: datetime | None = None
    #: Where the request was announced (e.g. Slack channel and message ts).
    notification: dict[str, str] | None = None
    run_has_images: bool | None = Field(
        default=None,
        description="Whether the run that asked was given images itself. Null: requested "
        "before this was recorded.",
    )
    conversation_has_image_history: bool | None = Field(
        default=None,
        description="Whether another run of its conversation was given images, so the request "
        "may come from text derived from them, even when this run was given none. Null: "
        "requested before this was recorded.",
    )
    image_labels: list[str] = Field(
        default_factory=list,
        description="Labels (A1, A2...) of the images the run itself was given.",
    )


class ApprovalNotFoundError(LookupError):
    pass


class ApprovalConflictError(RuntimeError):
    """The approval is not pending (already decided or expired)."""


class ApprovalForbiddenError(PermissionError):
    """This person may not approve this request (``second_person``)."""


class ApprovalStore(Protocol):
    def add(self, approval: Approval) -> None: ...

    def get(self, approval_id: str) -> Approval | None: ...

    def replace_if(self, approval: Approval, expected: ApprovalStatus) -> bool:
        """Store ``approval`` only if the stored status is still ``expected``."""
        ...

    def set_notification(self, approval_id: str, notification: dict[str, str]) -> None: ...

    def list(
        self,
        *,
        tenant_id: str | None,
        any_tenant: bool = False,
        status: ApprovalStatus | None = None,
        run_id: str | None = None,
        limit: int = 50,
    ) -> list[Approval]: ...

    def due(self, now: datetime) -> Sequence[Approval]:
        """Pending approvals whose ``expires_at`` is past."""
        ...

    def with_status(self, status: ApprovalStatus) -> Sequence[Approval]: ...


class InMemoryApprovalStore:
    """For tests and for code that does not need approvals to outlive the process."""

    def __init__(self) -> None:
        self._items: dict[str, Approval] = {}

    def add(self, approval: Approval) -> None:
        self._items[approval.id] = approval.model_copy(deep=True)

    def get(self, approval_id: str) -> Approval | None:
        item = self._items.get(approval_id)
        return item.model_copy(deep=True) if item else None

    def replace_if(self, approval: Approval, expected: ApprovalStatus) -> bool:
        current = self._items.get(approval.id)
        if current is None or current.status is not expected:
            return False
        stored = approval.model_copy(deep=True)
        stored.notification = current.notification
        self._items[approval.id] = stored
        return True

    def set_notification(self, approval_id: str, notification: dict[str, str]) -> None:
        if approval_id in self._items:
            self._items[approval_id].notification = dict(notification)

    def list(
        self,
        *,
        tenant_id: str | None,
        any_tenant: bool = False,
        status: ApprovalStatus | None = None,
        run_id: str | None = None,
        limit: int = 50,
    ) -> list[Approval]:
        items = [
            a
            for a in sorted(self._items.values(), key=lambda a: a.created_at, reverse=True)
            if (any_tenant or a.tenant_id == tenant_id)
            and (status is None or a.status is status)
            and (run_id is None or a.run_id == run_id)
        ]
        return [a.model_copy(deep=True) for a in items[:limit]]

    def due(self, now: datetime) -> Sequence[Approval]:
        return [
            a.model_copy(deep=True)
            for a in self._items.values()
            if a.status is ApprovalStatus.PENDING and a.expires_at <= now
        ]

    def with_status(self, status: ApprovalStatus) -> Sequence[Approval]:
        return [a.model_copy(deep=True) for a in self._items.values() if a.status is status]


SCHEMA = """
CREATE TABLE IF NOT EXISTS tool_approvals (
    id TEXT PRIMARY KEY,
    tenant_id TEXT,
    run_id TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    data TEXT NOT NULL,
    notification TEXT
);
CREATE INDEX IF NOT EXISTS ix_tool_approvals_tenant ON tool_approvals (tenant_id, created_at);
CREATE INDEX IF NOT EXISTS ix_tool_approvals_status ON tool_approvals (status, expires_at);
"""


class SQLiteApprovalStore:
    """Approvals in SQLite, so pending requests survive restarts."""

    def __init__(self, db: SQLiteDatabase):
        self._db = db
        db.executescript(SCHEMA)

    def add(self, approval: Approval) -> None:
        self._db.execute(
            "INSERT INTO tool_approvals (id, tenant_id, run_id, status, created_at, expires_at, "
            "data, notification) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                approval.id,
                approval.tenant_id,
                approval.run_id,
                approval.status.value,
                approval.created_at.isoformat(),
                approval.expires_at.isoformat(),
                approval.model_dump_json(exclude={"notification"}),
                json.dumps(approval.notification) if approval.notification else None,
            ),
        )

    def get(self, approval_id: str) -> Approval | None:
        row = self._db.query_one(
            "SELECT data, notification FROM tool_approvals WHERE id = ?", (approval_id,)
        )
        return _load(row) if row else None

    def replace_if(self, approval: Approval, expected: ApprovalStatus) -> bool:
        changed = self._db.execute(
            "UPDATE tool_approvals SET status = ?, data = ? WHERE id = ? AND status = ?",
            (
                approval.status.value,
                approval.model_dump_json(exclude={"notification"}),
                approval.id,
                expected.value,
            ),
        )
        return changed == 1

    def set_notification(self, approval_id: str, notification: dict[str, str]) -> None:
        self._db.execute(
            "UPDATE tool_approvals SET notification = ? WHERE id = ?",
            (json.dumps(notification), approval_id),
        )

    def list(
        self,
        *,
        tenant_id: str | None,
        any_tenant: bool = False,
        status: ApprovalStatus | None = None,
        run_id: str | None = None,
        limit: int = 50,
    ) -> list[Approval]:
        clauses, params = [], []
        if not any_tenant:
            clauses.append("tenant_id IS ?")
            params.append(tenant_id)
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        if run_id is not None:
            clauses.append("run_id = ?")
            params.append(run_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._db.query(
            f"SELECT data, notification FROM tool_approvals {where} "  # noqa: S608
            "ORDER BY created_at DESC, id LIMIT ?",
            (*params, limit),
        )
        return [_load(row) for row in rows]

    def due(self, now: datetime) -> Sequence[Approval]:
        rows = self._db.query(
            "SELECT data, notification FROM tool_approvals WHERE status = ? AND expires_at <= ?",
            (ApprovalStatus.PENDING.value, now.isoformat()),
        )
        return [_load(row) for row in rows]

    def with_status(self, status: ApprovalStatus) -> Sequence[Approval]:
        rows = self._db.query(
            "SELECT data, notification FROM tool_approvals WHERE status = ?", (status.value,)
        )
        return [_load(row) for row in rows]


def _load(row: sqlite3.Row) -> Approval:
    approval = Approval.model_validate_json(row["data"])
    if row["notification"]:
        approval.notification = json.loads(row["notification"])
    return approval


class ApprovalNotifier(Protocol):
    """Announces approval requests to the people who decide them (e.g. in Slack)."""

    async def created(self, approval: Approval) -> dict[str, str] | None:
        """Announce a new request; return a reference to the announcement, if any."""
        ...

    async def decided(self, approval: Approval) -> None:
        """Update the announcement once the request reached a final state."""
        ...


#: Runs an approved call (the executor's ``run_approved``).
ApprovedRunner = Callable[[Approval], Awaitable[ToolCallRecord]]


class ApprovalService:
    def __init__(
        self,
        store: ApprovalStore,
        *,
        ttl_seconds: float = 86_400,
        notifier: ApprovalNotifier | None = None,
        clock: Callable[[], datetime] = _now,
        audit: AuditLog | None = None,
        second_person: bool = False,
    ):
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self.store = store
        self.ttl = timedelta(seconds=ttl_seconds)
        self.notifier = notifier
        self.audit = audit
        self.second_person = second_person
        self.operations: OperationJournal | None = None
        self._clock = clock
        self._runner: ApprovedRunner | None = None
        self._screen: Callable[[str], str] = str
        #: Approved calls running now, by approval id.
        self._running: dict[str, asyncio.Task[Approval]] = {}

    def bind(
        self,
        runner: ApprovedRunner,
        *,
        operations: OperationJournal | None = None,
        screen: Callable[[str], str] | None = None,
    ) -> None:
        """Set what runs approved calls, where their operations are recorded and
        what checks text a person wrote before a model reads it (done once, at
        startup)."""
        self._runner = runner
        self.operations = operations
        if screen is not None:
            self._screen = screen

    def _atomic(self) -> AbstractContextManager[None]:
        return self.operations.atomic() if self.operations is not None else nullcontext()

    async def request(
        self,
        tool: Tool,
        arguments: dict[str, Any],
        context: ToolContext,
        *,
        provenance: ImageProvenance = TEXT_ONLY,
        identity: AgentIdentity | None = None,
        operation: Operation | None = None,
    ) -> Approval:
        """Store a pending approval for ``tool`` with ``arguments`` and announce
        it, with whether images are involved (``provenance``) and which
        definition of the agent asked (``identity``).

        The action is recorded as an operation at the same time, unless it
        already is (``operation``: asked for again by a run that resumes
        another)."""
        now = self._clock()
        approval = Approval(
            tool=tool.name,
            access=tool.access,
            arguments=arguments,
            agent=context.agent,
            agent_version=identity.version if identity else None,
            agent_revision=identity.revision if identity else None,
            tenant_id=context.tenant_id,
            run_id=context.run_id,
            task_id=context.task_id,
            requested_by=list(context.requested_by),
            tool_revision=tool.revision(),
            created_at=now,
            expires_at=now + self.ttl,
            run_has_images=provenance.run_has_images,
            conversation_has_image_history=provenance.conversation_has_image_history,
            image_labels=list(provenance.image_labels),
        )
        with self._atomic():
            if self.operations is not None:
                if operation is None:
                    operation = self.operations.create(
                        tool,
                        arguments,
                        context,
                        approval_id=approval.id,
                        agent_revision=approval.agent_revision,
                    )
                else:
                    self.operations.hold(operation.id, approval.id)
                approval.operation_id = operation.id
            self.store.add(approval)
        logger.info(
            "approval requested approval_id=%s tool=%s agent=%s run_id=%s",
            approval.id,
            approval.tool,
            approval.agent,
            approval.run_id,
        )
        if self.notifier is not None:
            try:
                ref = await self.notifier.created(approval)
            except Exception:
                logger.exception("approval notification failed approval_id=%s", approval.id)
            else:
                if ref:
                    self.store.set_notification(approval.id, ref)
                    approval.notification = ref
        return approval

    def get(
        self, approval_id: str, *, tenant_id: str | None = None, any_tenant: bool = False
    ) -> Approval:
        approval = self.store.get(approval_id)
        if approval is None or not (any_tenant or approval.tenant_id == tenant_id):
            raise ApprovalNotFoundError("approval not found")
        if approval.status is ApprovalStatus.PENDING and approval.expires_at <= self._clock():
            approval = self._expire(approval) or self.store.get(approval_id) or approval
        return approval

    def list(
        self,
        *,
        tenant_id: str | None = None,
        any_tenant: bool = False,
        status: ApprovalStatus | None = None,
        run_id: str | None = None,
        limit: int = 50,
    ) -> list[Approval]:
        self.expire_due()
        return self.store.list(
            tenant_id=tenant_id, any_tenant=any_tenant, status=status, run_id=run_id, limit=limit
        )

    def expire_due(self) -> Sequence[Approval]:
        """Mark pending approvals past their deadline as expired."""
        expired = []
        for approval in self.store.due(self._clock()):
            if (done := self._expire(approval)) is not None:
                expired.append(done)
        return expired

    def _expire(
        self, approval: Approval, expected: ApprovalStatus = ApprovalStatus.PENDING
    ) -> Approval | None:
        done = self._close(
            approval,
            ApprovalStatus.EXPIRED,
            CancelReason.EXPIRED,
            "approval expired: nobody approved it in time"
            if expected is ApprovalStatus.PENDING
            else "approval expired: its deadline passed before the tool could run",
            actor="system",
            expected=expected,
        )
        if done is not None:
            logger.info("approval expired approval_id=%s", approval.id)
            self._audit("approval.expired", done, actor="system")
        return done

    def _close(
        self,
        approval: Approval,
        status: ApprovalStatus,
        because: CancelReason,
        error: str,
        *,
        actor: str,
        expected: ApprovalStatus = ApprovalStatus.PENDING,
        **changes: Any,
    ) -> Approval | None:
        """End ``approval`` without running its tool, and its operation with it.
        ``None``: it was no longer in the ``expected`` state."""
        done = approval.model_copy(
            update={"status": status, "finished_at": self._clock(), **changes}
        )
        with self._atomic():
            if not self.store.replace_if(done, expected):
                return None
            if self.operations is not None and approval.operation_id is not None:
                self.operations.cancel(approval.operation_id, because, actor=actor, error=error)
        return done

    async def approve(
        self,
        approval_id: str,
        *,
        decided_by: str,
        tenant_id: str | None = None,
        any_tenant: bool = False,
    ) -> Approval:
        """Approve a pending request and run the tool. Returns the final approval."""
        if self._runner is None:
            raise RuntimeError("no runner bound to the approval service")
        pending = self._pending(approval_id, tenant_id=tenant_id, any_tenant=any_tenant)
        if self.second_person and (not pending.requested_by or decided_by in pending.requested_by):
            self._audit("approval.refused", pending, actor=decided_by, outcome=AuditOutcome.DENIED)
            raise ApprovalForbiddenError(
                "someone other than who started the run must approve it"
                + ("" if pending.requested_by else ", and it is not known who started it")
                + " (TOOL_APPROVAL_SECOND_PERSON)"
            )
        approved = pending.model_copy(
            update={
                "status": ApprovalStatus.APPROVED,
                "decided_at": self._clock(),
                "decided_by": decided_by,
            }
        )
        if not self.store.replace_if(approved, ApprovalStatus.PENDING):
            raise ApprovalConflictError("approval was decided by someone else")
        logger.info("approval approved approval_id=%s by=%s", approval_id, decided_by)
        self._audit("approval.approved", approved)
        return await self._run(approved)

    async def _run(self, approved: Approval) -> Approval:
        """Run the approved call to its end, even if who approved it goes away."""
        work = asyncio.ensure_future(self._execute(approved))
        self._running[approved.id] = work
        work.add_done_callback(lambda _: self._running.pop(approved.id, None))
        return await asyncio.shield(work)

    async def _execute(self, approved: Approval) -> Approval:
        if self._runner is None:  # approve() and resume() check it
            raise RuntimeError("no runner bound to the approval service")
        try:
            record = await self._runner(approved)
        except Exception as exc:
            logger.exception("approved tool call crashed approval_id=%s", approved.id)
            record = ToolCallRecord(
                tool=approved.tool,
                status=ToolCallStatus.FAILED,
                error=f"unexpected error: {type(exc).__name__}",
            )
        final = self._finished(approved, record)
        self.store.replace_if(final, ApprovalStatus.APPROVED)
        logger.info("approval finished approval_id=%s status=%s", approved.id, final.status)
        await self._notify_decided(final)
        return final

    def _finished(self, approval: Approval, record: ToolCallRecord) -> Approval:
        executed = record.status is ToolCallStatus.EXECUTED
        return approval.model_copy(
            update={
                "status": ApprovalStatus.EXECUTED if executed else ApprovalStatus.FAILED,
                "result": record.result,
                "error": record.error,
                "outcome_unknown": record.status is ToolCallStatus.UNKNOWN,
                "finished_at": self._clock(),
            }
        )

    async def reject(
        self,
        approval_id: str,
        *,
        decided_by: str,
        reason: str | None = None,
        tenant_id: str | None = None,
        any_tenant: bool = False,
    ) -> Approval:
        pending = self._pending(approval_id, tenant_id=tenant_id, any_tenant=any_tenant)
        error = "rejected by a person: the action was not done"
        if reason:
            error += f". Reason given: {self._screen(reason)}"
        rejected = self._close(
            pending,
            ApprovalStatus.REJECTED,
            CancelReason.REJECTED,
            error,
            actor=decided_by,
            decided_at=self._clock(),
            decided_by=decided_by,
            reason=reason,
        )
        if rejected is None:
            raise ApprovalConflictError("approval was decided by someone else")
        logger.info("approval rejected approval_id=%s by=%s", approval_id, decided_by)
        self._audit("approval.rejected", rejected)
        await self._notify_decided(rejected)
        return rejected

    async def revoke(
        self,
        approval_id: str,
        *,
        revoked_by: str,
        reason: str | None = None,
        tenant_id: str | None = None,
        any_tenant: bool = False,
    ) -> Approval:
        """Withdraw a request nobody decided yet: its tool will not run."""
        pending = self._pending(approval_id, tenant_id=tenant_id, any_tenant=any_tenant)
        error = "the request was withdrawn by a person: the action was not done"
        if reason:
            error += f". Reason given: {self._screen(reason)}"
        revoked = self._revoke(pending, CancelReason.REVOKED, error, reason, actor=revoked_by)
        if revoked is None:
            raise ApprovalConflictError("approval was decided by someone else")
        await self._notify_decided(revoked)
        return revoked

    def _revoke(
        self,
        pending: Approval,
        because: CancelReason,
        error: str,
        reason: str | None,
        *,
        actor: str,
    ) -> Approval | None:
        revoked = self._close(
            pending,
            ApprovalStatus.REVOKED,
            because,
            error,
            actor=actor,
            decided_at=self._clock(),
            decided_by=actor,
            reason=reason,
        )
        if revoked is not None:
            logger.info("approval revoked approval_id=%s by=%s", pending.id, actor)
            self._audit("approval.revoked", revoked)
        return revoked

    def run_ended(self, run_id: str, *, reason: str) -> Sequence[Approval]:
        """Withdraw what a run that stopped was still waiting for. A run that
        resumes it asks again. Returns the withdrawn requests; announce them
        with :meth:`announce`."""
        revoked = []
        for pending in self.store.list(
            tenant_id=None,
            any_tenant=True,
            status=ApprovalStatus.PENDING,
            run_id=run_id,
            limit=10_000,
        ):
            if pending.operation_id is None:
                continue  # Asked before operations were recorded: stands on its own.
            error = f"not done: {reason}"
            if (
                done := self._revoke(pending, CancelReason.RUN_ENDED, error, reason, actor="system")
            ) is not None:
                revoked.append(done)
        return revoked

    async def announce(self, approvals: Sequence[Approval]) -> None:
        """Update the announcements of requests that ended without a decision."""
        for approval in approvals:
            await self._notify_decided(approval)

    def _audit(
        self,
        action: str,
        approval: Approval,
        *,
        actor: str | None = None,
        outcome: AuditOutcome = AuditOutcome.SUCCESS,
    ) -> None:
        if self.audit is None:
            return
        self.audit.record(
            action,
            actor=actor or approval.decided_by or "unknown",
            tenant_id=approval.tenant_id,
            outcome=outcome,
            target_type="approval",
            target_id=approval.id,
            details={
                "tool": approval.tool,
                "agent": approval.agent,
                "run_id": approval.run_id,
                "operation_id": approval.operation_id,
            },
        )

    def _pending(self, approval_id: str, *, tenant_id: str | None, any_tenant: bool) -> Approval:
        approval = self.get(approval_id, tenant_id=tenant_id, any_tenant=any_tenant)
        if approval.status is not ApprovalStatus.PENDING:
            raise ApprovalConflictError(f"approval is {approval.status.value}, not pending")
        return approval

    async def _notify_decided(self, approval: Approval) -> None:
        if self.notifier is None:
            return
        try:
            await self.notifier.decided(approval)
        except Exception:
            logger.exception("approval notification failed approval_id=%s", approval.id)

    def settle(self, operation: Operation) -> Approval | None:
        """Correct an approval that ended ``failed`` because its outcome was in
        doubt, once a person settled ``operation``."""
        if operation.approval_id is None or operation.record is None:
            return None
        approval = self.store.get(operation.approval_id)
        if approval is None or approval.status is not ApprovalStatus.FAILED:
            return None
        final = self._finished(approval, operation.record)
        return final if self.store.replace_if(final, ApprovalStatus.FAILED) else None

    def recover(self) -> int:
        """Bring the approvals a stopped server left running in line with their
        operations. Call once at startup, after the journal's own recovery.

        Those whose tool ran end as it did, those in doubt end ``failed``, and
        those whose tool can still run are left for :meth:`resume`. Returns
        how many ended ``failed`` because the outcome is unknown.
        """
        count = 0
        for approval in self.store.with_status(ApprovalStatus.APPROVED):
            operation = self._operation(approval)
            if operation is not None and operation.settled and operation.record is not None:
                self.store.replace_if(
                    self._finished(approval, operation.record), ApprovalStatus.APPROVED
                )
                continue
            if operation is not None and operation.status in (
                OperationStatus.NOT_STARTED,
                OperationStatus.UNKNOWN,
            ):
                continue
            failed = approval.model_copy(
                update={
                    "status": ApprovalStatus.FAILED,
                    "error": "interrupted: the server stopped while the tool was running; "
                    "the action may or may not have happened",
                    "outcome_unknown": True,
                    "finished_at": self._clock(),
                }
            )
            if self.store.replace_if(failed, ApprovalStatus.APPROVED):
                count += 1
        if count:
            logger.warning("approvals interrupted by a restart marked failed count=%d", count)
        return count

    async def resume(self) -> int:
        """Run what was approved and did not get to run. Returns how many.

        Safe to call at any time: the operation can only be claimed once.
        """
        if self._runner is None:
            return 0
        count = 0
        for approval in self.store.with_status(ApprovalStatus.APPROVED):
            operation = self._operation(approval)
            if approval.id in self._running or operation is None:
                continue
            if operation.status is OperationStatus.NOT_STARTED:
                if approval.expires_at <= self._clock():
                    if (done := self._expire(approval, ApprovalStatus.APPROVED)) is not None:
                        await self._notify_decided(done)
                    continue
            elif operation.status not in DOUBTFUL and not operation.settled:
                continue
            logger.info("approved call taken up again approval_id=%s", approval.id)
            await self._run(approval)
            count += 1
        return count

    def _operation(self, approval: Approval) -> Operation | None:
        if self.operations is None or approval.operation_id is None:
            return None
        return self.operations.get(approval.operation_id)

    async def tidy(self) -> None:
        """Periodic work: expire what nobody decided, and run what was approved
        and could not run then."""
        for expired in self.expire_due():
            await self._notify_decided(expired)
        await self.resume()

    async def drain(self, grace_seconds: float) -> None:
        """Wait for the approved calls that are running."""
        if self._running:
            await asyncio.wait(set(self._running.values()), timeout=grace_seconds)
