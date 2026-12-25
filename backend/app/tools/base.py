"""What a tool is, and the record kept of every call.

A :class:`Tool` is one action on an external system: a name, a description
for the model, a JSON Schema for its arguments and an access level. Tools do
not decide who may call them or whether a human must approve the call: the
:class:`~app.tools.executor.ToolExecutor` does, for every call, so every tool
goes through the same execution boundary.

Tool names are ``<connector>.<operation>``, for example ``crm.find_contact``
or ``slack.post_message``. Models see them as ``crm__find_contact``, because
provider APIs do not accept dots in function names.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

#: One part of a tool name: a connector or an operation.
NAME_PART_PATTERN = r"^[a-z][a-z0-9_]{0,29}$"
_NAME_PART = re.compile(NAME_PART_PATTERN)


def tool_name(connector: str, operation: str) -> str:
    """``<connector>.<operation>``, after checking both parts."""
    for kind, part in (("connector", connector), ("operation", operation)):
        if not _NAME_PART.fullmatch(part):
            raise ValueError(
                f"invalid {kind} name {part!r}: 1-30 characters, lower-case letters, "
                "digits and '_', starting with a letter"
            )
    return f"{connector}.{operation}"


def model_name(name: str) -> str:
    """The name a model sees for tool ``name`` (``crm.find`` -> ``crm__find``)."""
    return name.replace(".", "__")


class ToolAccess(StrEnum):
    #: Reads data and changes nothing.
    READ = "read"
    #: Changes something in an external system (sends, creates, updates, deletes).
    WRITE = "write"


class ReadRisk(StrEnum):
    """What a ``read`` tool exposes, as declared by the server (its code or
    the tools file), never by a client or a model."""

    #: Public information, or data of similarly low risk.
    LOW = "low"
    #: Private data: customer or user records, private files or messages,
    #: internal databases, business information, bulk retrieval.
    SENSITIVE = "sensitive"


class ToolRisk(StrEnum):
    """The class of a tool for the approval floor of runs with images
    (:func:`~app.tools.registry.floor_requires_approval`)."""

    LOW_RISK_READ = "low_risk_read"
    SENSITIVE_READ = "sensitive_read"
    WRITE = "write"
    #: A read nobody classified: treated as sensitive.
    UNCLASSIFIED = "unclassified"


class Effect(StrEnum):
    """Whether a call that did not return a result changed the external system."""

    #: Certainly not: the request never left, or the system answered that it refused it.
    NONE = "none"
    #: Yes: only what came back could not be used.
    DONE = "done"
    #: Nobody can tell from here: no answer, or an answer that does not say.
    UNKNOWN = "unknown"


class ToolError(Exception):
    """The tool ran but could not complete: HTTP error, refused request, bad response.

    The message is shown to the model, so it must not contain secrets.
    ``effect`` says whether the action may have happened anyway. It is only
    looked at for tools that can write, and whoever raises the error must
    claim :attr:`Effect.NONE` explicitly: an error nobody classified counts
    as unknown, and an unknown action is never repeated on its own.
    """

    def __init__(self, message: str, *, effect: Effect = Effect.UNKNOWN):
        self.effect = effect
        super().__init__(message)


class Tool(ABC):
    """Base class of every tool.

    Subclasses set :attr:`name`, :attr:`description`, :attr:`input_schema`
    (a JSON Schema object) and :attr:`access`, and implement :meth:`invoke`,
    which receives arguments already validated against the schema and returns
    a JSON-serialisable result, or raises :class:`ToolError`. A ``read`` tool
    should also set :attr:`read_risk`: without it, it is unclassified and its
    calls need approval in runs with images.
    """

    name: str
    description: str
    input_schema: dict[str, Any]
    access: ToolAccess
    #: What a ``read`` tool exposes; ``None``: not classified.
    read_risk: ReadRisk | None = None
    #: Tenant whose data the tool reaches (e.g. Slack with ``SLACK_TENANT_ID``).
    #: When set, only runs of that tenant may call it; ``None``: any tenant.
    tenant_id: str | None = None
    #: For how long the external system recognises an idempotency key, in
    #: seconds: until then the same call can be sent again with the same key
    #: without a second effect. ``None``: it does not, so a call whose outcome
    #: is unknown is not sent again.
    idempotency_window: float | None = None

    @property
    def connector(self) -> str:
        return self.name.partition(".")[0]

    @property
    def risk(self) -> ToolRisk:
        """The tool's class, from its server-side metadata only."""
        if self.access is not ToolAccess.READ:
            return ToolRisk.WRITE
        if self.read_risk is ReadRisk.LOW:
            return ToolRisk.LOW_RISK_READ
        if self.read_risk is ReadRisk.SENSITIVE:
            return ToolRisk.SENSITIVE_READ
        return ToolRisk.UNCLASSIFIED

    @property
    def can_write(self) -> bool:
        """Whether a call may change something outside, so must not be repeated."""
        return self.risk is ToolRisk.WRITE

    def revision(self) -> str:
        """Fingerprint of what a call of this tool does. Recorded when an
        approval is asked for: what a person approves must be what runs."""
        return digest(
            {"name": self.name, "access": self.access.value, "schema": self.input_schema}
            | self.target()
        )

    def target(self) -> dict[str, Any]:
        """What else decides the effect of a call (e.g. host, method, path). No secrets."""
        return {}

    @abstractmethod
    async def invoke(self, arguments: dict[str, Any]) -> Any:
        """Run the action and return its result."""

    async def perform(self, arguments: dict[str, Any], *, idempotency_key: str) -> Any:
        """:meth:`invoke` for an action that may only happen once.

        ``idempotency_key`` is the same for every attempt at the same action.
        Tools with an :attr:`idempotency_window` override this and send it.
        """
        return await self.invoke(arguments)

    async def aclose(self) -> None:
        """Release network resources. Default: nothing to release."""
        return None


def digest(value: Any) -> str:
    """Short fingerprint of a JSON value, whatever the order of its keys."""
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:32]


class ToolContext(BaseModel):
    """Who is calling a tool, and for which run and task."""

    agent: str
    run_id: str | None = None
    task_id: str | None = None
    tenant_id: str | None = None
    #: The first run of the chain, when the run resumes another one: actions
    #: are recorded under it, so every resumption finds them.
    origin_run_id: str | None = None
    #: Which call of the task this is, counted from 0. Together with the run
    #: and the task it names the action, however often the call is made again.
    #: ``None``: the caller does not keep count, so every call is a new action.
    sequence: int | None = None
    #: Who asked for the work: whoever started the run, and resumed it.
    requested_by: list[str] = Field(default_factory=list)


class ToolCallStatus(StrEnum):
    #: The tool ran and returned a result.
    EXECUTED = "executed"
    #: The tool ran (or started) and failed. A tool that can write did not do
    #: its action (otherwise the call is ``unknown``).
    FAILED = "failed"
    #: The call was refused before running: unknown or not permitted tool,
    #: invalid arguments, blocked by the Guardian, call limit reached.
    DENIED = "denied"
    #: Not run: held until a human approves it (see ``approval_id``).
    PENDING_APPROVAL = "pending_approval"
    #: Sent, and nobody can tell whether the action happened: a person must
    #: check (see ``operation_id``). It is not sent again meanwhile.
    UNKNOWN = "unknown"


#: The call has not got its outcome yet: a person has to act first.
UNSETTLED = frozenset({ToolCallStatus.PENDING_APPROVAL, ToolCallStatus.UNKNOWN})


def _now() -> datetime:
    return datetime.now(UTC)


class ToolCallRecord(BaseModel):
    """One tool call made by an agent, as stored with its task."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    #: True when the arguments were not stored because the Guardian blocked them.
    arguments_withheld: bool = False
    status: ToolCallStatus
    #: The result as given to the model (JSON text, possibly truncated).
    result: str | None = None
    #: True when the tool ran but the Guardian kept its result from the model.
    result_withheld: bool = False
    error: str | None = None
    #: Set when the agent policy refused the call: the code of the refusal
    #: (see :data:`app.governance.DENIAL_CODES`).
    denied_by: str | None = None
    approval_id: str | None = None
    #: The action in the operations journal (see :mod:`app.tools.operations`):
    #: every call that can write or that a person had to approve.
    operation_id: str | None = None
    #: Made by an earlier run that this one resumes: not made again.
    reused: bool = False
    started_at: datetime = Field(default_factory=_now)
    finished_at: datetime | None = None

    def for_model(self) -> str:
        """The content of the ``tool`` message that answers this call."""
        payload: dict[str, Any] = {"status": self.status.value}
        if self.status is ToolCallStatus.PENDING_APPROVAL:
            payload["approval_id"] = self.approval_id
            payload["note"] = (
                "Held for human approval. The action has NOT been done. Do not claim it was "
                "done; say that it awaits approval."
            )
        if self.status is ToolCallStatus.UNKNOWN:
            payload["note"] = (
                "It is not known whether the action happened. Do NOT call the tool again for "
                "it and do not claim it was done; say that a person must check it."
            )
        if self.result is not None:
            payload["result"] = self.result
        if self.error is not None:
            payload["error"] = self.error
        return json.dumps(payload, ensure_ascii=False)
