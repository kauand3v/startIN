"""Agent execution interface.

An agent receives one :class:`AgentTask` and returns one :class:`AgentResult`.
The orchestration engine only talks to agents through this interface, so
LLM-backed agents (with or without tools), scripted agents in tests and
custom agents are interchangeable.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.core.llm import (
    ChatRequest,
    ChatResponse,
    ImageInput,
    Message,
    ModelRef,
    ToolDefinition,
    Usage,
)
from app.knowledge.citations import Citation
from app.tools.base import ToolCallRecord


class ChatClient(Protocol):
    """What agents need from the LLM layer. :class:`~app.core.llm.ModelRouter` satisfies it."""

    async def chat(
        self, request: ChatRequest, model: ModelRef | str | None = None
    ) -> ChatResponse: ...


async def forget_answer(
    client: ChatClient, request: ChatRequest, model: ModelRef | str | None = None
) -> None:
    """Tell ``client`` its answer to ``request`` was unusable, so that a cached
    copy is not replayed (the router drops it; clients without a cache have
    nothing to forget and need no ``forget`` method)."""
    forget = getattr(client, "forget", None)
    if forget is not None:
        await forget(request, model)


class TaskInput(BaseModel):
    """The result of an earlier task, handed to a task that depends on it."""

    task_id: str
    agent: str
    instruction: str
    output: str
    #: Sources cited in ``output``, with run-wide labels.
    citations: list[Citation] = Field(default_factory=list)


#: How an earlier message relates to images: its run was given some
#: (``attached``), or it followed such a run (``inherited``).
ImageContext = Literal["attached", "inherited"]


class HistoryMessage(BaseModel):
    """One earlier message of the conversation a run belongs to."""

    role: Literal["user", "assistant"]
    content: str
    #: Set when the message may derive from images given to an earlier run;
    #: those images are not given again.
    image_context: ImageContext | None = None


class TaskCheckpoint(BaseModel):
    """Where an agent is in a task: enough to go on without doing anything twice.

    Saved when the model asks for tool calls, **before** any is made, and again
    once they were. The conversation is kept as it was, so going on makes the
    calls the model already asked for, each in its place, instead of asking the
    model again and getting others. It ends with the model's message whose
    calls are being made; ``turn`` has the outcome of each.
    """

    agent: str
    tenant_id: str | None = None
    #: Never with the images' bytes: ``image_message`` says which message had them.
    messages: list[Message]
    image_message: int | None = None
    #: Tool calls made before the last message's: the position of its first one.
    calls_before: int = 0
    turn: list[ToolCallRecord | None]
    #: The tools as they were offered, for a model that needs them to read the
    #: conversation. What may be called is decided at each call.
    tools: list[ToolDefinition] = Field(default_factory=list)
    #: Document passages the agent was given, to resolve the labels it cites.
    sources: list[Citation] = Field(default_factory=list)
    #: Whether earlier messages of the conversation (memory) are in ``messages``.
    has_history: bool = False


class TaskProgress:
    """The saved progress of one task, handed to its agent.

    ``save`` must not return before the checkpoint is stored; if it raises, the
    agent stops rather than act without a record.
    """

    def __init__(
        self,
        checkpoint: TaskCheckpoint | None = None,
        store: Callable[[TaskCheckpoint], None] | None = None,
    ):
        self.checkpoint = checkpoint
        self._store = store

    def save(self, checkpoint: TaskCheckpoint) -> None:
        checkpoint = checkpoint.model_copy(deep=True)
        if self._store is not None:
            self._store(checkpoint)
        self.checkpoint = checkpoint


class AgentTask(BaseModel):
    """One unit of work for one agent."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    task_id: str
    objective: str = Field(description="The user's overall objective.")
    instruction: str = Field(description="What this agent must do for the objective.")
    inputs: list[TaskInput] = Field(default_factory=list)
    #: Tenant whose documents the agent may search; ``None``: no documents.
    tenant_id: str | None = None
    #: Whether the agent may be given passages of those documents (the
    #: ``documents`` data scope of its registration, :mod:`app.governance`).
    may_read_documents: bool = True
    #: Earlier messages of the conversation, oldest first (conversation memory).
    history: list[HistoryMessage] = Field(default_factory=list)
    #: Run the task belongs to; recorded with tool calls and approval requests.
    run_id: str | None = None
    #: The first run of the chain, when the run resumes another.
    origin_run_id: str | None = None
    #: Who started the run, then who resumed it.
    requested_by: list[str] = Field(default_factory=list)
    #: Where the agent saves its progress, and goes on from when it has some.
    #: ``None``: nowhere; a call that needs a person is then reported to the
    #: model as not done, instead of being waited for.
    progress: TaskProgress | None = Field(default=None, exclude=True, repr=False)
    #: Filled by the agent as it calls tools, so every call is recorded with
    #: the task even when the task fails or times out after a call ran.
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    #: Images the run was given (Phase 7.2b), in the order of their labels
    #: (A1, A2...), which the objective lists. Only agents whose
    #: :meth:`Agent.sees_images` is true are given tasks with images.
    images: list[ImageInput] = Field(default_factory=list)


class AgentResult(BaseModel):
    task_id: str
    agent: str
    output: str
    model: str | None = None
    usage: Usage = Field(default_factory=Usage)
    #: Passages the output cites, with the labels the agent was given.
    citations: list[Citation] = Field(default_factory=list)


class AgentError(Exception):
    """An agent could not complete its task.

    ``usage`` holds tokens already spent, e.g. on an answer that was unusable.
    """

    def __init__(self, agent: str, message: str, *, usage: Usage | None = None):
        self.agent = agent
        self.usage = usage or Usage()
        super().__init__(f"[{agent}] {message}")


class TaskSuspended(Exception):
    """The task cannot go on until something outside happens: a person decides
    on a tool call, or finds out what one did. Its progress is saved; run the
    agent again with it to go on.

    ``calls`` are the ones it waits for, and ``usage`` the tokens spent.
    """

    def __init__(self, calls: list[ToolCallRecord], *, usage: Usage | None = None):
        self.calls = calls
        self.usage = usage or Usage()
        super().__init__("waiting for: " + ", ".join(call.tool for call in calls))


class Agent(ABC):
    """Base class for every agent.

    Subclasses set :attr:`name` (unique in a registry) and :attr:`description`
    (shown to the planner so it can choose the right agent), and implement
    :meth:`run`. ``run`` must raise :class:`AgentError` on failure, and an
    agent that calls tools must save its progress (:class:`TaskProgress`)
    before it acts and may raise :class:`TaskSuspended`.
    """

    name: str
    description: str

    @property
    def role(self) -> str:
        """What the agent does, without the tools it was granted."""
        return self.description

    @abstractmethod
    async def run(self, task: AgentTask) -> AgentResult:
        """Execute ``task`` and return its result."""

    def image_models(self) -> list[str]:
        """The models (``<provider>/<model>``) this agent would send a task's
        images to, in order (Phase 7.2b). Empty, the default: the agent
        cannot see images and gets no task of a run with images."""
        return []

    def sees_images(self) -> bool:
        return bool(self.image_models())
