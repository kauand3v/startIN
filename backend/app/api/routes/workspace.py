"""What the caller can see and do here, for clients such as the Control Center.

Mounted with the runs API. ``GET /api/v1/workspace`` answers, for the
request's tenant and key:

- ``principal``: who the key is, its role and the permissions the role has.
  A client uses it to leave out what would be refused; every route still
  checks the permission itself.
- ``features``: what the operator turned on. A feature that is off has no
  routes (``404``).
- ``limits``: the execution limits a run is held to.
- ``agents``: the agents the tenant's runs may use, and the Planner, Reviewer
  and Guardian (``system``), each with its model chain. One that may not work
  now, such as a suspended one, is listed too (``available``).
- ``providers``: every provider startIN has an adapter for, whether it is
  configured, and the models in use with the outcome of their last call.

It is read-only, calls no model and holds no secret: no credential, no
address of a provider, a database or a connector, and nothing of another
tenant. ``last_call`` is about the models, which every tenant shares.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.api.deps import (
    CurrentPrincipal,
    OptionalTenantId,
    authenticate,
    get_orchestrator,
    require,
)
from app.core.config import Settings, get_settings
from app.core.llm import CircuitState, ModelRef, ModelRouter
from app.orchestration import Orchestrator
from app.security import AuthMode, Permission, Role
from app.security.rbac import ROLE_PERMISSIONS
from app.security.tenants import allowed_agents

router = APIRouter(
    prefix="/api/v1/workspace", tags=["workspace"], dependencies=[Depends(authenticate)]
)

#: The providers startIN has an adapter for (see ``app.core.llm.providers``).
PROVIDERS = ("anthropic", "google", "ollama", "openai")
#: Route name of the embeddings of documents and searches, in ``used_by``.
EMBEDDINGS = "embeddings"

_PLANNER = "Breaks an objective into tasks and assigns each one to an agent."
_REVIEWER = "Checks the result against the objective, and the cited passages against its claims."
_GUARDIAN = (
    "Checks objectives, outputs and tool calls against fixed rules, without a model: "
    "credentials, blocked patterns and length."
)


class PrincipalInfo(BaseModel):
    id: str = Field(description="As recorded in runs, approvals and audit events.")
    name: str
    role: Role
    tenant_id: str | None
    auth_mode: AuthMode
    permissions: list[Permission]


class Features(BaseModel):
    memory: bool
    knowledge: bool
    tools: bool
    attachments: bool
    image_input: bool
    voice: bool
    slack: bool
    review: bool = Field(description="Whether results are reviewed (REVIEW_RESULTS).")


class Limits(BaseModel):
    max_active_runs: int
    max_active_runs_per_tenant: int | None
    max_plan_tasks: int
    max_parallel_agents: int
    task_timeout_seconds: float
    run_timeout_seconds: float
    run_max_tokens: int | None
    task_retries: int
    objective_max_chars: int | None
    document_max_bytes: int | None = Field(description="Null: documents are off.")
    images_per_run: int | None = Field(description="Null: runs cannot be given images.")


class WorkspaceAgent(BaseModel):
    name: str
    description: str
    system: bool = Field(
        description="Planner, Reviewer or Guardian: part of every run, never given a task."
    )
    models: list[str] = Field(
        description="Its model chain, first choice first. Empty: it calls no model."
    )
    sees_images: bool
    available: bool = Field(
        default=True,
        description="Whether it may be given work now. When not, such as while it is suspended, "
        "GET /api/v1/agents says why.",
    )


class ModelInfo(BaseModel):
    ref: str = Field(description="<provider>/<model>")
    used_by: list[str] = Field(description="default, agents, planner, reviewer or embeddings.")
    circuit: CircuitState | None = Field(
        description="open: skipped after repeated failures. Null: not tracked."
    )
    last_call: Literal["ok", "failed"] | None = Field(
        description="Outcome of its last finished call. Null: none since the server started, or "
        "not tracked."
    )


class ProviderInfo(BaseModel):
    name: str
    configured: bool = Field(
        description="Whether the server can call it. Ollama needs no key, so it always is."
    )
    models: list[ModelInfo]


class Workspace(BaseModel):
    version: str
    environment: str
    principal: PrincipalInfo
    features: Features
    limits: Limits
    default_models: list[str] = Field(description="DEFAULT_MODEL, then FALLBACK_MODEL.")
    agents: list[WorkspaceAgent]
    providers: list[ProviderInfo]


def get_models(request: Request) -> ModelRouter | None:
    return getattr(request.app.state, "models", None)


@router.get("", response_model=Workspace, dependencies=[Depends(require(Permission.RUNS_READ))])
async def get_workspace(
    request: Request,
    principal: CurrentPrincipal,
    tenant_id: OptionalTenantId,
    orchestrator: Orchestrator = Depends(get_orchestrator),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
    models: ModelRouter | None = Depends(get_models),  # noqa: B008
) -> Workspace:
    state = request.app.state
    knowledge = getattr(state, "knowledge", None)
    agents = _agents(orchestrator, models, tenant_id)
    return Workspace(
        version=settings.app_version,
        environment=settings.environment,
        principal=PrincipalInfo(
            id=principal.id,
            name=principal.name,
            role=principal.role,
            tenant_id=principal.tenant_id,
            auth_mode=principal.method,
            permissions=sorted(ROLE_PERMISSIONS[principal.role]),
        ),
        features=Features(
            memory=settings.memory_enabled,
            knowledge=settings.knowledge_enabled,
            tools=settings.tools_enabled,
            attachments=settings.attachments_enabled,
            image_input=settings.image_input_enabled,
            voice=settings.voice_enabled,
            slack=getattr(state, "slack", None) is not None,
            review=orchestrator.reviewer is not None,
        ),
        limits=_limits(settings, orchestrator, knowledge, getattr(state, "multimodal", None)),
        default_models=([str(ref) for ref in models.chain()] if models is not None else []),
        agents=agents,
        providers=_providers(
            models,
            [agent.name for agent in agents if agent.models],
            knowledge.settings.embedding_model if knowledge is not None else None,
        ),
    )


def _limits(settings: Settings, orchestrator: Orchestrator, knowledge, multimodal) -> Limits:  # noqa: ANN001
    run = orchestrator.settings
    guardian = orchestrator.guardian
    return Limits(
        max_active_runs=settings.runs_api_max_active,
        max_active_runs_per_tenant=settings.runs_max_active_per_tenant,
        max_plan_tasks=run.max_plan_tasks,
        max_parallel_agents=run.max_parallel_agents,
        task_timeout_seconds=run.task_timeout_seconds,
        run_timeout_seconds=run.run_timeout_seconds,
        run_max_tokens=run.run_max_tokens,
        task_retries=run.task_retries,
        objective_max_chars=guardian.policy.max_objective_chars if guardian else None,
        document_max_bytes=knowledge.settings.max_upload_bytes if knowledge is not None else None,
        images_per_run=multimodal.settings.image_input_max_per_run
        if settings.image_input_enabled and multimodal is not None
        else None,
    )


def _agents(
    orchestrator: Orchestrator, models: ModelRouter | None, tenant_id: str | None
) -> list[WorkspaceAgent]:
    def chain(route: str) -> list[str]:
        return [str(ref) for ref in models.chain(route=route)] if models is not None else []

    names = allowed_agents(orchestrator.tenant_permissions, tenant_id, orchestrator.agents.names())
    specialists = [orchestrator.agents.get(name) for name in names]
    working = orchestrator.agents_for(tenant_id)
    agents = [
        WorkspaceAgent(
            name="planner",
            description=_PLANNER,
            system=True,
            models=chain("planner"),
            sees_images=False,
        ),
        *(
            WorkspaceAgent(
                name=agent.name,
                description=agent.role,
                system=False,
                models=chain(agent.name),
                sees_images=agent.sees_images(),
                available=agent.name in working,
            )
            for agent in specialists
        ),
    ]
    if orchestrator.reviewer is not None:
        agents.append(
            WorkspaceAgent(
                name="reviewer",
                description=_REVIEWER,
                system=True,
                models=chain("reviewer"),
                sees_images=False,
            )
        )
    if orchestrator.guardian is not None:
        agents.append(
            WorkspaceAgent(
                name="guardian",
                description=_GUARDIAN,
                system=True,
                models=[],
                sees_images=False,
            )
        )
    return agents


def _providers(
    models: ModelRouter | None, routes: list[str], embedding: ModelRef | None
) -> list[ProviderInfo]:
    if models is None:
        return [ProviderInfo(name=name, configured=False, models=[]) for name in PROVIDERS]
    used: dict[str, list[str]] = {str(ref): ["default"] for ref in models.chain()}
    for route in routes:
        for ref in models.chain(route=route):
            used.setdefault(str(ref), []).append(route)
    if embedding is not None:
        used.setdefault(str(embedding), []).append(EMBEDDINGS)
    refs = [(ModelRef.parse(ref), used_by) for ref, used_by in used.items()]
    configured = set(models.registry.names())
    return [
        ProviderInfo(
            name=name,
            configured=name in configured,
            models=[_model(models, ref, used_by) for ref, used_by in refs if ref.provider == name],
        )
        for name in sorted({*PROVIDERS, *configured})
    ]


def _model(models: ModelRouter, ref: ModelRef, used_by: list[str]) -> ModelInfo:
    # Embedding calls do not go through the breakers: nothing is known of them.
    breakers = models.breakers if used_by != [EMBEDDINGS] else None
    answered = breakers.last_call_ok(ref) if breakers is not None else None
    return ModelInfo(
        ref=str(ref),
        used_by=used_by,
        circuit=breakers.state(ref) if breakers is not None else None,
        last_call=None if answered is None else "ok" if answered else "failed",
    )
