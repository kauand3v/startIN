"""Orchestration engine: plan, dispatch, track state, aggregate, verify.

Lifecycle of one :meth:`Orchestrator.run` call:

1. **Plan.** With ``agent=`` the objective goes straight to that agent as a
   one-task plan (single-agent execution). Otherwise the :class:`Planner`
   produces a validated multi-task plan.
2. **Dispatch.** Each task starts once every task it depends on has
   succeeded, and receives their outputs as inputs. Independent tasks run
   concurrently, at most ``max_parallel_agents`` at a time, each within
   ``task_timeout_seconds``. If a task fails, the tasks that depend on it are
   skipped and the run fails.
3. **Aggregate.** The outputs of the final tasks (those nothing depends on)
   form the result.
4. **Verify.** The :class:`ReviewerAgent` checks the result against the
   objective. A rejected result still completes, with the verdict attached;
   if the review itself cannot be done the run fails and keeps the output.

The :class:`GuardianAgent`, when configured, checks the objective before
step 1 (a blocked objective fails the run before any model is called) and
each task output in step 2, with the document passages it cites (a blocked
output fails its task and is not stored, passed on or returned).

Knowledge and memory (Phase 3):

- A run may belong to a **tenant**. Agents that search documents (the
  Researcher with a retriever) search only that tenant's documents, and the
  tenant comes from the run, never from a plan or an instruction.
- **Citations.** Agents cite document passages with labels like ``[S1]``.
  When a task finishes, its labels are moved to run-wide numbering (one label
  per passage across the run), so results combined by later tasks stay
  consistent. Task inputs carry the citations of the results they quote, the
  run's result lists the passages it cites (``run.citations``), and the
  Reviewer receives them to check the cited claims.
- **Conversation memory.** A run in a conversation gives the planner and
  every agent the conversation's earlier messages, and a completed run adds
  its objective and result to the conversation.
- **Task memory.** The run store records every run with its tasks, outputs
  and citations; with the SQLite store they outlive the process.

Tools (Phase 4): agents granted tools call them through the tool executor
during their task. Each task records its tool calls (``TaskState.tool_calls``)
as they happen, also when the task fails or times out. Calls that need
human approval are not run: they are recorded as ``pending_approval`` and
``run.approval_requests`` lists their approvals.

Waiting for a person. A task whose call needs an approval, or whose outcome
nobody can tell, saves its progress (:class:`~app.agents.TaskCheckpoint`) and
stops there. The other tasks go on; when none can, the run is ``waiting``. It
holds no agent slot, its time does not count, and with the SQLite store it
outlives the process. Once the calls a task waits for are settled (approved
and run, rejected, expired, revoked, or resolved by a person), the same run
goes on from that point: the agent gets the outcome of the call and the model
is asked what comes next. Before anything runs, what may have changed
meanwhile is checked again: the agent (suspended, expired), its tenant's
permissions, the data it was given, who asked for the work, and at each tool
call everything the executor checks. A run that ends otherwise (failed,
cancelled) withdraws what it was waiting for.

Security and observability (Phase 5):

- **Execution boundaries.** Each run has a time limit
  (``RUN_TIMEOUT_SECONDS``) and an optional token budget
  (``RUN_MAX_TOKENS``), and :meth:`Orchestrator.active_runs_for` lets callers
  cap the runs in flight per tenant. A run stopped by a limit fails with the
  limit in its error, and the stop is audited and counted.
- **Traces.** Every run records a trace (``run.trace``): spans for the run,
  planning, each task, each LLM call, each tool call, document searches and
  the review (see :mod:`app.observability.tracing`).
- **Audit and metrics.** With an audit log, starting a run is audited with
  who started it (``run.created_by``); with metrics, runs, tasks, Guardian
  blocks and limits are counted.
- **Token consumption and cost.** With a ``usage_meter``, every model call
  of a run (planning, tasks, review, document searches) is recorded with the
  run, its task and its tenant, and ``run.cost`` adds up its cost (see
  :mod:`app.observability.usage`).
- **Tenant permissions.** With ``tenant_permissions``
  (:mod:`app.security.tenants`), a run only uses the agents its tenant may
  use: the planner sees only those (with only the tools the tenant may use),
  and a run that names another agent fails at planning.

Agent governance (:mod:`app.governance`), with ``governance``: an agent that
is suspended, or that the agent registry does not allow to run, is not
offered to the planner and is refused when a run names it. It is checked
again before each task and retry, and when the agent is done: a suspension
stops the work of runs in progress, and what the agent returned after it is
not used. A model or tool call already sent is not interrupted. Each task
records which definition of its agent did it (``agent_version``,
``agent_revision``), and an agent is only given the documents, conversation
messages and images its registration includes.

Failure recovery and execution controls (Phase 5):

- **Task retries.** A task that failed because the model providers were
  unavailable or rate limited is run again, up to ``AGENT_TASK_RETRIES``
  times with a growing wait (see :mod:`.config`). A task that already called
  tools goes on from its last saved progress, so no action is done twice; one
  that saved none is not run again. The tokens of failed attempts count in the
  task's usage.
- **Cancel.** :meth:`Orchestrator.cancel` stops a background run: its tasks
  are stopped, the run ends ``cancelled`` with who cancelled it, and the
  cancellation is audited.
- **Resume.** :meth:`Orchestrator.resume` starts a new run from a failed or
  cancelled one: same objective, tenant, conversation and plan, the tasks
  that succeeded are reused as they are, those that saved their progress go on
  from there and the others run again (the Guardian checks the objective again
  and the plan's agents are checked against the tenant's permissions again).
  The new run records the one it resumes (``run.resumed_from``) and is
  audited. Actions keep the name they had in the first run of the chain
  (:mod:`app.tools.operations`), so what was done is not done again and what is
  in doubt waits for a person. A run is resumed once, and not at all when a
  task called a tool that may have changed something and left no progress to go
  on from (runs from before progress was saved).
- **Restarts.** The plan and every change of a task are stored as they happen.
  A run that was working when the server stopped is failed on the next start
  and can be resumed; one that was waiting still waits (:meth:`recover`).

Images (Phase 7.2b): a run may be given images, as references to its
tenant's attachments (``run.attachments``, see :mod:`.images`). They are read
by the ``images`` loader when the run starts and held in memory only; every
task's agent gets them with its prompt, so a run with images uses only the
agents that can see them (:meth:`Orchestrator.image_agents`) and fails before
any model call if one cannot be read. The Planner, the Reviewer and the
conversation get their labels, never the images.

Image run containment: text in an image can steer the models that read it,
so a run given images, and every run of a conversation that had one, is held
to the approval floor of :mod:`app.tools.provenance`. The orchestrator marks
the conversation before a run with images can start
(:meth:`Orchestrator._mark_images`) and says, for the whole execution, how
the run relates to images (:meth:`Orchestrator._image_provenance`); agents
and requests have no say in it.

:meth:`Orchestrator.run` executes a run and waits for it;
:meth:`Orchestrator.submit` starts it in the background and returns the run
at once, so callers such as the HTTP API can poll its state.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Coroutine
from typing import Protocol

from app.agents import (
    AgentError,
    AgentRegistry,
    AgentResult,
    AgentTask,
    BrowserAgent,
    BrowserSettings,
    ChatClient,
    ChunkRetriever,
    GuardianAgent,
    GuardianPolicy,
    HistoryMessage,
    ReviewerAgent,
    SafeFetcher,
    TaskCheckpoint,
    TaskInput,
    TaskProgress,
    TaskSuspended,
    build_specialists,
)
from app.agents.guardian import describe as describe_findings
from app.core.lifecycle import ShuttingDownError
from app.core.llm import ImageInput, Usage, image_gate, is_transient
from app.core.tenancy import validate_tenant_id
from app.governance import AgentGovernance, DataScope
from app.knowledge.citations import Citation, CitationRegistry
from app.observability.metrics import Metrics
from app.observability.tracing import Trace, span, use_trace
from app.observability.usage import UsageMeter, use_usage_scope
from app.security.audit import AuditLog, AuditOutcome
from app.security.secrets import redact
from app.security.tenants import TenantPermissions, allowed_agents
from app.tools import (
    UNSETTLED,
    Approval,
    ApprovalStatus,
    ImageProvenance,
    Operation,
    OperationStatus,
    ToolAccess,
    ToolCallRecord,
    ToolCallStatus,
    ToolExecutor,
    use_image_provenance,
)

from .config import OrchestrationSettings
from .images import (
    AttachmentUnavailableError,
    ImageHistoryError,
    ImageInputError,
    ImageLoader,
    ImageScreeningError,
    RunAttachment,
    for_agents,
    for_history,
    for_planner,
    for_reviewer,
)
from .plan import Plan, PlanValidationError
from .planner import Planner, PlanningError
from .state import InMemoryRunStore, Run, RunStatus, RunStore, TaskState, TaskStatus, Wait

logger = logging.getLogger(__name__)

#: Why a run's images were not sent (Phase 7.2b): the notice was withdrawn.
_NO_CONSENT = "the image processing notice is no longer accepted by who started the run"

#: Called with a run by :meth:`Orchestrator.submit` (when it finished) and to
#: listeners (:meth:`Orchestrator.add_listener`).
RunCallback = Callable[[Run], Awaitable[None]]

#: Model routes of the Planner and the Reviewer (agents use their own name).
PLANNER_ROUTE = "planner"
REVIEWER_ROUTE = "reviewer"


class ConversationMemory(Protocol):
    """What the orchestrator needs from conversation memory
    (:class:`app.memory.ConversationStore` implements it)."""

    def exists(self, tenant_id: str, conversation_id: str) -> bool: ...

    def history(self, tenant_id: str, conversation_id: str) -> list[HistoryMessage]: ...

    def mark_images(self, tenant_id: str, conversation_id: str, *, run_id: str) -> bool:
        """Record, for good, that a run of the conversation is given images.
        ``False``: no such conversation. Raises when it cannot be recorded."""
        ...

    def has_image_history(
        self, tenant_id: str, conversation_id: str, *, exclude_run: str | None = None
    ) -> bool:
        """Whether a run of the conversation other than ``exclude_run`` was given images."""
        ...

    def record_turn(
        self,
        tenant_id: str,
        conversation_id: str,
        *,
        run_id: str,
        objective: str,
        output: str,
        citations: list[Citation],
    ) -> None: ...


class Orchestrator:
    def __init__(
        self,
        agents: AgentRegistry,
        planner: Planner,
        *,
        reviewer: ReviewerAgent | None = None,
        guardian: GuardianAgent | None = None,
        settings: OrchestrationSettings | None = None,
        store: RunStore | None = None,
        memory: ConversationMemory | None = None,
        audit: AuditLog | None = None,
        metrics: Metrics | None = None,
        tenant_permissions: TenantPermissions | None = None,
        usage_meter: UsageMeter | None = None,
        images: ImageLoader | None = None,
        governance: AgentGovernance | None = None,
        tools: ToolExecutor | None = None,
    ):
        self.agents = agents
        #: What the agents call tools with: where their actions and approvals
        #: are recorded. Found from the agents when not given.
        self.tools = tools or _executor_of(agents)
        if self.tools is not None:
            self.tools.operations.subscribe(self._operation_changed)
        #: Which agents may work, and with what data; ``None``: no limits here.
        self.governance = governance
        #: Reads the images of runs given attachments (Phase 7.2b); ``None``:
        #: runs cannot be given images.
        self.images = images
        self.planner = planner
        self.tenant_permissions = tenant_permissions
        self.usage_meter = usage_meter
        self.guardian = guardian
        self.memory = memory
        self.audit = audit
        self.metrics = metrics
        #: Background runs started by submit() or resume(), by their asyncio task.
        self._background: dict[asyncio.Task[Run], Run] = {}
        #: Called when a run finishes or starts waiting.
        self._listeners: list[RunCallback] = []
        #: What submit() and resume() were asked to call, by run id.
        self._on_finish: dict[str, RunCallback] = {}
        #: Small jobs started from synchronous code.
        self._chores: set[asyncio.Task[None]] = set()
        #: Who asked to cancel each run being cancelled, by run id.
        self._cancel_requests: dict[str, str] = {}
        #: False once :meth:`drain` started: no new run is accepted.
        self.accepting = True
        self.settings = settings or OrchestrationSettings()
        self.reviewer = reviewer if self.settings.review_results else None
        self.store: RunStore = store or InMemoryRunStore()
        # MAX_PARALLEL_AGENTS bounds the tasks of all runs in flight on this
        # orchestrator, not of each run separately. asyncio primitives belong
        # to one event loop, so the semaphore is recreated if the loop changes
        # (e.g. successive asyncio.run() calls).
        self._slots: asyncio.Semaphore | None = None
        self._slots_loop: asyncio.AbstractEventLoop | None = None

    def _semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._slots is None or self._slots_loop is not loop:
            self._slots = asyncio.Semaphore(self.settings.max_parallel_agents)
            self._slots_loop = loop
        return self._slots

    def create_run(
        self,
        objective: str,
        *,
        tenant_id: str | None = None,
        conversation_id: str | None = None,
        actor: str | None = None,
        attachments: list[RunAttachment] | None = None,
        reply_to: dict[str, str] | None = None,
        request_key: str | None = None,
        request_digest: str | None = None,
    ) -> Run:
        """Create and store a run, after the Guardian's objective checks.

        A blocked objective gives a run that is already ``failed``. Raises
        ``ValueError`` for an empty objective, an invalid tenant, or a
        conversation without memory or without a tenant, and ``LookupError``
        for a conversation the tenant does not have. ``attachments`` must
        have been checked with :meth:`check_images`.
        """
        objective = objective.strip()
        if not objective:
            raise ValueError("objective must not be empty")
        if tenant_id is not None:
            validate_tenant_id(tenant_id)
        if conversation_id is not None:
            if self.memory is None:
                raise ValueError("conversation memory is not enabled")
            if tenant_id is None:
                raise ValueError("a conversation needs a tenant")
            if not self.memory.exists(tenant_id, conversation_id):
                raise LookupError("conversation not found")
        run = Run(
            objective=objective,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            created_by=actor,
            requested_by=[actor] if actor else [],
            attachments=attachments or [],
            reply_to=reply_to,
            request_key=request_key,
            request_digest=request_digest,
        )
        run.conversation_has_image_history = self._has_image_history(run)
        if self.guardian is not None:
            findings = self.guardian.check_objective(objective)
            if findings:
                run.guardian_findings.extend(findings)
                run.fail(f"blocked by guardian: {describe_findings(findings)}")
                logger.warning("run blocked run_id=%s stage=objective", run.id)
                if self.metrics is not None:
                    self.metrics.guardian_block("objective")
                    self.metrics.run_finished("failed", 0.0, 0, 0)
        self.store.save(run)
        if self.audit is not None:
            details: dict[str, object] = {
                "conversation_id": conversation_id,
                "blocked_by_guardian": run.finished,
            }
            if run.attachments:
                details["attachments"] = len(run.attachments)
            self.audit.record(
                "run.created",
                actor=actor or "system",
                tenant_id=tenant_id,
                outcome=AuditOutcome.FAILURE if run.finished else AuditOutcome.SUCCESS,
                target_type="run",
                target_id=run.id,
                details=details,
            )
        return run

    def image_agents(self, tenant_id: str | None) -> list[str]:
        """The agents ``tenant_id``'s runs may use that can see images, and may."""
        return [
            name
            for name in self.agents_for(tenant_id)
            if self.agents.get(name).sees_images() and self._allows_data(name, DataScope.IMAGES)
        ]

    def _allows_data(self, agent: str, scope: DataScope) -> bool:
        return self.governance is None or self.governance.allows_data(agent, scope)

    def image_destinations(self) -> list[str]:
        """Every model any agent may send a run's images to, in order: what
        the image processing notice names."""
        models: list[str] = []
        for agent in self.agents:
            for model in agent.image_models():
                if model not in models:
                    models.append(model)
        return models

    def reviewer_models(self) -> list[str] | None:
        """Every model that may review a run's result, in order (empty when
        unknown); ``None`` when results are not reviewed. The image
        processing notice names them: they receive what the result says about
        the images, never the images."""
        return self.reviewer.models() if self.reviewer is not None else None

    def check_images(
        self,
        attachments: list[RunAttachment] | None,
        *,
        agent: str | None,
        tenant_id: str | None,
    ) -> None:
        """Raise :class:`~.images.ImageInputError` unless a run of
        ``tenant_id`` (with ``agent`` only, or planned) can be given
        ``attachments``: image input must be on, the run needs a tenant, and
        the agent, or for a planned run at least one agent the tenant may use,
        must be able to see images (``model_lacks_vision``) and be registered
        for them (``agent_data_scope``)."""
        if not attachments:
            return
        if self.images is None:
            raise ImageInputError(
                "runs cannot be given images: image input is not enabled",
                code="image_input_disabled",
            )
        if tenant_id is None:
            raise ImageInputError(
                "a run with images needs a tenant", code="attachments_need_tenant"
            )
        seeing = self.image_agents(tenant_id)
        if (agent is None and not seeing) or (agent is not None and agent not in seeing):
            candidates = self.agents_for(tenant_id)
            if agent is not None:
                candidates = [name for name in candidates if name == agent]
            if any(self.agents.get(name).sees_images() for name in candidates):
                who = f"agent {agent!r}" if agent else "the agents that can see images"
                raise ImageInputError(
                    f"{who} may not be given images: the agent registry does not include them "
                    "in the data scope",
                    code="agent_data_scope",
                )
        if agent is not None and agent not in seeing:
            raise ImageInputError(
                f"agent {agent!r} cannot see images: none of its models accepts them "
                "(see VISION_MODELS)",
                code="model_lacks_vision",
            )
        if not seeing:
            raise ImageInputError(
                "no agent available for this tenant can see images: none of their models "
                "accepts them (see VISION_MODELS)",
                code="model_lacks_vision",
            )

    async def run(
        self,
        objective: str,
        *,
        agent: str | None = None,
        tenant_id: str | None = None,
        conversation_id: str | None = None,
        actor: str | None = None,
        attachments: list[RunAttachment] | None = None,
    ) -> Run:
        """Execute ``objective`` and return the run once it finished, or once it
        waits for a person (``run.status``).

        Errors from planning, agents or the review are recorded on the run
        (``status == "failed"``), not raised. If the call is cancelled, or an
        unexpected error escapes, every task worker has stopped and the stored
        run and its unfinished tasks are marked failed before the exception
        propagates, so no run is left in an active state.
        """
        self.check_images(attachments, agent=agent, tenant_id=tenant_id)
        run = self.create_run(
            objective,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            actor=actor,
            attachments=attachments,
        )
        return await self.execute(run, agent=agent)

    def submit(
        self,
        objective: str,
        *,
        agent: str | None = None,
        tenant_id: str | None = None,
        conversation_id: str | None = None,
        on_finish: RunCallback | None = None,
        actor: str | None = None,
        attachments: list[RunAttachment] | None = None,
        before_start: Callable[[Run], None] | None = None,
        reply_to: dict[str, str] | None = None,
        request_key: str | None = None,
        request_digest: str | None = None,
    ) -> Run:
        """Start a run in the background and return it immediately.

        Must be called from a running event loop. Follow the run through
        :attr:`store`; :meth:`aclose` cancels runs still in flight.
        ``on_finish`` is awaited with the run once it completes or fails, also
        after waiting for a person (not when it is cancelled at shutdown, nor
        for a run the Guardian blocked before it started, which is returned
        already failed); its errors are logged. It is forgotten if the server
        restarts: ``reply_to`` is not, see :meth:`add_listener`. Raises
        :class:`~app.core.lifecycle.ShuttingDownError` once :meth:`drain` has
        started.

        ``request_key`` names the request that asks for the run (what it said
        is in ``request_digest``): the store keeps at most one run for it, and
        :meth:`RunStore.find_request` finds it.

        ``before_start`` is called with the stored run before it can start
        (e.g. to record which attachments it uses); if it raises, the run is
        failed without starting and the error is raised. The same happens,
        with :class:`~.images.ImageHistoryError`, when it cannot be recorded
        that a run with images joins its conversation.
        """
        self._check_accepting()
        self.check_images(attachments, agent=agent, tenant_id=tenant_id)
        run = self.create_run(
            objective,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            actor=actor,
            attachments=attachments,
            reply_to=reply_to,
            request_key=request_key,
            request_digest=request_digest,
        )
        if not run.finished:
            self._before_start(run, before_start)
            self._start_background(run, agent, on_finish)
        return run

    def _before_start(self, run: Run, before_start: Callable[[Run], None] | None) -> None:
        try:
            if before_start is not None:
                before_start(run)
            self._mark_images(run)
        except Exception as exc:
            run.fail(f"not started: {type(exc).__name__}")
            self._persist(run)
            logger.warning("run not started run_id=%s error=%s", run.id, type(exc).__name__)
            raise

    def _mark_images(self, run: Run) -> None:
        """Mark the conversation of a run with images. Done before the run can
        start, and again before its images are read, so whatever started the
        run, no model sees an image before its conversation is marked."""
        if not run.attachments or run.conversation_id is None:
            return
        if self.memory is None or run.tenant_id is None:  # create_run refuses both
            raise ImageHistoryError("the run's conversation cannot be marked")
        try:
            marked = self.memory.mark_images(run.tenant_id, run.conversation_id, run_id=run.id)
        except Exception as exc:
            logger.exception("conversation not marked as having images run_id=%s", run.id)
            raise ImageHistoryError(
                "it could not be recorded that the conversation has images"
            ) from exc
        if not marked:
            raise ImageHistoryError("the run's conversation no longer exists")

    def _has_image_history(self, run: Run) -> bool:
        if self.memory is None or run.tenant_id is None or run.conversation_id is None:
            return False
        return self.memory.has_image_history(run.tenant_id, run.conversation_id, exclude_run=run.id)

    def _image_provenance(self, run: Run) -> ImageProvenance:
        """How ``run`` relates to images, now. The conversation is looked up
        each time, so a run in progress is held to the approval floor as soon
        as another run brings images in; once it is, it stays so, even if the
        conversation is deleted meanwhile."""
        if not run.conversation_has_image_history:
            run.conversation_has_image_history = self._has_image_history(run)
        return ImageProvenance(
            run_has_images=bool(run.attachments),
            conversation_has_image_history=run.conversation_has_image_history,
            image_labels=tuple(item.label for item in run.attachments),
        )

    def _check_accepting(self) -> None:
        if not self.accepting:
            raise ShuttingDownError("runs")

    def resume(
        self,
        source: Run,
        *,
        actor: str | None = None,
        on_finish: RunCallback | None = None,
        before_start: Callable[[Run], None] | None = None,
    ) -> Run:
        """Start, in the background, a new run that picks up ``source``.

        ``source`` must be failed or cancelled after planning, not resumed yet,
        and safe to go on with (:meth:`check_resumable`). The new run has the
        same objective, tenant, conversation and plan; the tasks that succeeded
        in ``source`` are reused, those that saved their progress go on from
        there and the others run again. Like :meth:`submit` it is checked by
        the Guardian first (a blocked objective gives a run that is already
        failed and is not started) and returned at once. Raises
        ``ValueError`` when ``source`` cannot be resumed, and the errors of
        :meth:`create_run` (e.g. ``LookupError`` when its conversation was
        deleted), and :class:`~app.core.lifecycle.ShuttingDownError` once
        :meth:`drain` has started. ``before_start`` is as for :meth:`submit`.
        """
        self._check_accepting()
        if (stored := self.store.get(source.id)) is not None:
            # The caller may have read it before another request resumed it.
            source.resumed_by = stored.resumed_by
        self.check_resumable(source)
        self.check_images(source.attachments, agent=None, tenant_id=source.tenant_id)
        run = self.create_run(
            source.objective,
            tenant_id=source.tenant_id,
            conversation_id=source.conversation_id,
            actor=actor,
            attachments=[item.model_copy() for item in source.attachments],
            reply_to=source.reply_to,
        )
        if run.finished:  # blocked by the Guardian: not started
            run.resumed_from = source.id
            self._persist(run)
            return run
        in_progress = [t.id for t in source.tasks if self._saved(source, t) is not None]
        run.resume_from(source, in_progress=in_progress)
        if not self.store.take_over(source, run):
            run.fail("not started: another run already resumes the same run")
            self._persist(run)
            raise ValueError("run was already resumed by another run")
        if self.audit is not None:
            self.audit.record(
                "run.resumed",
                actor=actor or "system",
                tenant_id=run.tenant_id,
                outcome=AuditOutcome.SUCCESS,
                target_type="run",
                target_id=run.id,
                details={
                    "resumed_from": source.id,
                    "reused_tasks": ",".join(t.id for t in run.tasks if t.reused),
                    **({"continued_tasks": ",".join(in_progress)} if in_progress else {}),
                },
            )
        logger.info("run resumed run_id=%s resumed_from=%s", run.id, source.id)
        self._before_start(run, before_start)
        self._start_background(run, None, on_finish)
        return run

    def check_resumable(self, source: Run) -> None:
        """Raise ``ValueError`` saying why ``source`` cannot be resumed, if it cannot."""
        source.check_resumable()
        for task in source.tasks:
            if task.status is TaskStatus.SUCCEEDED or self._saved(source, task) is not None:
                continue
            if (tool := self._may_have_acted(source, task)) is not None:
                raise ValueError(
                    f"task {task.id} called {tool}, which may have changed something, and left no "
                    "progress to go on from: running it again could repeat that. Start a new run "
                    "instead"
                )

    def _saved(self, run: Run, task: TaskState) -> TaskCheckpoint | None:
        """The progress an unfinished task can go on from."""
        if task.status is TaskStatus.SUCCEEDED:
            return None
        return self.store.checkpoint(run.id, task.id)

    def _may_have_acted(self, run: Run, task: TaskState) -> str | None:
        """A tool the task called that may have changed something outside."""
        if self.tools is not None:
            for operation in self.tools.operations.for_task(run.origin_run_id or run.id, task.id):
                if operation.attempts and operation.access is ToolAccess.WRITE:
                    return operation.tool
        for call in task.tool_calls:
            if call.status is ToolCallStatus.DENIED or self._only_read(call.tool):
                continue
            if call.status is ToolCallStatus.PENDING_APPROVAL and self._never_ran(call):
                continue
            return call.tool
        return None

    def _only_read(self, tool: str) -> bool:
        registry = self.tools.registry if self.tools is not None else None
        return registry is not None and tool in registry and not registry.get(tool).can_write

    def _never_ran(self, call: ToolCallRecord) -> bool:
        """Whether the approval of a held call ended without running it."""
        approvals = self.tools.approvals if self.tools is not None else None
        if approvals is None or call.approval_id is None:
            return False
        approval = approvals.store.get(call.approval_id)
        return approval is not None and approval.status in (
            ApprovalStatus.REJECTED,
            ApprovalStatus.EXPIRED,
            ApprovalStatus.REVOKED,
        )

    def add_listener(self, listener: RunCallback) -> None:
        """Await ``listener`` with every background run that finishes or starts
        waiting for a person, also after a restart; its errors are logged. What
        it needs to know must be on the run (``run.reply_to``)."""
        self._listeners.append(listener)

    def _start_background(
        self, run: Run, agent: str | None, on_finish: RunCallback | None = None
    ) -> None:
        if on_finish is not None:
            self._on_finish[run.id] = on_finish
        task = asyncio.create_task(self._work(run, agent), name=f"run-{run.id}")
        self._background[task] = run
        task.add_done_callback(self._forget)

    async def cancel(
        self, run_id: str, *, actor: str | None = None, wait: float = 5.0
    ) -> Run | None:
        """Cancel a background run (started by :meth:`submit` or :meth:`resume`),
        or one that waits for a person.

        The run's tasks are stopped (a tool call already sent may still take
        effect: its operation says what came of it), the approvals it was
        waiting for are revoked, and the run ends ``cancelled``, with
        ``cancelled by <actor>`` as its error; the cancellation is audited.
        Waits up to ``wait`` seconds for the run to stop and returns it,
        normally cancelled by then. Returns ``None`` when the run is not in
        progress here: unknown, already finished, or started with :meth:`run`.
        """
        found = next(((t, r) for t, r in self._background.items() if r.id == run_id), None)
        if found is None:
            paused = self.store.get(run_id)
            if paused is None or not self.store.claim(paused):
                return None
            self._cancelled(paused, actor or "system")
            self._ended(paused)
            await self._tell(paused)
            return paused
        task, run = found
        if task.done() or run.finished:
            return None
        self._cancel_requests[run_id] = actor or "system"
        task.cancel()
        await asyncio.wait({task}, timeout=wait)
        return run

    def _cancelled(self, run: Run, actor: str) -> None:
        """Record that ``run`` was cancelled on ``actor``'s request."""
        if run.finished:
            return
        run.cancel(f"cancelled by {actor}")
        logger.warning("run cancelled run_id=%s by=%s", run.id, actor)
        if self.audit is not None:
            self.audit.record(
                "run.cancelled",
                actor=actor,
                tenant_id=run.tenant_id,
                outcome=AuditOutcome.SUCCESS,
                target_type="run",
                target_id=run.id,
                details={
                    "tasks_succeeded": sum(
                        1 for t in run.tasks if t.status is TaskStatus.SUCCEEDED
                    ),
                    "tasks": len(run.tasks),
                },
            )

    async def _work(self, run: Run, agent: str | None) -> Run:
        """What a background run does: work until it finishes or has to wait,
        then tell those who asked to know."""
        try:
            await self.execute(run, agent=agent)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: S110 - execute() logged it and recorded it on the run
            pass
        await self._tell(run)
        return run

    async def _tell(self, run: Run) -> None:
        callbacks = list(self._listeners)
        if run.finished and (on_finish := self._on_finish.pop(run.id, None)) is not None:
            callbacks.insert(0, on_finish)
        for callback in callbacks:
            try:
                await callback(run)
            except Exception:
                logger.exception("run callback failed run_id=%s", run.id)

    def _forget(self, task: asyncio.Task[Run]) -> None:
        run = self._background.pop(task, None)
        if task.cancelled():
            if run is not None and not run.finished:
                # Cancelled before execute() started, so nothing recorded it.
                actor = self._cancel_requests.pop(run.id, None)
                if actor is None:
                    run.abort("cancelled")
                else:
                    self._cancelled(run, actor)
                self._ended(run)
        else:
            # The error is already logged and recorded on the run by execute().
            task.exception()
        if run is not None:
            self._cancel_requests.pop(run.id, None)
            if run.finished:
                self._on_finish.pop(run.id, None)

    def model_routes(self) -> list[str]:
        """The routes ``MODEL_ROUTES`` may name: every agent, the Planner and the Reviewer."""
        return sorted({*self.agents.names(), PLANNER_ROUTE, REVIEWER_ROUTE})

    def agents_for(self, tenant_id: str | None) -> list[str]:
        """The agents runs of ``tenant_id`` may use, now."""
        names = allowed_agents(self.tenant_permissions, tenant_id, self.agents.names())
        if self.governance is None:
            return names
        return [n for n in names if self.governance.check_agent(n, tenant_id).allowed]

    def refuse_agent(
        self,
        agent: str,
        tenant_id: str | None,
        *,
        actor: str,
        run_id: str | None = None,
        task_id: str | None = None,
    ) -> str | None:
        """Why a run of ``tenant_id`` that names ``agent`` may not use it, or
        ``None`` when it may. A refusal by the agent policy is audited."""
        if not allowed_agents(self.tenant_permissions, tenant_id, [agent]):
            return f"agent {agent!r} is not available for this tenant"
        if self.governance is None:
            return None
        decision = self.governance.check_agent(agent, tenant_id)
        if decision.allowed:
            return None
        self.governance.record_denied(
            agent, decision, actor=actor, tenant_id=tenant_id, run_id=run_id, task_id=task_id
        )
        return f"agent {agent!r} {decision.reason}"

    def _unavailable(self, run: Run, agent: str) -> str:
        """Why ``run`` cannot use ``agent``, which is not among its agents."""
        refused = self.refuse_agent(
            agent, run.tenant_id, actor=run.created_by or "system", run_id=run.id
        )
        with_images = " with images" if run.attachments else ""
        return refused or f"agent {agent!r} is not available for this tenant{with_images}"

    @property
    def active_runs(self) -> int:
        """Background runs started by :meth:`submit` that have not finished."""
        return len(self._background)

    def active_runs_for(self, tenant_id: str | None) -> int:
        """Background runs of ``tenant_id`` (``None``: runs without a tenant) not finished."""
        return sum(1 for run in self._background.values() if run.tenant_id == tenant_id)

    async def execute(self, run: Run, *, agent: str | None = None) -> Run:
        """Execute a run made by :meth:`create_run` (or prepared by :meth:`resume`,
        or claimed by :meth:`_go_on`) until it finishes or waits for a person."""
        if run.finished or run.status is RunStatus.WAITING:
            return run
        if run.status is RunStatus.RUNNING:
            mode = "continued"
        else:
            mode = "resumed" if run.resumed_from else "single" if agent else "planned"
        started = time.monotonic()
        logger.info("run started run_id=%s mode=%s", run.id, mode)
        trace = Trace(run.trace_id, run.trace, max_spans=self.settings.trace_max_spans)
        if self.usage_meter is not None and run.cost is None:
            run.cost = self.usage_meter.new_run_cost()
        if self.metrics is not None:
            self.metrics.runs_active.inc()
        try:
            with (
                use_usage_scope(
                    tenant_id=run.tenant_id, run_id=run.id, task_id=None, cost=run.cost
                ),
                use_trace(trace),
                use_image_provenance(lambda: self._image_provenance(run)),
                span("run", mode=mode) as root,
            ):
                limit = self.settings.run_timeout_seconds
                try:
                    # The time it worked before it had to wait counts.
                    left = max(limit - run.active_seconds, 0.0)
                    async with asyncio.timeout(left) as deadline:
                        await self._drive(run, agent)
                except TimeoutError:
                    if not deadline.expired():
                        raise
                    run.abort(f"timed out after {limit:g}s (RUN_TIMEOUT_SECONDS)")
                    self._limit_hit(run, "run_timeout", limit)
                root.set(status=run.status.value, tasks=len(run.tasks))
                if run.status is RunStatus.FAILED:
                    root.fail(run.error or "failed")
            return run
        except asyncio.CancelledError:
            actor = self._cancel_requests.pop(run.id, None)
            if actor is None:
                # Shutdown, or the caller of run() was cancelled.
                run.abort("cancelled")
                logger.warning("run cancelled run_id=%s", run.id)
                raise
            # Cancelled on request (cancel()): the run ends here, normally.
            self._cancelled(run, actor)
            current = asyncio.current_task()
            if current is not None:
                current.uncancel()
            return run
        except Exception as exc:
            run.abort(f"internal error: {type(exc).__name__}")
            logger.exception("run crashed run_id=%s", run.id)
            raise
        finally:
            if trace.dropped_spans:
                logger.warning(
                    "trace spans dropped run_id=%s count=%d", run.id, trace.dropped_spans
                )
            run.active_seconds += time.monotonic() - started
            if self.metrics is not None:
                self.metrics.runs_active.dec()
                if run.finished:
                    self._count_finished(run)
            if run.finished:
                self._ended(run, counted=True)
            else:
                self._persist(run)

    def _count_finished(self, run: Run) -> None:
        if self.metrics is None or run.finished_at is None:
            return
        elapsed = (run.finished_at - run.created_at).total_seconds() - run.waited_seconds
        usage = run.usage
        self.metrics.run_finished(
            run.status.value, max(elapsed, 0.0), usage.prompt_tokens, usage.completion_tokens
        )

    def _ended(self, run: Run, *, counted: bool = False) -> None:
        """What every run leaves behind: nothing pending in its name, its calls
        as they ended, and its record."""
        if not counted:
            self._count_finished(run)
        if self.tools is not None and self.tools.approvals is not None:
            try:
                withdrawn = self.tools.approvals.run_ended(
                    run.id, reason=f"the run that asked is {run.status.value}"
                )
            except Exception:
                logger.exception("approvals of a finished run not withdrawn run_id=%s", run.id)
            else:
                if withdrawn:
                    self._chore(self.tools.approvals.announce(withdrawn))
        self._refresh_calls(run)
        self._persist(run)
        if (
            self.memory is not None
            and run.tenant_id is not None
            and run.conversation_id is not None
            and not self.memory.exists(run.tenant_id, run.conversation_id)
        ):
            self.conversation_deleted(run.tenant_id, run.conversation_id)

    def conversation_deleted(self, tenant_id: str, conversation_id: str) -> None:
        """Drop what the runs of a deleted conversation saved of it. One that
        is not finished keeps it until it is."""
        self.store.forget_conversation(tenant_id, conversation_id)

    def _chore(self, work: Coroutine[None, None, None]) -> None:
        """Do ``work`` on the side; :meth:`aclose` waits for it."""
        try:
            task = asyncio.get_running_loop().create_task(work)
        except RuntimeError:  # no loop: nobody to do it
            work.close()
            return
        self._chores.add(task)
        task.add_done_callback(self._chores.discard)

    def _refresh_calls(self, run: Run) -> bool:
        """Bring the tool calls that had no outcome up to date with the journal."""
        if self.tools is None:
            return False
        changed = False
        for task in run.tasks:
            for index, call in enumerate(task.tool_calls):
                if call.status not in UNSETTLED or call.operation_id is None:
                    continue
                now = self.tools.outcome(call.operation_id)
                if now is not None and now.status is not call.status:
                    task.tool_calls[index] = now.model_copy(update={"reused": call.reused})
                    changed = True
        return changed

    def _limit_hit(self, run: Run, limit: str, value: float | int) -> None:
        logger.warning("run stopped by a limit run_id=%s limit=%s value=%s", run.id, limit, value)
        if self.metrics is not None:
            self.metrics.limit_hit(limit)
        if self.audit is not None:
            self.audit.record(
                "run.limit_exceeded",
                actor="system",
                tenant_id=run.tenant_id,
                outcome=AuditOutcome.FAILURE,
                target_type="run",
                target_id=run.id,
                details={"limit": limit, "value": value, "tokens": run.usage.total_tokens},
            )

    def _over_budget(self, run: Run) -> bool:
        budget = self.settings.run_max_tokens
        return budget is not None and run.usage.total_tokens >= budget

    def _stop_over_budget(self, run: Run, *, output: str | None = None) -> None:
        budget = self.settings.run_max_tokens
        run.fail(
            f"token budget exceeded: used {run.usage.total_tokens} of {budget} tokens "
            "(RUN_MAX_TOKENS)",
            output=output,
        )
        self._limit_hit(run, "run_max_tokens", budget or 0)

    def _persist(self, run: Run) -> None:
        try:
            self.store.update(run)
        except Exception:
            # The run already holds its result; losing the record is logged,
            # not turned into a failure.
            logger.exception("run could not be stored run_id=%s", run.id)

    # -- Waiting for a person, and going on --------------------------------

    def _suspend(self, run: Run) -> None:
        """Pause ``run``: only people can make it go on."""
        run.wait(self._waits(run))
        logger.info(
            "run waiting run_id=%s for=%s",
            run.id,
            ",".join(f"{wait.reason}:{wait.tool}" for wait in run.waiting_for),
        )
        if self.audit is not None:
            self.audit.record(
                "run.waiting",
                actor="system",
                tenant_id=run.tenant_id,
                outcome=AuditOutcome.SUCCESS,
                target_type="run",
                target_id=run.id,
                details={
                    "operations": ",".join(wait.operation_id for wait in run.waiting_for),
                    "reasons": ",".join(sorted({wait.reason for wait in run.waiting_for})),
                },
            )

    def _waits(self, run: Run) -> list[Wait]:
        waits = []
        for task in run.tasks:
            if task.status is not TaskStatus.WAITING:
                continue
            for call, operation in self._unsettled(task):
                if operation is None or operation.settled:
                    continue
                in_doubt = operation.status in (
                    OperationStatus.UNKNOWN,
                    OperationStatus.NEEDS_REVIEW,
                )
                waits.append(
                    Wait(
                        task_id=task.id,
                        tool=call.tool,
                        operation_id=operation.id,
                        approval_id=operation.approval_id,
                        reason="review" if in_doubt else "approval",
                    )
                )
        return waits

    def _unsettled(self, task: TaskState) -> list[tuple[ToolCallRecord, Operation | None]]:
        """The calls ``task`` waits for, with what the journal says of them now."""
        if self.tools is None:
            return []
        return [
            (call, self.tools.operations.get(call.operation_id))
            for call in task.tool_calls
            if call.status in UNSETTLED and call.operation_id is not None
        ]

    def _ready(self, task: TaskState) -> bool:
        """Whether everything a waiting task waits for is settled."""
        return all(operation is None or operation.settled for _, operation in self._unsettled(task))

    def _anything_ready(self, run: Run) -> bool:
        return any(t.status is TaskStatus.WAITING and self._ready(t) for t in run.tasks)

    def _operation_changed(self, operation: Operation) -> None:
        """The journal's listener. Only looks again later: the change may not
        be final yet, and whoever made it must not wait for a run."""
        if operation.run_id is None or operation.status is OperationStatus.IN_PROGRESS:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # :meth:`continue_ready` finds it.
        loop.call_soon(self._look_again, operation.run_id)

    def _look_again(self, run_id: str) -> None:
        run = self.store.get(run_id)
        if run is None:
            return
        if run.status is RunStatus.WAITING:
            if self._anything_ready(run):
                self._go_on(run)
            elif (waits := self._waits(run)) != run.waiting_for:
                run.waiting_for = waits
                self._refresh_calls(run)
                self._persist(run)
        elif run.finished and self._refresh_calls(run):
            self._persist(run)

    def _go_on(self, run: Run) -> None:
        """Take up a waiting run where it stopped."""
        if not self.accepting:
            return  # The next start does.
        if not self.store.claim(run):
            return
        logger.info("run continued run_id=%s waited_s=%.0f", run.id, run.waited_seconds)
        if self.audit is not None:
            self.audit.record(
                "run.continued",
                actor="system",
                tenant_id=run.tenant_id,
                outcome=AuditOutcome.SUCCESS,
                target_type="run",
                target_id=run.id,
                details={"waited_seconds": round(run.waited_seconds)},
            )
        self._start_background(run, None)

    def recover(self) -> None:
        """At startup, once the stores settled what the stopped server left:
        withdraw the approvals of runs that can no longer use them. Runs that
        wait are taken up by :meth:`continue_ready`."""
        approvals = self.tools.approvals if self.tools is not None else None
        if approvals is None:
            return
        for approval in approvals.store.with_status(ApprovalStatus.PENDING):
            run = self._run_of(approval)
            if run is not None and run.finished:
                approvals.run_ended(run.id, reason=f"the run that asked is {run.status.value}")
                self._refresh_calls(run)
                self._persist(run)

    def _run_of(self, approval: Approval) -> Run | None:
        return self.store.get(approval.run_id) if approval.run_id is not None else None

    def continue_ready(self) -> None:
        """Go on with every waiting run that can, and bring what the others
        wait for up to date. Called at startup and periodically, for what
        changed while nobody was listening (another process, a restart)."""
        for run in self.store.waiting():
            self._look_again(run.id)

    async def drain(self, grace_seconds: float) -> int:
        """Stop accepting runs and wait up to ``grace_seconds`` for the
        background runs in progress to finish. Returns how many are still
        running (:meth:`aclose` cancels them)."""
        self.accepting = False
        tasks = set(self._background)
        if tasks:
            logger.info(
                "waiting for runs in progress count=%d grace_s=%.0f", len(tasks), grace_seconds
            )
            if grace_seconds > 0:
                await asyncio.wait(tasks, timeout=grace_seconds)
        left = sum(1 for task in tasks if not task.done())
        if left:
            logger.warning("runs still in progress at shutdown will be cancelled count=%d", left)
        return left

    async def aclose(self) -> None:
        """Cancel background runs and release agents' resources."""
        tasks = list(self._background)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._chores:
            await asyncio.gather(*self._chores, return_exceptions=True)
        for agent in self.agents:
            if close := getattr(agent, "aclose", None):
                await close()

    def _history(self, run: Run) -> list[HistoryMessage]:
        if self.memory is None or run.tenant_id is None or run.conversation_id is None:
            return []
        history = self.memory.history(run.tenant_id, run.conversation_id)
        # Read after the history: a run with images marks the conversation
        # before it can add to it, so what was read is never missed here.
        if self._has_image_history(run) or any(message.image_context for message in history):
            run.conversation_has_image_history = True
        return history

    def _record_turn(self, run: Run) -> None:
        if self.memory is None or run.tenant_id is None or run.conversation_id is None:
            return
        try:
            self.memory.record_turn(
                run.tenant_id,
                run.conversation_id,
                run_id=run.id,
                objective=for_history(run.objective, run.attachments),
                output=run.output or "",
                citations=run.citations,
            )
        except Exception:
            logger.exception("conversation turn not recorded run_id=%s", run.id)

    async def _drive(self, run: Run, agent: str | None) -> Run:
        objective = run.objective
        history = self._history(run)
        going_on = run.status is RunStatus.RUNNING
        images = await self._load_images(run)
        if images is None:
            if going_on:
                run.stop_tasks("not continued")
            return run
        if going_on:
            # It waited for a person, and goes on for whoever asked for it.
            if (refused := self._requester_refused(run)) is not None:
                run.stop_tasks("not continued")
                run.fail(f"not continued: {refused}")
                return run
            return await self._finish(run, objective, history, images)
        if run.resumed_from is not None:
            if not self._check_resumed_plan(run):
                return run
            run.start_resumed()
            return await self._finish(run, objective, history, images)
        plan: Plan | None = None
        with span("plan", mode="single" if agent else "planned") as plan_span:
            try:
                plan = await self._plan(run, agent, history)
            except (PlanningError, PlanValidationError) as exc:
                if isinstance(exc, PlanningError):
                    run.planning_usage = exc.usage
                plan_span.fail(str(exc))
                run.fail(f"planning failed: {exc}")
                logger.warning("run failed run_id=%s stage=planning error=%s", run.id, exc)
            plan_span.set(
                tasks=len(plan.tasks) if plan else 0,
                prompt_tokens=run.planning_usage.prompt_tokens,
                completion_tokens=run.planning_usage.completion_tokens,
            )
        if plan is None:
            return run
        if self._over_budget(run):
            self._stop_over_budget(run)
            return run

        run.start(plan)
        # From here on a restart can be recovered from: the plan is known.
        self._persist(run)
        return await self._finish(run, objective, history, images)

    def _requester_refused(self, run: Run) -> str | None:
        """Why whoever started (or resumed) ``run`` may no longer have it done."""
        check = self.tools.requester_check if self.tools is not None else None
        return check(run.requested_by[-1]) if check is not None and run.requested_by else None

    async def _load_images(self, run: Run) -> list[ImageInput] | None:
        """The run's images, read now and kept in memory for this execution
        only; ``None`` (the run failed) when one cannot be read."""
        if not run.attachments:
            return []
        if self.images is None or run.tenant_id is None:  # check_images refuses both
            run.fail("images cannot be read: image input is not enabled")
            return None
        with span("images", count=len(run.attachments)) as images_span:
            if not self._may_send_images(run):
                images_span.fail("consent withdrawn")
                run.fail(f"images not sent: {_NO_CONSENT}")
                logger.warning("run failed run_id=%s stage=images", run.id)
                return None
            try:
                self._mark_images(run)
                return await self.images.load(run.tenant_id, run.attachments)
            except (ImageHistoryError, ImageScreeningError) as exc:
                images_span.fail(str(exc))
                run.fail(f"images not sent: {exc}")
            except AttachmentUnavailableError as exc:
                images_span.fail(str(exc))
                run.fail(f"images cannot be read: {exc}")
            except Exception as exc:
                logger.exception("run images not read run_id=%s", run.id)
                images_span.fail(type(exc).__name__)
                run.fail(f"images cannot be read: {type(exc).__name__}")
        logger.warning("run failed run_id=%s stage=images", run.id)
        return None

    def _may_send_images(self, run: Run) -> bool:
        """Whether who started the run still accepts the image notice."""
        if self.images is None or run.tenant_id is None:
            return False
        return self.images.may_send(run.tenant_id, run.created_by)

    def _allowed_agents(self, run: Run) -> list[str]:
        """The agents the run may use: those of its tenant, and of them only
        those that can see images when the run has some."""
        if run.attachments:
            return self.image_agents(run.tenant_id)
        return self.agents_for(run.tenant_id)

    def _check_resumed_plan(self, run: Run) -> bool:
        """Check a resumed run's plan against the agents its tenant may use now."""
        plan = run.plan
        if plan is None:  # Run.resume_from always sets it
            raise RuntimeError(f"resumed run {run.id} has no plan")
        allowed = self._allowed_agents(run)
        with span("plan", mode="resumed", tasks=len(plan.tasks)) as plan_span:
            try:
                for task in plan.tasks:
                    if task.agent in self.agents and task.agent not in allowed:
                        raise PlanValidationError(self._unavailable(run, task.agent))
                plan.validate_for(allowed, max_tasks=len(plan.tasks))
            except PlanValidationError as exc:
                plan_span.fail(str(exc))
                run.fail(f"planning failed: {exc}")
                logger.warning("run failed run_id=%s stage=planning error=%s", run.id, exc)
                return False
        return True

    async def _finish(
        self,
        run: Run,
        objective: str,
        history: list[HistoryMessage],
        images: list[ImageInput],
    ) -> Run:
        """Run the tasks, then aggregate and review the result; or, when they
        can only go on once a person decides, leave the run waiting."""
        while True:
            await self._execute(run, history, images)
            if not any(t.status is TaskStatus.WAITING for t in run.tasks):
                break
            if self._over_budget(run) or any(
                t.status in (TaskStatus.FAILED, TaskStatus.SKIPPED) for t in run.tasks
            ):
                run.stop_tasks("stopped: the run cannot succeed any more")
                break
            # Nothing can change between this look and the pause: both happen
            # without giving way to other work.
            if not self._anything_ready(run):
                self._suspend(run)
                return run

        failed = [t for t in run.tasks if t.status is not TaskStatus.SUCCEEDED]
        if self._over_budget(run):
            self._stop_over_budget(run, output=None if failed else aggregate(run))
            return run
        if failed:
            detail = "; ".join(f"{t.id} {t.status}: {t.error}" for t in failed)
            run.fail(f"tasks did not succeed: {detail}")
            logger.warning("run failed run_id=%s stage=execution", run.id)
            return run

        output = aggregate(run)
        if self.reviewer is None:
            run.complete(output)
        else:
            run.start_review()
            self._persist(run)
            with use_usage_scope(agent=REVIEWER_ROUTE), span("review") as review_span:
                try:
                    run.review = await self.reviewer.review(
                        for_reviewer(
                            objective,
                            run.attachments,
                            image_history=run.conversation_has_image_history,
                        ),
                        output,
                        run.citations,
                    )
                    if run.attachments or run.conversation_has_image_history:
                        # It got labels at most: its verdict does not cover them.
                        run.review.image_content_checked = False
                    run.review_usage = run.review.usage
                except AgentError as exc:
                    run.review_usage = exc.usage
                    review_span.fail(str(exc))
                    run.fail(f"review failed: {exc}", output=output)
                    logger.warning("run failed run_id=%s stage=review error=%s", run.id, exc)
                    return run
                finally:
                    review_span.set(
                        prompt_tokens=run.review_usage.prompt_tokens,
                        completion_tokens=run.review_usage.completion_tokens,
                    )
                review_span.set(approved=run.review.verdict.approved)
            run.complete(output)

        self._record_turn(run)
        usage = run.usage
        logger.info(
            "run completed run_id=%s tasks=%d approved=%s citations=%d "
            "prompt_tokens=%d completion_tokens=%d",
            run.id,
            len(run.tasks),
            run.review.verdict.approved if run.review else None,
            len(run.citations),
            usage.prompt_tokens,
            usage.completion_tokens,
        )
        return run

    async def _plan(self, run: Run, agent: str | None, history: list[HistoryMessage]) -> Plan:
        allowed = self._allowed_agents(run)
        with_images = " with images" if run.attachments else ""
        if agent is not None:
            if agent in self.agents and agent not in allowed:
                raise PlanValidationError(self._unavailable(run, agent))
            plan = Plan.single(agent, run.objective)
            plan.validate_for(allowed, max_tasks=self.settings.max_plan_tasks)
            return plan
        if not allowed:
            raise PlanValidationError(f"no agents are available for this tenant{with_images}")
        with use_usage_scope(agent=PLANNER_ROUTE):
            plan, run.planning_usage = await self.planner.plan(
                for_planner(run.objective, run.attachments),
                self.agents.describe(allowed, tenant_id=run.tenant_id),
                max_tasks=self.settings.max_plan_tasks,
                history=history,
            )
        return plan

    async def _execute(
        self, run: Run, history: list[HistoryMessage], images: list[ImageInput]
    ) -> None:
        done = {task.id: asyncio.Event() for task in run.tasks}
        slots = self._semaphore()
        # Results of a resumed run, or from before this one waited, keep their labels.
        citations = CitationRegistry(
            c for t in run.tasks if t.status is TaskStatus.SUCCEEDED for c in t.citations
        )

        async def execute(state: TaskState) -> None:
            try:
                if state.ended or (state.status is TaskStatus.WAITING and not self._ready(state)):
                    return
                for dep in state.depends_on:
                    await done[dep].wait()
                needed = [run.task(d) for d in state.depends_on]
                blocked = [t.id for t in needed if t.ended and t.status is not TaskStatus.SUCCEEDED]
                if blocked:
                    state.skip(f"dependencies did not succeed: {', '.join(blocked)}")
                    return
                if any(not t.ended for t in needed):
                    return  # One of them waits for a person, so this one does too.
                async with slots:
                    if self._over_budget(run):
                        state.skip(
                            f"token budget of {self.settings.run_max_tokens} tokens used up "
                            "(RUN_MAX_TOKENS)"
                        )
                        return
                    await self._run_task(run, state, history, citations, images)
            finally:
                done[state.id].set()

        workers = [asyncio.create_task(execute(state)) for state in run.tasks]
        try:
            await asyncio.gather(*workers)
        except BaseException:
            # gather() does not stop the other workers when one raises or when
            # it is cancelled: stop and await them all before the caller
            # finalises the run.
            for worker in workers:
                # Cancelling twice would interrupt a worker's own cleanup
                # (wait_for waiting for the agent to stop), so skip workers
                # gather() already cancelled.
                if not worker.done() and not worker.cancelling():
                    worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            raise

    async def _run_task(
        self,
        run: Run,
        state: TaskState,
        history: list[HistoryMessage],
        citations: CitationRegistry,
        images: list[ImageInput],
    ) -> None:
        goes_on = state.status is TaskStatus.WAITING
        saved = self.store.checkpoint(run.id, state.id) if self.tools is not None else None
        if (problem := self._cannot_go_on(run, state, saved, images)) is not None:
            if not goes_on:
                state.start()
            state.fail(problem)
            self._persist(run)
            logger.warning(
                "task not continued run_id=%s task=%s error=%s", run.id, state.id, problem
            )
            return
        agent = self.agents.get(state.agent)
        progress = (
            TaskProgress(saved, lambda cp: self.store.save_checkpoint(run.id, state.id, cp))
            if self.tools is not None
            else None
        )
        inputs = [
            TaskInput(
                task_id=dep.id,
                agent=dep.agent,
                instruction=dep.instruction,
                output=dep.output or "",
                citations=dep.citations,
            )
            for dep in (run.task(d) for d in state.depends_on)
        ]
        task = AgentTask(
            task_id=state.id,
            objective=for_agents(run.objective, run.attachments),
            instruction=state.instruction,
            inputs=inputs,
            tenant_id=run.tenant_id,
            may_read_documents=self._allows_data(state.agent, DataScope.DOCUMENTS),
            history=history if self._allows_data(state.agent, DataScope.CONVERSATION) else [],
            run_id=run.id,
            origin_run_id=run.origin_run_id,
            requested_by=run.requested_by,
            progress=progress,
            tool_calls=state.tool_calls,
            images=images,
        )
        # The agent appends tool calls to this list as they happen, so they are
        # part of the task (and visible while it runs) whatever its outcome.
        # Retries reuse the same task, so the list keeps every attempt's calls.
        state.tool_calls = task.tool_calls
        identity = self.governance.identity(state.agent) if self.governance else None
        if identity is not None:
            state.agent_version, state.agent_revision = identity.version, identity.revision
        state.start()
        self._persist(run)
        logger.info(
            "task %s run_id=%s task=%s agent=%s",
            "continued" if saved is not None else "started",
            run.id,
            state.id,
            state.agent,
        )
        timeout = self.settings.task_timeout_seconds
        with (
            use_usage_scope(task_id=state.id, agent=state.agent),
            span(
                "task",
                task_id=state.id,
                agent=state.agent,
                agent_revision=state.agent_revision,
            ) as task_span,
        ):
            # Tokens of the attempts that failed, or from before the task waited.
            spent = state.usage if goes_on else Usage()
            while True:
                if self._stopped_by_policy(run, state, spent):
                    break
                if images and not self._may_send_images(run):
                    # Consent was withdrawn while the run was in progress.
                    state.fail(f"images not sent: {_NO_CONSENT}", usage=spent)
                    break
                state.attempts += 1
                error: AgentError | None = None
                try:
                    with image_gate(lambda: self._may_send_images(run)):
                        result = await asyncio.wait_for(agent.run(task), timeout=timeout)
                except TimeoutError:
                    state.fail(f"timed out after {timeout:g}s", usage=spent)
                except TaskSuspended as exc:
                    if not self._stopped_by_policy(run, state, spent + exc.usage):
                        state.wait(usage=spent + exc.usage)
                except AgentError as exc:
                    error = exc
                except Exception as exc:
                    # A bug in an agent must not leave the run stuck in "running".
                    logger.exception("task crashed run_id=%s task=%s", run.id, state.id)
                    state.fail(
                        redact(f"unexpected error: {type(exc).__name__}: {exc}"), usage=spent
                    )
                else:
                    # Suspended, or expired, while it worked: its result is not used.
                    if not self._stopped_by_policy(run, state, spent + result.usage):
                        self._finish_task(run, state, result, inputs, citations, spent)
                if error is None:
                    break
                spent += error.usage
                if not self._should_retry(run, state, error, spent, progress):
                    state.fail(str(error), usage=spent)
                    break
                await self._before_retry(run, state, error)
            task_span.set(
                status=state.status.value,
                model=state.model,
                attempts=state.attempts,
                prompt_tokens=state.usage.prompt_tokens,
                completion_tokens=state.usage.completion_tokens,
                tool_calls=len(state.tool_calls),
            )
            if state.status is TaskStatus.FAILED:
                task_span.fail(state.error or state.status.value)
        if state.status is TaskStatus.SUCCEEDED and self.tools is not None:
            self.store.drop_checkpoint(run.id, state.id)
        self._persist(run)
        if state.status is TaskStatus.WAITING:
            logger.info("task waiting run_id=%s task=%s", run.id, state.id)
            return
        if self.metrics is not None:
            latency = state.latency_ms
            self.metrics.task_finished(
                state.agent, state.status.value, latency / 1000 if latency is not None else None
            )
        logger.info(
            "task finished run_id=%s task=%s status=%s latency_ms=%.0f",
            run.id,
            state.id,
            state.status,
            state.latency_ms or 0,
        )

    def _cannot_go_on(
        self,
        run: Run,
        state: TaskState,
        saved: TaskCheckpoint | None,
        images: list[ImageInput],
    ) -> str | None:
        """Why the task may not run, or go on from ``saved``, as things are now.
        Whether its agent may work at all is checked with every attempt."""
        if state.agent not in self.agents:
            return f"agent {state.agent!r} is no longer available"
        # The plan was checked when the run started. One that waited goes on
        # with the agents as they are registered now.
        if images and not self._allows_data(state.agent, DataScope.IMAGES):
            return f"agent {state.agent!r} may no longer be given its images"
        if saved is None:
            if state.status is TaskStatus.WAITING:
                return "its saved progress is missing, so it cannot go on"
            return None
        if saved.agent != state.agent or saved.tenant_id != run.tenant_id:
            return "its saved progress belongs to another agent or tenant"
        for call, operation in self._unsettled(state):
            if operation is None:
                return f"the record of its call to {call.tool} is missing, so it cannot go on"
        # The conversation it goes on with holds what it was given then.
        for scope, given in (
            (DataScope.DOCUMENTS, bool(saved.sources)),
            (DataScope.CONVERSATION, saved.has_history),
            (DataScope.IMAGES, saved.image_message is not None),
        ):
            if given and not self._allows_data(state.agent, scope):
                return f"agent {state.agent!r} may no longer be given its {scope.value}"
        return None

    def _stopped_by_policy(self, run: Run, state: TaskState, usage: Usage) -> bool:
        """Fail the task if its agent may not work, now. ``usage``: spent so far."""
        refused = self.refuse_agent(
            state.agent,
            run.tenant_id,
            actor=run.created_by or "system",
            run_id=run.id,
            task_id=state.id,
        )
        if refused is None:
            return False
        state.fail(f"stopped by the agent policy: {refused}", usage=usage)
        return True

    def _should_retry(
        self,
        run: Run,
        state: TaskState,
        error: AgentError,
        spent: Usage,
        progress: TaskProgress | None,
    ) -> bool:
        """Whether a failed attempt is worth another one (AGENT_TASK_RETRIES).

        Only for transient provider failures, and not when the run's token
        budget is used up. Once the task ran a tool or asked for an approval
        (calls refused before running do not count), only if it saved its
        progress: then it goes on from there instead of starting over.
        """
        # Not `attempts`: that also counts going on after a person decided.
        if len(state.retry_errors) >= self.settings.task_retries or not is_transient(error):
            return False
        if (progress is None or progress.checkpoint is None) and any(
            call.status is not ToolCallStatus.DENIED for call in state.tool_calls
        ):
            return False
        budget = self.settings.run_max_tokens
        return budget is None or run.usage.total_tokens + spent.total_tokens < budget

    async def _before_retry(self, run: Run, state: TaskState, error: AgentError) -> None:
        state.retry_errors.append(str(error))
        delay = self.settings.task_retry_backoff_seconds * 2 ** (len(state.retry_errors) - 1)
        logger.warning(
            "task retried run_id=%s task=%s attempt=%d delay_s=%g error=%s",
            run.id,
            state.id,
            state.attempts + 1,
            delay,
            error,
        )
        if self.metrics is not None:
            self.metrics.task_retried(state.agent)
        await asyncio.sleep(delay)

    def _finish_task(
        self,
        run: Run,
        state: TaskState,
        result: AgentResult,
        inputs: list[TaskInput],
        citations: CitationRegistry,
        spent: Usage,
    ) -> None:
        output, cited = citations.adopt(
            result.output,
            result.citations,
            inherited=(c for item in inputs for c in item.citations),
        )
        # Cited passages are returned and stored with the output, so the
        # Guardian checks them too.
        checked = "\n\n".join([output, *(c.excerpt for c in cited)])
        findings = (
            self.guardian.check_output(checked, task_id=state.id)
            if self.guardian is not None
            else []
        )
        if findings:
            # The output is dropped: it is not stored, passed on or returned.
            run.guardian_findings.extend(findings)
            state.fail(
                f"blocked by guardian: {describe_findings(findings)}", usage=spent + result.usage
            )
            if self.metrics is not None:
                self.metrics.guardian_block("output")
        else:
            state.succeed(output, model=result.model, usage=spent + result.usage, citations=cited)


def _executor_of(agents: AgentRegistry) -> ToolExecutor | None:
    """The executor the agents call tools with, if any was given tools."""
    for agent in agents:
        toolbox = getattr(agent, "toolbox", None)
        if toolbox is not None:
            return toolbox.executor
    return None


def aggregate(run: Run) -> str:
    """Combine the outputs of the plan's final tasks into the run's result."""
    if run.plan is None:
        raise ValueError("run has no plan")
    final = [run.task(task_id) for task_id in run.plan.final_task_ids()]
    if len(final) == 1:
        return final[0].output or ""
    return "\n\n".join(f"## {t.id} ({t.agent})\n\n{t.output or ''}" for t in final)


def build_orchestrator(
    client: ChatClient,
    settings: OrchestrationSettings | None = None,
    *,
    guardian_policy: GuardianPolicy | None = None,
    browser_settings: BrowserSettings | None = None,
    fetcher: SafeFetcher | None = None,
    retriever: ChunkRetriever | None = None,
    memory: ConversationMemory | None = None,
    store: RunStore | None = None,
    tools: ToolExecutor | None = None,
    guardian: GuardianAgent | None = None,
    audit: AuditLog | None = None,
    metrics: Metrics | None = None,
    tenant_permissions: TenantPermissions | None = None,
    usage_meter: UsageMeter | None = None,
    governance: AgentGovernance | None = None,
) -> Orchestrator:
    """An orchestrator with the built-in agents on ``client``.

    Always: the specialists, Planner, Reviewer and Guardian. The Browser agent
    only when ``browser_settings`` allows at least one domain (or a
    ``fetcher`` is given). With ``retriever`` the Researcher searches the
    tenant's documents; with ``memory`` runs can belong to conversations;
    ``store`` replaces the in-memory run store (e.g. with task memory); with
    ``tools`` the specialists get the tools granted to them. ``guardian``
    replaces the one built from ``guardian_policy`` (pass the same instance
    the tool executor uses). ``audit`` and ``metrics`` record runs (Phase 5);
    ``tenant_permissions`` limits the agents each tenant's runs may use;
    ``usage_meter`` records the tokens and cost of every run; ``governance``
    says which agents may work and with what data (pass the same instance to
    the tool executor).

    Model routes (Phase 6): when ``client`` can route (a
    :class:`~app.core.llm.ModelRouter`, which has ``for_route``), each agent,
    the Planner and the Reviewer get a client bound to their own route (the
    agent's name, ``planner``, ``reviewer``), so ``MODEL_ROUTES`` can give
    them different models.
    """
    for_route = getattr(client, "for_route", None)

    def routed(route: str) -> ChatClient:
        return for_route(route) if callable(for_route) else client

    specialists = build_specialists(client, retriever=retriever, tools=tools, client_for=routed)
    if tools is not None:
        tools.check_agents([agent.name for agent in specialists])
    agents = AgentRegistry(specialists)
    if fetcher is None and browser_settings is not None and browser_settings.enabled:
        fetcher = SafeFetcher(browser_settings)
    if fetcher is not None:
        agents.register(BrowserAgent(routed("browser"), fetcher))
    return Orchestrator(
        agents,
        Planner(routed(PLANNER_ROUTE)),
        reviewer=ReviewerAgent(routed(REVIEWER_ROUTE)),
        guardian=guardian or GuardianAgent(guardian_policy),
        settings=settings,
        store=store,
        memory=memory,
        audit=audit,
        metrics=metrics,
        tenant_permissions=tenant_permissions,
        usage_meter=usage_meter,
        governance=governance,
        tools=tools,
    )
