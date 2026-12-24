"""Orchestration engine (Phase 2 — Agent Runtime).

Task planning (:class:`Planner`, :class:`Plan`), dispatch to agents with
dependencies and bounded concurrency, execution state (:class:`Run`,
:class:`TaskState`), result aggregation and verification by the Reviewer.
Runs can belong to a tenant and a conversation and carry document citations
(Phase 3), and be given images (Phase 7.2b, :mod:`.images`).
See :mod:`app.orchestration.engine` for the lifecycle of a run.
"""

from .config import OrchestrationSettings
from .engine import ConversationMemory, Orchestrator, aggregate, build_orchestrator
from .housekeeping import Housekeeping
from .images import (
    AttachmentUnavailableError,
    ImageHistoryError,
    ImageInputError,
    ImageLoader,
    ImageScreeningError,
    RunAttachment,
)
from .plan import Plan, PlannedTask, PlanValidationError
from .planner import Planner, PlanningError
from .state import (
    InMemoryRunStore,
    InvalidTransitionError,
    Run,
    RunStatus,
    RunStore,
    TaskState,
    TaskStatus,
    Wait,
)

__all__ = [
    "AttachmentUnavailableError",
    "ConversationMemory",
    "Housekeeping",
    "ImageHistoryError",
    "ImageScreeningError",
    "ImageInputError",
    "ImageLoader",
    "InMemoryRunStore",
    "InvalidTransitionError",
    "OrchestrationSettings",
    "Orchestrator",
    "Plan",
    "PlanValidationError",
    "PlannedTask",
    "Planner",
    "PlanningError",
    "Run",
    "RunAttachment",
    "RunStatus",
    "RunStore",
    "TaskState",
    "TaskStatus",
    "Wait",
    "aggregate",
    "build_orchestrator",
]
