"""Tools and approval requests over HTTP.

Mounted when ``TOOLS_ENABLED=true`` (which needs the runs API and uses its
authentication).

- ``GET /api/v1/tools``: the configured tools, their schemas, whether calls
  need approval, their risk (in runs that involve images, every tool but a
  ``low_risk_read`` needs approval) and which agents may call them. A tenant sees only the tools
  and agents its runs may use (owned tools, tenant permissions); the shared
  key without ``X-Tenant-ID`` sees the whole configuration. What the agent
  registry adds for one agent (approvals, limits on arguments) is in
  ``GET /api/v1/agents``.
- ``/api/v1/approvals``: approval requests made by agents' tool calls. List
  and read them, then approve (the tool runs with the stored arguments and
  the answer carries the outcome) or reject. Each says whether images are
  involved (``run_has_images``, ``conversation_has_image_history``,
  ``image_labels``). Like runs, approvals belong to
  the tenant of the run that asked (``X-Tenant-ID``); other tenants' answer
  ``404``. A request that is no longer pending answers ``409``. ``revoke``
  withdraws a request without deciding it. After any of them, the run that
  asked goes on by itself. With ``TOOL_APPROVAL_SECOND_PERSON``, approving
  what one's own run asks for answers ``403``.
- ``/api/v1/operations``: the journal of actions (:mod:`app.tools.operations`):
  what was sent, how it ended, every change of state (``events``), and
  ``resolve``, with which a person says what became of an action whose outcome
  is unknown (``done`` or ``not_done``). Resolving sends nothing.

Decisions record who made them in ``decided_by``: the API key that decided
(``key:<id>``, with ``AUTH_MODE=api_keys``) or ``shared-key`` (the shared
key does not identify a person). Slack approvals record the Slack user.
Every decision is also an audit event.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import (
    CurrentPrincipal,
    OptionalTenantId,
    authenticate,
    get_orchestrator,
    get_tooling,
    require,
)
from app.orchestration import Orchestrator
from app.security import Permission
from app.tools import (
    Approval,
    ApprovalConflictError,
    ApprovalForbiddenError,
    ApprovalNotFoundError,
    ApprovalStatus,
    Operation,
    OperationConflictError,
    OperationEvent,
    OperationStatus,
    Outcome,
    Tool,
    ToolAccess,
    ToolExecutor,
    Tooling,
    ToolRisk,
)

router = APIRouter(prefix="/api/v1", tags=["tools"], dependencies=[Depends(authenticate)])


class ToolInfo(BaseModel):
    name: str
    connector: str
    description: str
    access: ToolAccess
    requires_approval: bool
    risk: ToolRisk = Field(
        description="What the server says the tool can do. In a run with images, and in the "
        "later runs of its conversation, calls of every tool but a low_risk_read need "
        "approval, whatever requires_approval says.",
    )
    agents: list[str]
    input_schema: dict[str, Any]


class RejectRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class RevokeRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class ResolveRequest(BaseModel):
    outcome: Outcome = Field(
        description="What you found out: ``done``, the action happened; ``not_done``, it did not."
    )
    note: str | None = Field(default=None, max_length=1000, description="How you know.")


class OperationDetail(Operation):
    events: list[OperationEvent]


@router.get(
    "/tools", response_model=list[ToolInfo], dependencies=[Depends(require(Permission.TOOLS_READ))]
)
async def list_tools(
    tenant_id: OptionalTenantId,
    tooling: Tooling = Depends(get_tooling),  # noqa: B008
    orchestrator: Orchestrator = Depends(get_orchestrator),  # noqa: B008
) -> list[ToolInfo]:
    executor = tooling.executor
    if tenant_id is None:
        # The shared key without X-Tenant-ID: the whole configuration.
        return [
            _info(executor, tool, executor.permissions.agents_for(tool.name))
            for tool in executor.registry
        ]
    # A tenant sees the tools its runs may use, and which of its agents may call them.
    agents = set(orchestrator.agents_for(tenant_id))
    return [
        _info(
            executor,
            tool,
            [
                a
                for a in executor.permissions.agents_for(tool.name)
                if a in agents and executor.agent_decision(a, tool, tenant_id).allowed
            ],
        )
        for tool in executor.registry
        if executor.serves(tool, tenant_id)
    ]


def _info(executor: ToolExecutor, tool: Tool, agents: list[str]) -> ToolInfo:
    return ToolInfo(
        name=tool.name,
        connector=tool.connector,
        description=tool.description,
        access=tool.access,
        requires_approval=executor.policy.requires_approval(tool),
        risk=tool.risk,
        agents=agents,
        input_schema=tool.input_schema,
    )


@router.get(
    "/approvals",
    response_model=list[Approval],
    dependencies=[Depends(require(Permission.TOOLS_READ))],
)
async def list_approvals(
    tenant_id: OptionalTenantId,
    status_: ApprovalStatus | None = Query(default=None, alias="status"),  # noqa: B008
    run_id: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    tooling: Tooling = Depends(get_tooling),  # noqa: B008
) -> list[Approval]:
    return tooling.approvals.list(tenant_id=tenant_id, status=status_, run_id=run_id, limit=limit)


@router.get(
    "/approvals/{approval_id}",
    response_model=Approval,
    dependencies=[Depends(require(Permission.TOOLS_READ))],
)
async def get_approval(
    approval_id: str,
    tenant_id: OptionalTenantId,
    tooling: Tooling = Depends(get_tooling),  # noqa: B008
) -> Approval:
    try:
        return tooling.approvals.get(approval_id, tenant_id=tenant_id)
    except ApprovalNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.post(
    "/approvals/{approval_id}/approve",
    response_model=Approval,
    dependencies=[Depends(require(Permission.APPROVALS_DECIDE))],
)
async def approve(
    approval_id: str,
    principal: CurrentPrincipal,
    tenant_id: OptionalTenantId,
    tooling: Tooling = Depends(get_tooling),  # noqa: B008
) -> Approval:
    try:
        return await tooling.approvals.approve(
            approval_id, decided_by=principal.id, tenant_id=tenant_id
        )
    except ApprovalForbiddenError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except ApprovalNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ApprovalConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post(
    "/approvals/{approval_id}/reject",
    response_model=Approval,
    dependencies=[Depends(require(Permission.APPROVALS_DECIDE))],
)
async def reject(
    approval_id: str,
    principal: CurrentPrincipal,
    tenant_id: OptionalTenantId,
    body: RejectRequest | None = None,
    tooling: Tooling = Depends(get_tooling),  # noqa: B008
) -> Approval:
    try:
        return await tooling.approvals.reject(
            approval_id,
            decided_by=principal.id,
            reason=body.reason if body else None,
            tenant_id=tenant_id,
        )
    except ApprovalNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ApprovalConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post(
    "/approvals/{approval_id}/revoke",
    response_model=Approval,
    dependencies=[Depends(require(Permission.APPROVALS_DECIDE))],
)
async def revoke(
    approval_id: str,
    principal: CurrentPrincipal,
    tenant_id: OptionalTenantId,
    body: RevokeRequest | None = None,
    tooling: Tooling = Depends(get_tooling),  # noqa: B008
) -> Approval:
    try:
        return await tooling.approvals.revoke(
            approval_id,
            revoked_by=principal.id,
            reason=body.reason if body else None,
            tenant_id=tenant_id,
        )
    except ApprovalNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ApprovalConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.get(
    "/operations",
    response_model=list[Operation],
    dependencies=[Depends(require(Permission.TOOLS_READ))],
)
async def list_operations(
    tenant_id: OptionalTenantId,
    status_: OperationStatus | None = Query(default=None, alias="status"),  # noqa: B008
    run_id: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    tooling: Tooling = Depends(get_tooling),  # noqa: B008
) -> list[Operation]:
    return tooling.executor.operations.list(
        tenant_id=tenant_id, status=status_, run_id=run_id, limit=limit
    )


def _tenant_operation(tooling: Tooling, operation_id: str, tenant_id: str | None) -> Operation:
    operation = tooling.executor.operations.get(operation_id)
    if operation is None or operation.tenant_id != tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "operation not found")
    return operation


@router.get(
    "/operations/{operation_id}",
    response_model=OperationDetail,
    dependencies=[Depends(require(Permission.TOOLS_READ))],
)
async def get_operation(
    operation_id: str,
    tenant_id: OptionalTenantId,
    tooling: Tooling = Depends(get_tooling),  # noqa: B008
) -> OperationDetail:
    operation = _tenant_operation(tooling, operation_id, tenant_id)
    events = tooling.executor.operations.events(operation.id)
    return OperationDetail(**operation.model_dump(), events=list(events))


@router.post(
    "/operations/{operation_id}/resolve",
    response_model=Operation,
    dependencies=[Depends(require(Permission.APPROVALS_DECIDE))],
)
async def resolve_operation(
    operation_id: str,
    body: ResolveRequest,
    principal: CurrentPrincipal,
    tenant_id: OptionalTenantId,
    tooling: Tooling = Depends(get_tooling),  # noqa: B008
) -> Operation:
    operation = _tenant_operation(tooling, operation_id, tenant_id)
    try:
        return tooling.executor.resolve(
            operation.id, body.outcome, actor=principal.id, note=body.note
        )
    except OperationConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
