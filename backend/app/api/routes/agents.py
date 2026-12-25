"""The agents of the request's tenant: who they are, what they may do, and
stopping them (see :mod:`app.governance`).

Mounted with the runs API.

- ``GET /api/v1/agents`` and ``GET /api/v1/agents/{name}`` (``agents:read``):
  each agent with its registration (version, revision, owner, purpose,
  environments, expiry, data scope), its status and the tools it may call for
  this tenant. Without an agent registry (``AGENT_REGISTRY_PATH``) the
  registration is empty and only suspensions change the status. An agent the
  tenant permissions keep from the tenant is not listed and answers ``404``.
- ``POST /api/v1/agents/{name}/suspend`` (``agents:manage``): stops the agent
  for this tenant at once, with a reason. Suspending it again changes nothing.
- ``POST /api/v1/agents/{name}/reinstate`` (``agents:manage``): lifts that
  suspension. ``409`` when there is none: a suspension by the platform's
  operator, for every tenant, is only lifted on the command line.

What one tenant must not learn from here is left out: the values an argument
is limited to (only the argument's name is given), the tools of other tenants
and why the operator suspended an agent for everyone.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import (
    CurrentPrincipal,
    OptionalTenantId,
    TenantId,
    authenticate,
    get_governance,
    get_orchestrator,
    get_tooling,
    require,
)
from app.governance import (
    ALL_TENANTS,
    AgentGovernance,
    AlreadySuspendedError,
    DataScope,
    NotSuspendedError,
)
from app.orchestration import Orchestrator
from app.security import Permission
from app.security.tenants import allowed_agents
from app.tools import TEXT_ONLY, Tool, ToolAccess, ToolExecutor, Tooling, ToolRisk

router = APIRouter(prefix="/api/v1/agents", tags=["agents"], dependencies=[Depends(authenticate)])


class AgentTool(BaseModel):
    name: str
    access: ToolAccess
    risk: ToolRisk
    requires_approval: bool = Field(
        description="Whether a human must approve this agent's calls. In runs that involve "
        "images, every tool but a low_risk_read needs it as well."
    )
    limited_arguments: list[str] = Field(
        description="Arguments that may only have the values the agent's registration lists."
    )
    expires_at: datetime | None = Field(description="When the agent's grant of the tool ends.")


class AgentSuspension(BaseModel):
    by_operator: bool = Field(
        description="Suspended for every tenant by the platform's operator, who alone can lift it."
    )
    reason: str | None = Field(description="Null when the operator suspended it.")
    suspended_by: str | None
    suspended_at: datetime


class AgentInfo(BaseModel):
    name: str
    description: str
    status: str = Field(
        description="active, or why the agent does not work now: agent_suspended, agent_expired, "
        "agent_not_registered, agent_environment or policy_unavailable."
    )
    registered: bool = Field(description="Whether the agent registry defines the agent.")
    version: str | None = None
    revision: str | None = Field(
        default=None, description="Fingerprint of the definition; recorded with each task."
    )
    owner: str | None = None
    organization: str | None = None
    purpose: str | None = None
    environments: list[str] | None = None
    expires_at: datetime | None = None
    data_scope: list[DataScope] | None = Field(
        default=None, description="Null: not limited, because there is no agent registry."
    )
    max_risk: ToolRisk | None = None
    tools: list[AgentTool]
    suspensions: list[AgentSuspension]


class SuspendRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500, pattern=r"\S")


def _governance(governance: AgentGovernance | None = Depends(get_governance)) -> AgentGovernance:  # noqa: B008
    if governance is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "agent governance is not enabled")
    return governance


class _View:
    """The agents as one tenant (or, without one, the shared key) sees them."""

    def __init__(
        self,
        tenant_id: OptionalTenantId,
        governance: AgentGovernance = Depends(_governance),  # noqa: B008
        orchestrator: Orchestrator = Depends(get_orchestrator),  # noqa: B008
        tooling: Tooling | None = Depends(get_tooling),  # noqa: B008
    ):
        self.tenant_id = tenant_id
        self.governance = governance
        self.orchestrator = orchestrator
        self.tooling = tooling

    def names(self) -> list[str]:
        names = self.orchestrator.agents.names()
        if self.tenant_id is None:  # the shared key without X-Tenant-ID: all of them
            return names
        return allowed_agents(self.orchestrator.tenant_permissions, self.tenant_id, names)

    def info(self, name: str) -> AgentInfo:
        if name not in self.names():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "agent not found")
        decision = self.governance.check_agent(name, self.tenant_id)
        info = AgentInfo(
            name=name,
            description=self.orchestrator.agents.get(name).role,
            status=decision.code or "active",
            registered=False,
            tools=self._tools(name),
            suspensions=[
                AgentSuspension(
                    by_operator=s.scope == ALL_TENANTS,
                    reason=None if s.scope == ALL_TENANTS else s.reason,
                    suspended_by=None if s.scope == ALL_TENANTS else s.suspended_by,
                    suspended_at=s.suspended_at,
                )
                for s in self.governance.suspensions(name, self.tenant_id)
            ],
        )
        definition = self.governance.definition(name)
        if definition is None:
            info.data_scope = [] if self.governance.enforced else None
            return info
        info.registered = True
        info.version = definition.version
        info.revision = definition.revision()
        info.owner = definition.owner
        info.organization = definition.organization
        info.purpose = definition.purpose
        info.environments = list(definition.environments)
        info.expires_at = definition.expires_at
        info.data_scope = list(definition.data_scope)
        info.max_risk = definition.max_risk
        return info

    def _tools(self, agent: str) -> list[AgentTool]:
        """The tools the agent may call for the tenant when it is active."""
        if self.tooling is None:
            return []
        executor = self.tooling.executor
        return [
            self._tool(agent, tool, executor)
            for tool in executor.permissions.tools_for(agent, executor.registry)
            if (self.tenant_id is None or executor.serves(tool, self.tenant_id))
            and self.governance.check_grants(agent, tool).allowed
        ]

    def _tool(self, agent: str, tool: Tool, executor: ToolExecutor) -> AgentTool:
        grants = self.governance.grants_for(agent, tool)
        limited = {name for grant in grants for name in grant.arguments}
        ends = [grant.expires_at for grant in grants if grant.expires_at is not None]
        return AgentTool(
            name=tool.name,
            access=tool.access,
            risk=tool.risk,
            requires_approval=executor.requires_approval(
                tool, TEXT_ONLY, self.governance.check_grants(agent, tool)
            ),
            limited_arguments=sorted(limited) if all(g.arguments for g in grants) else [],
            # Usable until the last grant ends; never, if one of them has no end.
            expires_at=max(ends) if ends and len(ends) == len(grants) else None,
        )


@router.get(
    "", response_model=list[AgentInfo], dependencies=[Depends(require(Permission.AGENTS_READ))]
)
async def list_agents(view: _View = Depends(_View)) -> list[AgentInfo]:  # noqa: B008
    return [view.info(name) for name in view.names()]


@router.get(
    "/{name}", response_model=AgentInfo, dependencies=[Depends(require(Permission.AGENTS_READ))]
)
async def get_agent(name: str, view: _View = Depends(_View)) -> AgentInfo:  # noqa: B008
    return view.info(name)


@router.post(
    "/{name}/suspend",
    response_model=AgentInfo,
    dependencies=[Depends(require(Permission.AGENTS_MANAGE))],
)
async def suspend_agent(
    name: str,
    body: SuspendRequest,
    principal: CurrentPrincipal,
    tenant_id: TenantId,
    view: _View = Depends(_View),  # noqa: B008
) -> AgentInfo:
    view.info(name)  # 404 for an agent the tenant does not have
    try:
        view.governance.suspend(name, scope=tenant_id, reason=body.reason, actor=principal.id)
    except AlreadySuspendedError:
        pass
    return view.info(name)


@router.post(
    "/{name}/reinstate",
    response_model=AgentInfo,
    dependencies=[Depends(require(Permission.AGENTS_MANAGE))],
)
async def reinstate_agent(
    name: str,
    principal: CurrentPrincipal,
    tenant_id: TenantId,
    view: _View = Depends(_View),  # noqa: B008
) -> AgentInfo:
    info = view.info(name)
    try:
        view.governance.reinstate(name, scope=tenant_id, actor=principal.id)
    except NotSuspendedError:
        detail = (
            "the agent was suspended by the platform's operator: only they can reinstate it"
            if any(s.by_operator for s in info.suspensions)
            else "the agent is not suspended"
        )
        raise HTTPException(status.HTTP_409_CONFLICT, detail) from None
    return view.info(name)
