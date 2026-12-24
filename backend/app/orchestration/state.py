"""Execution state of a run and of each of its tasks.

State changes go through methods that check the transition is allowed, so a
run can never, for example, go from ``completed`` back to ``running``.
A run ends ``completed``, ``failed`` or ``cancelled`` (stopped on request).
A run whose tasks can only go on once a person decides something is
``waiting``: nothing runs, nothing is lost, and the same run goes on later
(``waiting_for`` says what it needs).
A failed or cancelled run that had a plan can be resumed, once, by a new run
(:meth:`Run.resume_from`), which keeps the tasks that succeeded, goes on with
those that saved their progress and runs the others again.
Runs are kept by a :class:`RunStore`: :class:`InMemoryRunStore` here, or the
SQLite-backed task memory (:class:`app.memory.SQLiteRunStore`), which keeps
finished runs across restarts.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal, Protocol

from pydantic import BaseModel, Field, computed_field

from app.agents import GuardianFinding, Review, TaskCheckpoint
from app.core.llm import Usage
from app.knowledge.citations import Citation, sort_citations
from app.observability.tracing import Span, new_trace_id
from app.observability.usage import RunCost
from app.tools import ToolCallRecord, ToolCallStatus

from .images import RunAttachment
from .plan import Plan


class InvalidTransitionError(RuntimeError):
    pass


class TaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    #: A tool call it made needs a person (see ``Run.waiting_for``).
    WAITING = "waiting"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"  # a task it depends on did not succeed


class RunStatus(StrEnum):
    PLANNING = "planning"
    RUNNING = "running"
    #: Paused until a person decides (see ``Run.waiting_for``); not finished.
    WAITING = "waiting"
    REVIEWING = "reviewing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"  # stopped on request (see Orchestrator.cancel)


#: Statuses a run ends in.
FINISHED = frozenset({RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED})

_TASK_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.PENDING: {TaskStatus.RUNNING, TaskStatus.SKIPPED},
    TaskStatus.RUNNING: {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.WAITING},
    TaskStatus.WAITING: {TaskStatus.RUNNING, TaskStatus.FAILED},
    TaskStatus.SUCCEEDED: set(),
    TaskStatus.FAILED: set(),
    TaskStatus.SKIPPED: set(),
}

_RUN_TRANSITIONS: dict[RunStatus, set[RunStatus]] = {
    RunStatus.PLANNING: {RunStatus.RUNNING, RunStatus.FAILED, RunStatus.CANCELLED},
    RunStatus.RUNNING: {
        RunStatus.WAITING,
        RunStatus.REVIEWING,
        RunStatus.COMPLETED,
        RunStatus.FAILED,
        RunStatus.CANCELLED,
    },
    RunStatus.WAITING: {RunStatus.RUNNING, RunStatus.FAILED, RunStatus.CANCELLED},
    RunStatus.REVIEWING: {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED},
    RunStatus.COMPLETED: set(),
    RunStatus.FAILED: set(),
    RunStatus.CANCELLED: set(),
}


def _now() -> datetime:
    return datetime.now(UTC)


class Wait(BaseModel):
    """Something a run waits for before one of its tasks can go on."""

    task_id: str
    tool: str
    #: The action (``/api/v1/operations``) and, if it needs one, its approval.
    operation_id: str
    approval_id: str | None = None
    #: ``approval``: a person must approve or reject the call. ``review``: the
    #: call was sent, nobody can tell whether it happened, and a person must
    #: check and say.
    reason: Literal["approval", "review"]


class TaskState(BaseModel):
    id: str
    agent: str
    #: Which definition of the agent did the task (``None``: no agent
    #: registry, or the task did not start). See :mod:`app.governance`.
    agent_version: str | None = None
    agent_revision: str | None = None
    instruction: str
    depends_on: list[str] = Field(default_factory=list)
    status: TaskStatus = TaskStatus.PENDING
    output: str | None = None
    error: str | None = None
    model: str | None = None
    usage: Usage = Field(default_factory=Usage)
    #: Document passages cited in ``output``, with run-wide labels.
    citations: list[Citation] = Field(default_factory=list)
    #: Tool calls the agent made, in order, whatever their outcome.
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    #: Times the agent was run for this task: more than 1 after retries, and
    #: after it waited for a person.
    attempts: int = 0
    #: Errors of the attempts that failed and were retried (AGENT_TASK_RETRIES).
    retry_errors: list[str] = Field(default_factory=list)
    #: Result taken over from the run this one resumes (see ``Run.resumed_from``):
    #: not run again, and its tokens are counted in that run, not this one.
    reused: bool = False
    started_at: datetime | None = None
    finished_at: datetime | None = None
    #: Since when it waits for a person, and how long it did before.
    waiting_since: datetime | None = None
    waited_seconds: float = 0.0

    @computed_field
    @property
    def latency_ms(self) -> float | None:
        """How long the task worked, without the time it waited for a person."""
        if self.started_at is None or self.finished_at is None:
            return None
        elapsed = (self.finished_at - self.started_at).total_seconds() - self.waited_seconds
        return max(elapsed, 0.0) * 1000

    def _move(self, status: TaskStatus) -> None:
        if status not in _TASK_TRANSITIONS[self.status]:
            raise InvalidTransitionError(f"task {self.id}: {self.status} -> {status}")
        self.status = status

    @property
    def ended(self) -> bool:
        return self.status in (TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.SKIPPED)

    def start(self) -> None:
        """Start, or go on after waiting."""
        self._move(TaskStatus.RUNNING)
        self._stop_waiting()
        if self.started_at is None:
            self.started_at = _now()

    def wait(self, *, usage: Usage) -> None:
        """Pause until a person decides. ``usage``: spent so far."""
        self._move(TaskStatus.WAITING)
        self.usage = usage
        self.waiting_since = _now()

    def _stop_waiting(self) -> None:
        if self.waiting_since is not None:
            self.waited_seconds += (_now() - self.waiting_since).total_seconds()
            self.waiting_since = None

    def succeed(
        self,
        output: str,
        *,
        model: str | None,
        usage: Usage,
        citations: list[Citation] | None = None,
    ) -> None:
        self._move(TaskStatus.SUCCEEDED)
        self.output, self.model, self.usage = output, model, usage
        self.citations = list(citations or [])
        self.finished_at = _now()

    def fail(self, error: str, *, usage: Usage | None = None) -> None:
        self._move(TaskStatus.FAILED)
        self._stop_waiting()
        self.error = error
        if usage is not None:
            self.usage = usage
        self.finished_at = _now()

    def skip(self, reason: str) -> None:
        self._move(TaskStatus.SKIPPED)
        self.error = reason
        self.finished_at = _now()


class Run(BaseModel):
    """One execution of an objective: plan, task states, result and review."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    objective: str
    #: Tenant the run works for: its documents and conversations. ``None``: no tenant.
    tenant_id: str | None = None
    #: Conversation the run belongs to (conversation memory), if any.
    conversation_id: str | None = None
    #: Who started the run: ``key:<id>``, ``shared-key``, ``slack:<user id>``...
    created_by: str | None = None
    #: The failed or cancelled run this one resumes (see :meth:`resume_from`),
    #: and the first of the chain: actions are recorded under it.
    resumed_from: str | None = None
    origin_run_id: str | None = None
    #: The run that resumed this one, if one did.
    resumed_by: str | None = None
    #: Who started the first run of the chain, then who resumed it, in order.
    requested_by: list[str] = Field(default_factory=list)
    #: Names the request that started the run, so that sending it again finds
    #: this run instead of starting another (``Idempotency-Key``), and what it said.
    request_key: str | None = None
    request_digest: str | None = None
    #: Where the result goes besides the API (e.g. a Slack thread). Kept with
    #: the run, so it still arrives after a restart.
    reply_to: dict[str, str] | None = None
    #: Images the run was given (Phase 7.2b): references to its tenant's
    #: attachments, never their content. Empty for a text-only run.
    attachments: list[RunAttachment] = Field(default_factory=list)
    conversation_has_image_history: bool = Field(
        default=False,
        description="Whether another run of its conversation was given images, before this one "
        "or while it ran: it may have received text derived from them, and its tool calls are "
        "held for approval like those of a run with images.",
    )
    status: RunStatus = RunStatus.PLANNING
    #: What a person must do for the run to go on, while it is ``waiting``.
    waiting_for: list[Wait] = Field(default_factory=list)
    waiting_since: datetime | None = None
    #: How long it waited, and how long it worked: only the second counts
    #: against RUN_TIMEOUT_SECONDS.
    waited_seconds: float = 0.0
    active_seconds: float = 0.0
    plan: Plan | None = None
    tasks: list[TaskState] = Field(default_factory=list)
    output: str | None = None
    error: str | None = None
    review: Review | None = None
    guardian_findings: list[GuardianFinding] = Field(default_factory=list)
    #: Tokens spent on the review, also when it failed to produce a verdict.
    review_usage: Usage = Field(default_factory=Usage)
    planning_usage: Usage = Field(default_factory=Usage)
    #: What the run's model calls cost, with LLM_PRICES (see app.observability.usage).
    #: ``None`` when cost tracking is off.
    cost: RunCost | None = None
    created_at: datetime = Field(default_factory=_now)
    finished_at: datetime | None = None
    #: Execution trace (see app.observability.tracing). Served by
    #: ``GET /api/v1/runs/{id}/trace``, not with the run.
    trace_id: str = Field(default_factory=new_trace_id)
    trace: list[Span] = Field(default_factory=list)

    def task(self, task_id: str) -> TaskState:
        for task in self.tasks:
            if task.id == task_id:
                return task
        raise KeyError(task_id)

    @computed_field
    @property
    def citations(self) -> list[Citation]:
        """Passages cited in the result: those of the plan's final tasks."""
        if self.plan is None or not self.tasks:
            return []
        final = set(self.plan.final_task_ids())
        return sort_citations(c for t in self.tasks if t.id in final for c in t.citations)

    @property
    def finished(self) -> bool:
        return self.status in FINISHED

    @property
    def resumable(self) -> bool:
        """Failed or cancelled after planning, and not resumed yet: a new run
        can pick it up."""
        return (
            self.status in (RunStatus.FAILED, RunStatus.CANCELLED)
            and self.plan is not None
            and self.resumed_by is None
        )

    def check_resumable(self) -> None:
        """Raise ``ValueError`` saying why this run cannot be resumed, if it cannot."""
        if self.status not in (RunStatus.FAILED, RunStatus.CANCELLED):
            raise ValueError(f"only failed or cancelled runs can be resumed (status {self.status})")
        if self.plan is None:
            raise ValueError("run stopped before it had a plan: start a new run instead")
        if self.resumed_by is not None:
            # Two runs picking up the same work would do it twice.
            raise ValueError(f"run was already resumed by run {self.resumed_by}")

    @computed_field
    @property
    def approval_requests(self) -> list[str]:
        """Ids of the approvals this run's tool calls asked for (see ``/api/v1/approvals``)."""
        return [
            call.approval_id
            for task in self.tasks
            for call in task.tool_calls
            if call.status is ToolCallStatus.PENDING_APPROVAL and call.approval_id
        ]

    @computed_field
    @property
    def usage(self) -> Usage:
        """Tokens used by planning, every task and the review."""
        parts = [self.planning_usage, *(t.usage for t in self.tasks), self.review_usage]
        return Usage(
            prompt_tokens=sum(u.prompt_tokens for u in parts),
            completion_tokens=sum(u.completion_tokens for u in parts),
        )

    def _move(self, status: RunStatus) -> None:
        if status not in _RUN_TRANSITIONS[self.status]:
            raise InvalidTransitionError(f"run {self.id}: {self.status} -> {status}")
        self.status = status

    def start(self, plan: Plan) -> None:
        self._move(RunStatus.RUNNING)
        self.plan = plan
        self.tasks = [
            TaskState(id=t.id, agent=t.agent, instruction=t.instruction, depends_on=t.depends_on)
            for t in plan.tasks
        ]

    def resume_from(self, source: Run, *, in_progress: Collection[str] = ()) -> None:
        """Take over ``source``'s plan before this run starts.

        Tasks that succeeded in ``source`` keep their result, citations and
        model and are marked ``reused``: they are not run again and their
        tokens stay counted in ``source`` (their tool calls stay there too).
        The tasks ``in_progress`` saved where they were: they go on from there,
        with the calls they made (marked ``reused``). Every other task starts
        over. Start the run with :meth:`start_resumed`.
        """
        if self.status is not RunStatus.PLANNING or self.plan is not None:
            raise InvalidTransitionError(f"run {self.id}: cannot resume once started")
        source.check_resumable()
        self.resumed_from = source.id
        self.origin_run_id = source.origin_run_id or source.id
        self.requested_by = [*source.requested_by, *self.requested_by]
        self.plan = source.plan
        self.tasks = [
            task.model_copy(
                deep=True,
                update={"reused": True, "usage": Usage(), "tool_calls": [], "retry_errors": []},
            )
            if task.status is TaskStatus.SUCCEEDED
            else TaskState(
                id=task.id,
                agent=task.agent,
                instruction=task.instruction,
                depends_on=list(task.depends_on),
                tool_calls=[
                    call.model_copy(deep=True, update={"reused": True}) for call in task.tool_calls
                ]
                if task.id in in_progress
                else [],
            )
            for task in source.tasks
        ]

    def start_resumed(self) -> None:
        """Start running a run prepared by :meth:`resume_from`."""
        if self.plan is None or self.resumed_from is None:
            raise InvalidTransitionError(f"run {self.id}: not prepared by resume_from")
        self._move(RunStatus.RUNNING)

    def wait(self, waits: list[Wait]) -> None:
        """Pause until a person does what ``waits`` say."""
        self._move(RunStatus.WAITING)
        self.waiting_for = waits
        self.waiting_since = _now()

    def go_on(self) -> None:
        """Run again after :meth:`wait`."""
        self._move(RunStatus.RUNNING)
        self._stop_waiting()

    def _stop_waiting(self) -> None:
        self.waiting_for = []
        if self.waiting_since is not None:
            self.waited_seconds += (_now() - self.waiting_since).total_seconds()
            self.waiting_since = None

    def start_review(self) -> None:
        self._move(RunStatus.REVIEWING)

    def complete(self, output: str) -> None:
        self._move(RunStatus.COMPLETED)
        self.output = output
        self.finished_at = _now()

    def fail(self, error: str, *, output: str | None = None) -> None:
        """Mark the run failed. ``output`` keeps a result that failed review."""
        self._move(RunStatus.FAILED)
        self._stop_waiting()
        self.error = error
        if output is not None:
            self.output = output
        self.finished_at = _now()

    def cancel(self, reason: str) -> None:
        """End an unfinished run as ``cancelled``: its running tasks fail and
        its pending ones are skipped, with ``reason``."""
        self._move(RunStatus.CANCELLED)
        self._stop_waiting()
        self.stop_tasks(reason)
        self.error = reason
        self.finished_at = _now()

    def abort(self, reason: str) -> None:
        """Fail an unfinished run and its unfinished tasks with ``reason``.

        Does nothing on a run that already finished.
        """
        if self.finished:
            return
        self.stop_tasks(reason)
        self.fail(reason)

    def stop_tasks(self, reason: str) -> None:
        """End the tasks that did not end, with ``reason``."""
        for task in self.tasks:
            if task.status in (TaskStatus.RUNNING, TaskStatus.WAITING):
                task.fail(reason)
            elif task.status is TaskStatus.PENDING:
                task.skip(reason)


class RunStore(Protocol):
    """Where the orchestrator keeps runs.

    ``save`` adds a new run; ``update`` records the new state of a run that
    was saved before (the orchestrator calls it whenever a run or one of its
    tasks changes state). ``list`` returns the runs of one tenant (``None``:
    runs without a tenant), most recent first.
    """

    def save(self, run: Run) -> None: ...

    def update(self, run: Run) -> None: ...

    def get(self, run_id: str) -> Run | None: ...

    def list(self, *, tenant_id: str | None = None, limit: int | None = None) -> list[Run]: ...

    def find_request(self, request_key: str) -> Run | None:
        """The run started by the request ``request_key`` names, if any."""
        ...

    def waiting(self) -> Collection[Run]:
        """Every run that waits for a person."""
        ...

    def claim(self, run: Run) -> bool:
        """Take a waiting run to go on with it, or to end it: only one caller
        gets ``True``, and the run is ``running`` from then on."""
        ...

    def take_over(self, source: Run, run: Run) -> bool:
        """Record together that ``run`` resumes ``source`` and has its tasks'
        saved progress. ``False``, with nothing recorded, when another run
        already resumes it, whatever this copy of ``source`` says."""
        ...

    def save_checkpoint(self, run_id: str, task_id: str, checkpoint: TaskCheckpoint) -> None: ...

    def checkpoint(self, run_id: str, task_id: str) -> TaskCheckpoint | None: ...

    def drop_checkpoint(self, run_id: str, task_id: str) -> None: ...

    def forget_conversation(self, tenant_id: str, conversation_id: str) -> None:
        """Drop the saved progress of the finished runs of a deleted
        conversation: it quotes the conversation, and they cannot be resumed."""
        ...


class InMemoryRunStore:
    """Keeps runs in process memory, dropping the oldest beyond ``max_runs``
    (those that finished first, so that work in progress is not forgotten)."""

    def __init__(self, max_runs: int = 1000):
        if max_runs < 1:
            raise ValueError("max_runs must be at least 1")
        self._max_runs = max_runs
        self._runs: dict[str, Run] = {}
        self._checkpoints: dict[tuple[str, str], TaskCheckpoint] = {}

    def save(self, run: Run) -> None:
        self._runs.pop(run.id, None)
        self._runs[run.id] = run
        while len(self._runs) > self._max_runs:
            others = [r for r in self._runs.values() if r.id != run.id]
            oldest = next((r for r in others if r.finished), None) or next(iter(others), run)
            del self._runs[oldest.id]
            for key in [key for key in self._checkpoints if key[0] == oldest.id]:
                del self._checkpoints[key]

    def update(self, run: Run) -> None:
        # Runs are held by reference, so their state is already current.
        if run.id not in self._runs:
            self.save(run)

    def get(self, run_id: str) -> Run | None:
        return self._runs.get(run_id)

    def list(self, *, tenant_id: str | None = None, limit: int | None = None) -> list[Run]:
        """Runs of ``tenant_id`` (``None``: runs without a tenant), most recent first."""
        runs = [r for r in reversed(self._runs.values()) if r.tenant_id == tenant_id]
        return runs[:limit] if limit is not None else runs

    def find_request(self, request_key: str) -> Run | None:
        return next((r for r in self._runs.values() if r.request_key == request_key), None)

    def waiting(self) -> Collection[Run]:
        return [r for r in self._runs.values() if r.status is RunStatus.WAITING]

    def claim(self, run: Run) -> bool:
        current = self._runs.get(run.id)
        if current is None or current.status is not RunStatus.WAITING:
            return False
        run.go_on()
        return True

    def take_over(self, source: Run, run: Run) -> bool:
        stored = self._runs.get(source.id, source)
        if stored.resumed_by is not None:
            return False
        stored.resumed_by = source.resumed_by = run.id
        self.update(run)
        for run_id, task_id in [key for key in self._checkpoints if key[0] == source.id]:
            self._checkpoints[run.id, task_id] = self._checkpoints.pop((run_id, task_id))
        return True

    def save_checkpoint(self, run_id: str, task_id: str, checkpoint: TaskCheckpoint) -> None:
        self._checkpoints[run_id, task_id] = checkpoint

    def checkpoint(self, run_id: str, task_id: str) -> TaskCheckpoint | None:
        saved = self._checkpoints.get((run_id, task_id))
        return saved.model_copy(deep=True) if saved is not None else None

    def drop_checkpoint(self, run_id: str, task_id: str) -> None:
        self._checkpoints.pop((run_id, task_id), None)

    def forget_conversation(self, tenant_id: str, conversation_id: str) -> None:
        for run_id, task_id in list(self._checkpoints):
            run = self._runs.get(run_id)
            if (
                run is not None
                and run.finished
                and (run.tenant_id, run.conversation_id) == (tenant_id, conversation_id)
            ):
                self.drop_checkpoint(run_id, task_id)
