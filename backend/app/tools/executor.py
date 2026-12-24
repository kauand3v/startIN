"""The execution boundary every tool call goes through.

For each call an agent makes, :class:`ToolExecutor`, in this order:

1. resolves the tool among the tools **granted to that agent** (anything
   else, including a registered tool the agent was not granted, is denied),
   and refuses a tool the run's tenant may not use: one that belongs to
   another tenant, or one the tenant permissions do not allow
   (:mod:`app.security.tenants`). With an agent policy
   (:mod:`app.governance`), it also refuses an agent that is suspended or may
   not run, and a tool the agent's registration does not grant;
2. checks the arguments are a JSON object that matches the tool's schema;
3. asks the Guardian to check the arguments (credentials, blocked patterns),
   so an agent cannot send a secret it saw to an external system, and the
   agent policy whether the agent may use these arguments;
4. if the approval policy or the agent policy says so, stores an approval request and returns
   ``pending_approval`` without running anything. In a run with images, or a
   later run of its conversation, the approval floor
   (:func:`~app.tools.registry.floor_requires_approval`) holds every call but
   low-risk reads as well, whatever the policy says; a call is refused when
   it cannot be told whether the run is one of those;
5. otherwise runs the tool within ``TOOL_TIMEOUT_SECONDS``;
6. asks the Guardian to check the result before the model sees it, and caps
   it at ``TOOL_MAX_RESULT_CHARS``.

Every outcome is a :class:`~app.tools.base.ToolCallRecord`; nothing raises
to the agent except cancellation. Calls are logged with tool, agent, run,
status and latency, never with arguments or results. Each call is also a
``tool.call`` span in the run's trace, a ``tool.called`` audit event and a
metric (Phase 5); none of them holds arguments or results. The audit event
says which definition of the agent was in force and, for a call the agent
policy refused, why (``denied_by``).

A call that a human approved is checked again before it runs, everything
included: an agent suspended meanwhile, a grant that expired, a tenant that
lost the agent or the tool, a revoked API key or a tool whose configuration
changed stops it.

**An action runs once.** A call that can write, or that a human must approve,
is an operation of the journal (:mod:`app.tools.operations`), claimed on the
disk before the tool runs. Making the same call again (a task retried, a run
resumed, a restart) finds the operation and returns what is recorded:

- it is done, or it certainly did nothing: that outcome;
- it was never sent: it goes through every check again, then runs or waits;
- nobody knows whether it happened: ``unknown``, and a person must check. It
  is only sent again when the tool's service recognises the operation's key
  (:attr:`~app.tools.base.Tool.idempotency_window`), with the same key, within
  that window and at most ``TOOL_IDEMPOTENT_ATTEMPTS`` times.

An operation that cannot be recorded is not run. A call interrupted while it
runs (time limit, cancellation, shutdown) gets a moment to answer, so that its
outcome is known more often. The same action (tool and arguments) asked for
again under another name is refused while the first is in doubt, and after a
person rejected it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from pydantic import BaseModel, Field

from app.core.llm import Message, ToolCall, ToolDefinition
from app.observability.tracing import span
from app.security.audit import AuditLog, AuditOutcome
from app.security.tenants import TenantPermissions

from .approvals import Approval, ApprovalService
from .base import (
    Effect,
    Tool,
    ToolAccess,
    ToolCallRecord,
    ToolCallStatus,
    ToolContext,
    ToolError,
    model_name,
)
from .operations import (
    CancelReason,
    Operation,
    OperationConflictError,
    OperationJournal,
    OperationStatus,
    Outcome,
    fingerprint,
)
from .policy import ALLOWED, AgentPolicy, PolicyDecision
from .provenance import ImageProvenance, current_image_provenance, involves_images
from .registry import (
    ApprovalPolicy,
    ToolPermissions,
    ToolRegistry,
    floor_requires_approval,
)
from .schema import argument_errors

logger = logging.getLogger(__name__)

_DESCRIPTION_FOR_PLANNER = 120
#: Stand in a stored conversation for what the Guardian blocks in it.
ARGUMENTS_WITHHELD = "[arguments withheld by the Guardian]"
_TEXT_WITHHELD = "[withheld by the Guardian]"
#: How long a call in progress may still answer once its task is being stopped.
INTERRUPTED_GRACE_SECONDS = 3.0
#: Attempts at writing down how an operation ended, and the wait between them.
_JOURNAL_ATTEMPTS = 3
_JOURNAL_RETRY_SECONDS = 0.2

#: Why whoever asked for the work may no longer have it done, or ``None``.
RequesterCheck = Callable[[str], str | None]


class ToolLimits(BaseModel):
    """Execution limits for tools.

    - ``TOOL_TIMEOUT_SECONDS``: time limit for one tool call.
    - ``TOOL_MAX_CALLS_PER_TASK``: most tool calls one agent task may make.
    - ``TOOL_MAX_RESULT_CHARS``: longest tool result given to the model.
    - ``TOOL_IDEMPOTENT_ATTEMPTS``: most times one action is sent to a service
      that recognises its idempotency key, when its outcome is unknown. An
      action on any other service is sent once.
    """

    timeout_seconds: float = Field(default=30.0, gt=0)
    max_calls_per_task: int = Field(default=5, ge=1, le=50)
    max_result_chars: int = Field(default=8_000, ge=200)
    idempotent_attempts: int = Field(default=3, ge=1, le=10)
    #: Wait before sending an action again; doubles every time.
    retry_backoff_seconds: float = Field(default=1.0, ge=0)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ToolLimits:
        env = os.environ if env is None else env
        keys = {
            "timeout_seconds": "TOOL_TIMEOUT_SECONDS",
            "max_calls_per_task": "TOOL_MAX_CALLS_PER_TASK",
            "max_result_chars": "TOOL_MAX_RESULT_CHARS",
            "idempotent_attempts": "TOOL_IDEMPOTENT_ATTEMPTS",
        }
        values = {
            field: value for field, key in keys.items() if (value := env.get(key, "").strip())
        }
        return cls.model_validate(values)


class Finding(Protocol):
    detail: str


class ToolCallObserver(Protocol):
    """Receives one report per call (:class:`app.observability.Metrics`)."""

    def tool_call(self, tool: str, status: str, seconds: float) -> None: ...

    def operation_in_doubt(self, tool: str) -> None: ...


_OUTCOMES = {
    ToolCallStatus.EXECUTED: AuditOutcome.SUCCESS,
    ToolCallStatus.PENDING_APPROVAL: AuditOutcome.SUCCESS,
    ToolCallStatus.FAILED: AuditOutcome.FAILURE,
    ToolCallStatus.UNKNOWN: AuditOutcome.FAILURE,
    ToolCallStatus.DENIED: AuditOutcome.DENIED,
}


class ToolGuard(Protocol):
    """What the executor needs from the Guardian (:class:`app.agents.GuardianAgent`)."""

    def check_tool_data(
        self, text: str, *, target: str, task_id: str | None = None
    ) -> list[Finding]: ...


def _now() -> datetime:
    return datetime.now(UTC)


class ToolExecutor:
    def __init__(
        self,
        registry: ToolRegistry,
        permissions: ToolPermissions,
        policy: ApprovalPolicy | None = None,
        *,
        limits: ToolLimits | None = None,
        guard: ToolGuard | None = None,
        approvals: ApprovalService | None = None,
        audit: AuditLog | None = None,
        metrics: ToolCallObserver | None = None,
        tenant_permissions: TenantPermissions | None = None,
        agent_policy: AgentPolicy | None = None,
        operations: OperationJournal | None = None,
        requester_check: RequesterCheck | None = None,
    ):
        permissions.validate(registry)
        policy = policy or ApprovalPolicy()
        policy.validate(registry)
        self.registry = registry
        self.permissions = permissions
        self.policy = policy
        self.limits = limits or ToolLimits()
        self.guard = guard
        self.approvals = approvals
        self.audit = audit
        self.metrics = metrics
        self.tenant_permissions = tenant_permissions
        self.agent_policy = agent_policy
        #: Where actions are recorded before they run. Without one, a private
        #: journal in memory: nothing it knows outlives the process.
        self.operations = operations or OperationJournal()
        self.requester_check = requester_check
        if approvals is not None:
            approvals.bind(self.run_approved, operations=self.operations, screen=self._screen_text)

    def toolbox(self, agent: str) -> AgentToolbox | None:
        """The tools granted to ``agent``, or ``None`` when it has none."""
        tools = self.permissions.tools_for(agent, self.registry)
        return AgentToolbox(self, agent, tools) if tools else None

    def check_agents(self, agents: list[str]) -> None:
        """Fail on grants to agents that do not exist or cannot use tools."""
        for agent in self.permissions.agents():
            if agent not in agents:
                raise ValueError(
                    f"tool permissions name agent {agent!r}, which cannot use tools "
                    f"(agents with tools: {', '.join(sorted(agents))})"
                )

    def serves(self, tool: Tool, tenant_id: str | None) -> bool:
        """Whether runs of ``tenant_id`` may use ``tool`` (grants aside)."""
        if tool.tenant_id is not None and tool.tenant_id != tenant_id:
            return False
        permissions = self.tenant_permissions
        return permissions is None or permissions.allows_tool(tenant_id, tool.name)

    def agent_decision(self, agent: str, tool: Tool, tenant_id: str | None) -> PolicyDecision:
        """What the agent policy says of ``agent`` using ``tool`` (grants of the
        tools file aside), whatever the arguments."""
        policy = self.agent_policy
        return ALLOWED if policy is None else policy.check_tool(agent, tool, tenant_id)

    def requires_approval(
        self,
        tool: Tool,
        provenance: ImageProvenance | None,
        decision: PolicyDecision = ALLOWED,
    ) -> bool:
        """Whether a call of ``tool`` is held for a human: the approval policy,
        the agent policy's ``decision``, or the floor of runs that involve
        images (``None``: not known, so the floor applies). Each can only add."""
        return (
            self.policy.requires_approval(tool)
            or decision.requires_approval
            or (involves_images(provenance) and floor_requires_approval(tool))
        )

    async def call(self, call: ToolCall, context: ToolContext) -> ToolCallRecord:
        """Run (or hold for approval) one tool call made by ``context.agent``,
        or say what came of it if it was already made (``context.sequence``)."""
        started = time.perf_counter()
        tool = self.registry.by_model_name(call.name) or (
            self.registry.get(call.name) if call.name in self.registry else None
        )
        replayed = False
        with span("tool.call", tool=tool.name if tool else call.name) as call_span:
            known = self.operations.find(context)
            if known is not None:
                record, replayed = await self._again(known, tool, call, context)
            else:
                record = await self._first(tool, call, context)
            call_span.set(status=record.status.value, approval_id=record.approval_id)
            if record.status in (
                ToolCallStatus.FAILED,
                ToolCallStatus.DENIED,
                ToolCallStatus.UNKNOWN,
            ):
                call_span.fail(record.error or record.status.value)
            if replayed:
                call_span.set(replayed=True)
        if replayed:
            # Nothing happened now; what did was logged and audited then.
            logger.info(
                "tool call answered from the journal tool=%s run_id=%s operation_id=%s status=%s",
                record.tool,
                context.run_id,
                record.operation_id,
                record.status,
            )
        else:
            self._log(record, context, started, actor=f"agent:{context.agent}")
        return record

    async def _first(
        self, tool: Tool | None, call: ToolCall, context: ToolContext
    ) -> ToolCallRecord:
        """A call that was not made before."""
        if tool is None or not self.permissions.allowed(context.agent, tool.name):
            return _denied(call.name, f"tool {call.name!r} is not available to this agent")
        if (refused := self._not_served(tool, context)) is not None:
            return refused
        if call.invalid_arguments == ARGUMENTS_WITHHELD:
            record = _denied(tool.name, "blocked by guardian: its arguments were not kept")
            record.arguments_withheld = True
            return record
        if call.invalid_arguments is not None:
            return _denied(tool.name, "arguments are not a JSON object")
        refused, decision = self._precheck(tool, call.arguments, context)
        if refused is not None:
            return refused
        return await self._proceed(tool, call.arguments, context, decision)

    async def _proceed(
        self,
        tool: Tool,
        arguments: dict[str, Any],
        context: ToolContext,
        decision: PolicyDecision,
        operation: Operation | None = None,
    ) -> ToolCallRecord:
        """Hold or run a call that passed every check. ``operation``: it is
        recorded already, and nothing was sent."""
        provenance = current_image_provenance()
        if provenance is None:
            record = _denied(tool.name, "not run: cannot tell whether the run involves images")
            return self._refuse(operation, record)
        held = self.requires_approval(tool, provenance, decision)
        if (held or tool.can_write) and operation is None:
            twin = self.operations.standing_in_the_way(tool.name, arguments, context)
            if twin is not None:
                return _denied(tool.name, _in_the_way(twin), arguments)
        if held:
            return await self._hold(tool, arguments, context, provenance, operation)
        if not tool.can_write and operation is None:
            return await self._read(tool, arguments, context)
        if operation is None:
            try:
                operation = self.operations.create(
                    tool, arguments, context, agent_revision=self._revision(context.agent)
                )
            except Exception as exc:
                return self._not_recorded(tool, arguments, exc)
        return await self._run_operation(operation, tool, arguments, context)

    async def _again(
        self, operation: Operation, tool: Tool | None, call: ToolCall, context: ToolContext
    ) -> tuple[ToolCallRecord, bool]:
        """The same call as before: one that is already recorded. And whether
        the answer is only what is recorded, with nothing done or decided now."""
        name = tool.name if tool is not None else call.name
        if operation.fingerprint != fingerprint(name, call.arguments):
            # The position is taken by another action: whatever led here, what
            # was recorded does not describe this call. Never guess.
            return (
                _denied(name, "not run: another action is recorded for this step of the task"),
                False,
            )
        if context.run_id is not None and operation.run_id != context.run_id:
            self.operations.hand_over(operation.id, context.run_id)
        if operation.cancelled_because is CancelReason.RUN_ENDED:
            operation = (
                self.operations.reopen(operation.id, actor=f"agent:{context.agent}") or operation
            )
        send_again = operation.status is OperationStatus.UNKNOWN and self._may_send_again(
            operation, tool
        )
        not_sent = operation.status is OperationStatus.NOT_STARTED and operation.approval_id is None
        if not (send_again or not_sent):
            return self._recorded(operation), True
        refused, decision = self._recheck(tool, name, call.arguments, context)
        if refused is not None or tool is None:
            refused = refused or _denied(name, "tool is not configured")
            return self._refuse(operation, refused), False
        if send_again:
            return await self._run_operation(operation, tool, call.arguments, context), False
        return await self._proceed(tool, call.arguments, context, decision, operation), False

    def _refuse(self, operation: Operation | None, record: ToolCallRecord) -> ToolCallRecord:
        """Settle ``operation`` with a refusal, if nothing was sent. One in
        doubt stays so: what refuses it now does not undo what was sent."""
        if operation is None:
            return record
        if operation.status is OperationStatus.UNKNOWN:
            self.operations.needs_review(operation.id, note=record.error)
        else:
            self.operations.cancel(
                operation.id,
                CancelReason.REFUSED,
                actor="system",
                error=record.error or "refused",
                record=record,
            )
        return self._recorded(self.operations.get(operation.id) or operation)

    def recorded(self, context: ToolContext) -> ToolCallRecord | None:
        """What the journal says of the call ``context`` describes, if it holds it."""
        operation = self.operations.find(context)
        return self._recorded(operation) if operation is not None else None

    def outcome(self, operation_id: str) -> ToolCallRecord | None:
        """What the journal says of an operation, as its agent sees it."""
        operation = self.operations.get(operation_id)
        return self._recorded(operation) if operation is not None else None

    def _recorded(self, operation: Operation) -> ToolCallRecord:
        if operation.settled and operation.record is not None:
            return operation.record.model_copy(deep=True)
        if operation.status is OperationStatus.NOT_STARTED:
            return ToolCallRecord(
                tool=operation.tool,
                arguments=operation.arguments,
                status=ToolCallStatus.PENDING_APPROVAL,
                approval_id=operation.approval_id,
                operation_id=operation.id,
                started_at=operation.created_at,
            )
        record = operation.record
        return ToolCallRecord(
            tool=operation.tool,
            arguments=operation.arguments,
            status=ToolCallStatus.UNKNOWN,
            error=(record.error if record is not None else None)
            or "the action is being done; its outcome is not known yet",
            approval_id=operation.approval_id,
            operation_id=operation.id,
            started_at=operation.started_at or operation.created_at,
        )

    async def run_approved(self, approval: Approval) -> ToolCallRecord:
        """Run a call a human approved, after checking it again."""
        started = time.perf_counter()
        operation = self._approved_operation(approval)
        context = ToolContext(
            agent=approval.agent,
            run_id=approval.run_id,
            task_id=approval.task_id,
            tenant_id=approval.tenant_id,
            requested_by=approval.requested_by,
        )
        if operation is None or (
            operation.fingerprint != fingerprint(approval.tool, approval.arguments)
            or operation.approval_id != approval.id
        ):
            record = _denied(approval.tool, "not run: the approval does not match its operation")
        elif operation.status in (OperationStatus.NOT_STARTED, OperationStatus.UNKNOWN):
            record = await self._run_approved(approval, operation, context)
        else:  # Done already, in doubt, or being done by someone else.
            record = self._recorded(operation)
        record.approval_id = approval.id
        self._log(record, context, started, actor=approval.decided_by or "unknown")
        return record

    def _approved_operation(self, approval: Approval) -> Operation | None:
        if approval.operation_id is not None:
            return self.operations.get(approval.operation_id)
        # Asked for before operations were recorded: recorded now, under the
        # approval's own name, so that it cannot run twice either.
        if approval.tool not in self.registry:
            return None
        key = f"approval/{approval.id}"
        context = ToolContext(
            agent=approval.agent,
            run_id=approval.run_id,
            task_id=approval.task_id,
            tenant_id=approval.tenant_id,
        )
        try:
            return self.operations.create(
                self.registry.get(approval.tool),
                approval.arguments,
                context,
                approval_id=approval.id,
                agent_revision=approval.agent_revision,
                key=key,
            )
        except OperationConflictError:
            return None

    async def _run_approved(
        self, approval: Approval, operation: Operation, context: ToolContext
    ) -> ToolCallRecord:
        tool = self.registry.get(approval.tool) if approval.tool in self.registry else None
        refused, _ = self._recheck(tool, approval.tool, approval.arguments, context)
        if (
            refused is None
            and tool is not None
            and approval.tool_revision is not None
            and approval.tool_revision != tool.revision()
        ):
            refused = _denied(
                tool.name,
                "not run: the tool's configuration changed after the approval was asked for",
                approval.arguments,
            )
        if refused is not None or tool is None:
            return self._refuse(
                operation, refused or _denied(approval.tool, "tool is no longer configured")
            )
        if operation.status is OperationStatus.UNKNOWN and not self._may_send_again(
            operation, tool
        ):
            self.operations.needs_review(operation.id)
            return self._recorded(self.operations.get(operation.id) or operation)
        return await self._run_operation(operation, tool, approval.arguments, context)

    def _recheck(
        self, tool: Tool | None, name: str, arguments: dict[str, Any], context: ToolContext
    ) -> tuple[ToolCallRecord | None, PolicyDecision]:
        """Every check of a call, made again when it is about to run."""
        if tool is None:
            return _denied(name, "tool is no longer configured"), ALLOWED
        if not self.permissions.allowed(context.agent, tool.name):
            return (
                _denied(tool.name, f"agent {context.agent!r} may no longer use the tool"),
                ALLOWED,
            )
        if (refused := self._not_served(tool, context)) is not None:
            return refused, ALLOWED
        return self._precheck(tool, arguments, context)

    def _not_served(self, tool: Tool, context: ToolContext) -> ToolCallRecord | None:
        """A denial record unless the tenant, the agent as registered, and who
        asked for the work may have ``tool`` used, now."""
        if not self.serves(tool, context.tenant_id):
            return _denied(tool.name, f"tool {tool.name!r} is not available for this tenant")
        permissions = self.tenant_permissions
        if permissions is not None and not permissions.allows_agent(
            context.tenant_id, context.agent
        ):
            return _denied(tool.name, f"agent {context.agent!r} is not available for this tenant")
        decision = self.agent_decision(context.agent, tool, context.tenant_id)
        if not decision.allowed:
            return _denied_by_policy(tool.name, decision)
        if self.requester_check is not None and context.requested_by:
            # Whoever resumed a run answers for it from then on.
            refused = self.requester_check(context.requested_by[-1])
            if refused is not None:
                return _denied(tool.name, f"not run: {refused}")
        return None

    def _precheck(
        self, tool: Tool, arguments: dict[str, Any], context: ToolContext
    ) -> tuple[ToolCallRecord | None, PolicyDecision]:
        """A denial record if the arguments are invalid, blocked or not allowed
        to the agent, else ``None``; and what the agent policy decided."""
        findings = (
            self.guard.check_tool_data(
                _as_text(arguments),
                target="tool_arguments",
                task_id=context.task_id,
            )
            if self.guard is not None
            else []
        )
        # Blocked arguments are not stored, valid or not; what is wrong with
        # them may quote them.
        problems = argument_errors(tool.input_schema, arguments)
        if problems and not findings:
            return (
                _denied(tool.name, "invalid arguments: " + "; ".join(problems), arguments),
                ALLOWED,
            )
        if findings:
            record = _denied(
                tool.name, "blocked by guardian: " + "; ".join(f.detail for f in findings)
            )
            record.arguments_withheld = True
            return record, ALLOWED
        if self.agent_policy is None:
            return None, ALLOWED
        decision = self.agent_policy.check_call(context.agent, tool, arguments, context.tenant_id)
        if not decision.allowed:
            return _denied_by_policy(tool.name, decision, arguments), decision
        return None, decision

    def _revision(self, agent: str) -> str | None:
        identity = self.agent_policy.identity(agent) if self.agent_policy else None
        return identity.revision if identity is not None else None

    async def _hold(
        self,
        tool: Tool,
        arguments: dict[str, Any],
        context: ToolContext,
        provenance: ImageProvenance,
        operation: Operation | None,
    ) -> ToolCallRecord:
        if self.approvals is None:
            record = _denied(
                tool.name, "this tool needs human approval, but approvals are not configured"
            )
            return self._refuse(operation, record)
        try:
            approval = await self.approvals.request(
                tool,
                arguments,
                context,
                provenance=provenance,
                identity=self.agent_policy.identity(context.agent) if self.agent_policy else None,
                operation=operation,
            )
        except Exception as exc:
            return self._not_recorded(tool, arguments, exc)
        return ToolCallRecord(
            tool=tool.name,
            arguments=arguments,
            status=ToolCallStatus.PENDING_APPROVAL,
            approval_id=approval.id,
            operation_id=approval.operation_id,
            finished_at=_now(),
        )

    def _not_recorded(
        self, tool: Tool, arguments: dict[str, Any], exc: Exception
    ) -> ToolCallRecord:
        """An action nobody could prove was started is not started."""
        logger.error(
            "tool not run, its operation was not recorded tool=%s", tool.name, exc_info=exc
        )
        record = ToolCallRecord(tool=tool.name, arguments=arguments, status=ToolCallStatus.FAILED)
        record.error = "not run: the action could not be recorded first"
        record.finished_at = _now()
        return record

    async def _run_operation(
        self,
        operation: Operation,
        tool: Tool,
        arguments: dict[str, Any],
        context: ToolContext,
    ) -> ToolCallRecord:
        """Claim ``operation`` and run its tool; again, with the same key, when
        the outcome is unknown and the tool's service recognises the key."""
        actor = f"agent:{context.agent}"
        while True:
            again = operation.status is OperationStatus.UNKNOWN
            try:
                claimed = self.operations.start(operation.id, actor=actor, again=again)
            except Exception as exc:
                record = self._not_recorded(tool, arguments, exc)
                record.operation_id = operation.id
                return record
            if claimed is None:
                # Someone else has it, or settled it meanwhile.
                return self._recorded(self.operations.get(operation.id) or operation)
            record = await self._attempt(claimed, tool, arguments, context)
            operation = self.operations.get(claimed.id) or claimed
            if operation.status is not OperationStatus.UNKNOWN:
                return record
            if self._may_send_again(operation, tool):
                await asyncio.sleep(
                    self.limits.retry_backoff_seconds * 2 ** (operation.attempts - 1)
                )
                refused, _ = self._recheck(tool, tool.name, arguments, context)
                if refused is None:
                    continue
                self.operations.needs_review(operation.id, note=refused.error)
            else:
                self.operations.needs_review(operation.id)
            self._in_doubt(operation, context)
            return record

    def _may_send_again(self, operation: Operation, tool: Tool | None) -> bool:
        """Whether an action that may have happened can be sent again without
        doing it twice: only while the service still recognises its key."""
        if tool is None or tool.idempotency_window is None or operation.started_at is None:
            return False
        if operation.tool_revision != tool.revision():
            return False
        if operation.attempts >= self.limits.idempotent_attempts:
            return False
        sent = self.operations.now() - operation.started_at
        return sent < timedelta(seconds=tool.idempotency_window)

    async def _attempt(
        self,
        operation: Operation,
        tool: Tool,
        arguments: dict[str, Any],
        context: ToolContext,
    ) -> ToolCallRecord:
        """One attempt at a claimed operation: run the tool, and write down
        what came of it whatever happens to the caller."""
        timeout = self.limits.timeout_seconds
        call = asyncio.ensure_future(tool.perform(arguments, idempotency_key=operation.id))
        try:
            await asyncio.wait({call}, timeout=timeout)
        except asyncio.CancelledError:
            # The task is being stopped. What was sent cannot be unsent, so
            # give the answer a moment before writing the outcome off.
            try:
                await asyncio.wait({call}, timeout=INTERRUPTED_GRACE_SECONDS)
            except asyncio.CancelledError:
                pass
            call.cancel()
            await asyncio.wait({call}, timeout=0)
            record, status = self._outcome(call, operation, tool, arguments, context, None)
            self._write_down(operation, status, record)
            if status is OperationStatus.UNKNOWN and not self._may_send_again(operation, tool):
                self.operations.needs_review(operation.id)
                self._in_doubt(operation, context)
            raise
        if not call.done():
            call.cancel()
            await asyncio.wait({call}, timeout=INTERRUPTED_GRACE_SECONDS)
        record, status = self._outcome(call, operation, tool, arguments, context, timeout)
        for attempt in range(1, _JOURNAL_ATTEMPTS + 1):
            if self._write_down(operation, status, record) or attempt == _JOURNAL_ATTEMPTS:
                break
            await asyncio.sleep(_JOURNAL_RETRY_SECONDS * attempt)
        return record

    def _write_down(
        self, operation: Operation, status: OperationStatus, record: ToolCallRecord
    ) -> bool:
        """Record the outcome. ``False``: it could not be; the operation stays
        ``in_progress`` and is in doubt after a restart, never sent again."""
        try:
            self.operations.finish(
                operation, status, record, actor=f"agent:{operation.agent}", note=record.error
            )
        except Exception:
            logger.exception(
                "operation outcome not recorded operation_id=%s tool=%s outcome=%s",
                operation.id,
                operation.tool,
                status,
            )
            return False
        return True

    def _outcome(
        self,
        call: asyncio.Future[Any],
        operation: Operation,
        tool: Tool,
        arguments: dict[str, Any],
        context: ToolContext,
        timeout: float | None,
    ) -> tuple[ToolCallRecord, OperationStatus]:
        """What an attempt says: the record for the agent, and the state."""
        record = ToolCallRecord(
            tool=tool.name,
            arguments=arguments,
            status=ToolCallStatus.FAILED,
            approval_id=operation.approval_id,
            operation_id=operation.id,
            started_at=operation.started_at or _now(),
        )
        effect = Effect.UNKNOWN
        if not call.done() or call.cancelled():
            why = "interrupted" if timeout is None else f"timed out after {timeout:g}s"
            record.error = f"{why}; the action may or may not have happened"
        elif (exc := call.exception()) is None:
            effect = Effect.DONE
            self._take_result(record, call.result(), context)
        elif isinstance(exc, ToolError):
            effect = exc.effect
            record.error = self._screen_error(str(exc), context)
        else:
            logger.error("tool crashed tool=%s run_id=%s", tool.name, context.run_id, exc_info=exc)
            record.error = f"unexpected error: {type(exc).__name__}"
        record.finished_at = _now()
        if operation.access is ToolAccess.READ:
            # Nothing outside changed, whatever happened.
            if effect is not Effect.DONE or record.error is not None:
                effect = effect if effect is Effect.DONE else Effect.NONE
        elif effect is Effect.NONE and operation.attempts > 1:
            # This attempt did nothing; an earlier one may have.
            effect = Effect.UNKNOWN
        if effect is Effect.DONE:
            record.status = ToolCallStatus.EXECUTED
            return record, OperationStatus.COMPLETED
        if effect is Effect.NONE:
            return record, OperationStatus.FAILED_NO_EFFECT
        record.status = ToolCallStatus.UNKNOWN
        if "may or may not have happened" not in (record.error or ""):
            record.error = f"{record.error}; the action may or may not have happened"
        return record, OperationStatus.UNKNOWN

    async def _read(
        self, tool: Tool, arguments: dict[str, Any], context: ToolContext
    ) -> ToolCallRecord:
        """Run a read nobody had to approve: it changes nothing, so it is not
        an operation and may be made again."""
        record = ToolCallRecord(tool=tool.name, arguments=arguments, status=ToolCallStatus.FAILED)
        timeout = self.limits.timeout_seconds
        try:
            result = await asyncio.wait_for(tool.invoke(arguments), timeout=timeout)
        except TimeoutError:
            record.error = f"timed out after {timeout:g}s; the action may or may not have happened"
        except ToolError as exc:
            record.error = self._screen_error(str(exc), context)
        except Exception as exc:
            logger.exception("tool crashed tool=%s run_id=%s", tool.name, context.run_id)
            record.error = f"unexpected error: {type(exc).__name__}"
        else:
            record.status = ToolCallStatus.EXECUTED
            self._take_result(record, result, context)
        record.finished_at = _now()
        return record

    def _take_result(self, record: ToolCallRecord, result: Any, context: ToolContext) -> None:
        """Put ``result`` in ``record`` if the Guardian lets the model see it."""
        text = json.dumps(result, ensure_ascii=False, default=str)
        findings = (
            self.guard.check_tool_data(text, target="tool_result", task_id=context.task_id)
            if self.guard is not None
            else []
        )
        if findings:
            record.result_withheld = True
            record.error = "result withheld by guardian: " + "; ".join(f.detail for f in findings)
            return
        limit = self.limits.max_result_chars
        if len(text) > limit:
            text = text[:limit] + f" ... [truncated: result had {len(text)} characters]"
        record.result = text

    def _in_doubt(self, operation: Operation, context: ToolContext) -> None:
        """A person has to look at this one: say so where they look."""
        logger.warning(
            "operation needs review operation_id=%s tool=%s run_id=%s",
            operation.id,
            operation.tool,
            context.run_id,
        )
        if self.metrics is not None:
            try:
                self.metrics.operation_in_doubt(operation.tool)
            except Exception:
                logger.exception("tool metrics failed")
        if self.audit is not None:
            self.audit.record(
                "operation.needs_review",
                actor=f"agent:{context.agent}",
                tenant_id=operation.tenant_id,
                outcome=AuditOutcome.FAILURE,
                target_type="operation",
                target_id=operation.id,
                details={
                    "tool": operation.tool,
                    "run_id": operation.run_id,
                    "attempts": operation.attempts,
                    "approval_id": operation.approval_id,
                },
            )

    def resolve(
        self, operation_id: str, outcome: Outcome, *, actor: str, note: str | None = None
    ) -> Operation:
        """Record what a person found out about an operation in doubt. Nothing
        is sent; the run that waits for it goes on. Raises what
        :meth:`OperationJournal.resolve` raises."""
        with self.operations.atomic():
            operation = self.operations.resolve(operation_id, outcome, actor=actor, note=note)
            if self.approvals is not None:
                self.approvals.settle(operation)
        if self.audit is not None:
            self.audit.record(
                "operation.resolved",
                actor=actor,
                tenant_id=operation.tenant_id,
                outcome=AuditOutcome.SUCCESS,
                target_type="operation",
                target_id=operation.id,
                details={
                    "tool": operation.tool,
                    "run_id": operation.run_id,
                    "resolution": outcome.value,
                },
            )
        return operation

    def recover(self) -> int:
        """Settle what a stopped server left behind; call once, at startup,
        before anything runs. Returns how many operations a person must check.

        Nothing is sent here: :meth:`ApprovalService.resume` runs what was
        approved and can run.
        """
        count = 0
        for operation in self.operations.recover():
            tool = self.registry.get(operation.tool) if operation.tool in self.registry else None
            if self._may_send_again(operation, tool):
                continue
            self.operations.needs_review(operation.id)
            self._in_doubt(operation, ToolContext(agent=operation.agent, run_id=operation.run_id))
            count += 1
        if self.approvals is not None:
            self.approvals.recover()
        return count

    def _screen_text(self, text: str) -> str:
        """``text`` a person wrote, unless the Guardian keeps it from the model."""
        if self.guard is not None and self.guard.check_tool_data(text, target="tool_result"):
            return "(withheld by guardian)"
        return text

    def _screen_error(self, error: str, context: ToolContext) -> str:
        """Tool errors can quote the external system's response: check them too."""
        if self.guard is None:
            return error
        findings = self.guard.check_tool_data(error, target="tool_result", task_id=context.task_id)
        if findings:
            return "error withheld by guardian: " + "; ".join(f.detail for f in findings)
        return error

    def _log(
        self, record: ToolCallRecord, context: ToolContext, started: float, *, actor: str
    ) -> None:
        elapsed = time.perf_counter() - started
        logger.info(
            "tool call tool=%s agent=%s run_id=%s task=%s status=%s latency_ms=%.0f",
            record.tool,
            context.agent,
            context.run_id,
            context.task_id,
            record.status,
            elapsed * 1000,
        )
        if self.metrics is not None:
            try:
                self.metrics.tool_call(record.tool, record.status.value, elapsed)
            except Exception:
                logger.exception("tool metrics failed")
        if self.audit is not None:
            identity = self.agent_policy.identity(context.agent) if self.agent_policy else None
            policy_details: dict[str, object] = {}
            if identity is not None:
                policy_details["agent_revision"] = identity.revision
            if record.denied_by is not None:
                policy_details["denied_by"] = record.denied_by
            self.audit.record(
                "tool.called",
                actor=actor,
                tenant_id=context.tenant_id,
                outcome=_OUTCOMES[record.status],
                target_type="tool",
                target_id=record.tool,
                details={
                    "status": record.status.value,
                    "agent": context.agent,
                    "run_id": context.run_id,
                    "task_id": context.task_id,
                    "approval_id": record.approval_id,
                    "operation_id": record.operation_id,
                    **policy_details,
                },
            )


def _in_the_way(operation: Operation) -> str:
    if operation.cancelled_because is CancelReason.REJECTED:
        return "not run: a person rejected this same action in this run; do not ask for it again"
    return (
        "not run: this same action was already sent in this run and it is not known whether it "
        "happened; a person must check it first"
    )


def _as_text(arguments: dict[str, Any]) -> str:
    """Arguments as the Guardian reads them."""
    return json.dumps(arguments, ensure_ascii=False)


def _denied(tool: str, error: str, arguments: dict[str, Any] | None = None) -> ToolCallRecord:
    return ToolCallRecord(
        tool=tool,
        arguments=arguments or {},
        status=ToolCallStatus.DENIED,
        error=error,
        finished_at=_now(),
    )


def _denied_by_policy(
    tool: str, decision: PolicyDecision, arguments: dict[str, Any] | None = None
) -> ToolCallRecord:
    record = _denied(tool, f"refused by the agent policy: {decision.reason}", arguments)
    record.denied_by = decision.code
    return record


class AgentToolbox:
    """The tools granted to one agent, as handed to that agent."""

    def __init__(self, executor: ToolExecutor, agent: str, tools: list[Tool]):
        self.executor = executor
        self.agent = agent
        self.tools = tools

    @property
    def max_calls(self) -> int:
        return self.executor.limits.max_calls_per_task

    def tools_for(self, tenant_id: str | None) -> list[Tool]:
        """The agent's tools that runs of ``tenant_id`` may use, now."""
        return [
            tool
            for tool in self.tools
            if self.executor.serves(tool, tenant_id)
            and self.executor.agent_decision(self.agent, tool, tenant_id).allowed
        ]

    def _held(self, tool: Tool, tenant_id: str | None) -> bool:
        """Whether calls of ``tool`` wait for a human, as far as can be said
        before seeing their arguments."""
        return self.executor.requires_approval(
            tool,
            current_image_provenance(),
            self.executor.agent_decision(self.agent, tool, tenant_id),
        )

    def definitions(self, tenant_id: str | None = None) -> list[ToolDefinition]:
        """Tool definitions for the model, with whether a call needs approval.

        Only the tools runs of ``tenant_id`` may use (see :meth:`tools_for`).
        """
        definitions = []
        for tool in self.tools_for(tenant_id):
            description = tool.description.strip()
            if self._held(tool, tenant_id):
                description += " (Needs human approval: the call is held, not run.)"
            definitions.append(
                ToolDefinition(
                    name=model_name(tool.name),
                    description=description,
                    parameters=tool.input_schema,
                )
            )
        return definitions

    def summary(self, tools: list[Tool] | None = None, tenant_id: str | None = None) -> str:
        """One line for the planner: which tools this agent can use.

        ``tools`` narrows the list (e.g. to :meth:`tools_for` ``tenant_id``).
        """
        tools = self.tools if tools is None else tools
        if not tools:
            return "No tools."
        parts = []
        for tool in tools:
            description = " ".join(tool.description.split())
            if len(description) > _DESCRIPTION_FOR_PLANNER:
                description = description[: _DESCRIPTION_FOR_PLANNER - 3] + "..."
            note = ", needs approval" if self._held(tool, tenant_id) else ""
            parts.append(f"{tool.name} ({tool.access.value}{note}: {description})")
        return "Tools: " + "; ".join(parts) + "."

    def resolve_name(self, name: str) -> str:
        """The tool name for a name the model used (``crm__find`` -> ``crm.find``)."""
        tool = self.executor.registry.by_model_name(name)
        return tool.name if tool is not None else name

    def storable(self, message: Message) -> Message:
        """``message``, in which the model asked for tool calls, without what
        the Guardian blocks. A call that loses its arguments this way is still
        refused when it is made from the stored message."""
        guard = self.executor.guard
        if guard is None:
            return message

        def blocked(text: str) -> bool:
            return bool(guard.check_tool_data(text, target="tool_arguments"))

        calls = [
            call.model_copy(update={"arguments": {}, "invalid_arguments": ARGUMENTS_WITHHELD})
            if blocked(call.invalid_arguments or _as_text(call.arguments))
            else call
            for call in message.tool_calls
        ]
        content = _TEXT_WITHHELD if blocked(message.content) else message.content
        return message.model_copy(update={"content": content, "tool_calls": calls})

    async def call(self, call: ToolCall, context: ToolContext) -> ToolCallRecord:
        return await self.executor.call(call, context.model_copy(update={"agent": self.agent}))

    def recorded(self, context: ToolContext) -> ToolCallRecord | None:
        """See :meth:`ToolExecutor.recorded`."""
        return self.executor.recorded(context.model_copy(update={"agent": self.agent}))
