"""Agent definitions: who each agent is, who answers for it and what it may do.

Optional. Without ``AGENT_REGISTRY_PATH`` nothing changes: the agents have no
registered identity and are limited by the tools file and the tenant
permissions only. With it, a JSON file defines every agent that may run::

    {
      "agents": {
        "analyst": {
          "version": "1.0.0",
          "owner": "Sales operations",
          "organization": "Example Ltd",
          "purpose": "Analyses the sales pipeline and keeps CRM notes.",
          "environments": ["development", "production"],
          "expires_at": "2027-06-30T00:00:00Z",
          "data_scope": ["conversation"],
          "max_risk": "write",
          "grants": [
            {"tools": ["crm.find_contacts"]},
            {
              "tools": ["crm.add_note"],
              "arguments": {"contact_id": ["c42", "c43"]},
              "requires_approval": true,
              "expires_at": "2027-01-31T00:00:00Z"
            }
          ]
        }
      }
    }

**Deny by default.** An agent that is not in the file does not run, and an
agent makes no tool call that none of its grants allows.

- ``version``, ``owner``, ``organization``, ``purpose``: who the agent is and
  who answers for it. Shown to every tenant that may use the agent, so they
  must hold nothing confidential.
- ``environments``: where it may run (compared with ``ENVIRONMENT``), so one
  file can serve all of them.
- ``expires_at``: when it stops running unless its owner renews it.
- ``data_scope``: which data the platform hands it, besides the objective
  and the results of earlier tasks: ``documents`` (searches of the tenant's
  documents), ``conversation`` (earlier messages) and ``images`` (images
  given to the run). Default: none.
- ``max_risk``: the riskiest class of tool it may call (default
  ``low_risk_read``; see :class:`~app.tools.base.ToolRisk`). A read nobody
  classified counts as ``sensitive_read``.
- ``grants``: the tools it may call (names or ``<connector>.*``). With
  ``arguments``, only calls in which each of those arguments has one of the
  listed values (for a list, every item). With ``requires_approval``, a human
  must approve each call. With ``expires_at``, until then. When several
  grants allow a call, it needs approval if any of them says so.

**It only narrows.** A tool call needs the tools file's permission, the
tenant's permission and a grant here. Nothing here lifts an approval that the
approval policy or the approval floor of runs with images asks for, nor any
Guardian check.

The file is checked at startup, so a mistake cannot silently widen or narrow
access: unknown agents, tools and keys stop the backend, and so do grants that
can never apply. It must hold no credentials.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Collection, Mapping
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
    ValidationError,
    model_validator,
)

from app.security.secrets import SECRET_PATTERNS
from app.tools.base import Tool, ToolRisk
from app.tools.policy import AgentIdentity
from app.tools.registry import ToolPermissions, ToolRegistry

ENV_PATH = "AGENT_REGISTRY_PATH"

Environment = Literal["development", "test", "production"]

#: How much a tool can do, from least to most. Not classified: treated as sensitive.
_RISK_RANK = {
    ToolRisk.LOW_RISK_READ: 0,
    ToolRisk.SENSITIVE_READ: 1,
    ToolRisk.UNCLASSIFIED: 1,
    ToolRisk.WRITE: 2,
}


class AgentRegistryError(ValueError):
    """The agent registry file is missing or invalid."""


class DataScope(StrEnum):
    #: Searches of the tenant's uploaded documents.
    DOCUMENTS = "documents"
    #: Earlier messages of the run's conversation.
    CONVERSATION = "conversation"
    #: Images the run was given.
    IMAGES = "images"


def _with_zone(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("must say its time zone, e.g. 2027-06-30T00:00:00Z")
    return value


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Version = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,39}$")]
Moment = Annotated[datetime, AfterValidator(_with_zone)]
#: Strict, so that ``true`` is not read as ``1`` nor ``"1"`` as ``1``.
ArgumentValue = StrictBool | StrictInt | StrictFloat | StrictStr


def _matches(pattern: str, name: str) -> bool:
    # Same patterns as the tools file's grants: a tool name or "<connector>.*".
    if pattern.endswith(".*"):
        return name.partition(".")[0] == pattern[:-2]
    return pattern == name


def _same(value: object, allowed: object) -> bool:
    # In Python True == 1; in a policy it is not.
    if isinstance(value, bool) or isinstance(allowed, bool):
        return value is allowed
    return isinstance(value, str | int | float) and value == allowed


class ToolGrant(BaseModel):
    """Tools an agent may call, and the conditions."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tools: tuple[str, ...] = Field(min_length=1)
    #: Argument name -> the only values it may have.
    arguments: dict[str, Annotated[tuple[ArgumentValue, ...], Field(min_length=1)]] = Field(
        default_factory=dict
    )
    requires_approval: bool = False
    expires_at: Moment | None = None

    def covers(self, tool: str) -> bool:
        return any(_matches(pattern, tool) for pattern in self.tools)

    def expired(self, now: datetime) -> bool:
        return self.expires_at is not None and self.expires_at <= now

    def refused_argument(self, arguments: Mapping[str, Any]) -> str | None:
        """The first restricted argument that is missing or has a value that
        is not listed, if any. An empty list is refused too: to many APIs, no
        filter means everything."""
        for name, allowed in self.arguments.items():
            value = arguments.get(name)
            values = value if isinstance(value, list) else [value]
            if not values or not all(any(_same(v, a) for a in allowed) for v in values):
                return name
        return None


class AgentDefinition(BaseModel):
    """One agent: identity, ownership and policy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Version
    owner: Name
    organization: Name
    purpose: Text
    environments: tuple[Environment, ...] = Field(min_length=1)
    expires_at: Moment | None = None
    data_scope: tuple[DataScope, ...] = ()
    max_risk: ToolRisk = ToolRisk.LOW_RISK_READ
    grants: tuple[ToolGrant, ...] = ()

    @model_validator(mode="after")
    def _known_risk(self) -> AgentDefinition:
        if self.max_risk is ToolRisk.UNCLASSIFIED:
            raise ValueError("max_risk must be low_risk_read, sensitive_read or write")
        return self

    def expired(self, now: datetime) -> bool:
        return self.expires_at is not None and self.expires_at <= now

    def within_risk(self, tool: Tool) -> bool:
        return _RISK_RANK[tool.risk] <= _RISK_RANK[self.max_risk]

    def identity(self) -> AgentIdentity:
        return AgentIdentity(version=self.version, revision=self.revision())

    def revision(self) -> str:
        """Fingerprint of the definition: the same content, the same revision."""
        return hashlib.sha256(self.canonical().encode()).hexdigest()[:12]

    def canonical(self) -> str:
        return json.dumps(
            self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )


class AgentDefinitions(BaseModel):
    """The agent registry file."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agents: dict[str, AgentDefinition]

    def get(self, name: str) -> AgentDefinition | None:
        return self.agents.get(name)

    def validate_against(
        self,
        agents: Collection[str],
        registry: ToolRegistry | None,
        permissions: ToolPermissions | None,
    ) -> None:
        """Fail on names that match nothing and on grants that can never apply.

        ``registry`` and ``permissions`` (the tools file's) are ``None`` when
        tools are off.
        """
        for name, definition in self.agents.items():
            if name not in agents:
                raise AgentRegistryError(
                    f"the agent registry names unknown agent {name!r} "
                    f"(agents: {', '.join(sorted(agents))})"
                )
            if not definition.grants:
                continue
            if registry is None or permissions is None:
                raise AgentRegistryError(
                    f"the agent registry grants tools to {name!r}, but TOOLS_ENABLED is false"
                )
            _check_grants(name, definition, registry, permissions)

    @classmethod
    def load(cls, path: str | Path) -> AgentDefinitions:
        file = Path(path)
        try:
            text = file.read_text(encoding="utf-8")
            data = json.loads(text, object_pairs_hook=_no_duplicates)
        except FileNotFoundError:
            raise AgentRegistryError(f"{ENV_PATH}: file not found: {file}") from None
        except (OSError, ValueError) as exc:
            raise AgentRegistryError(f"{ENV_PATH}: {file} is not readable JSON: {exc}") from None
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                raise AgentRegistryError(
                    f"{ENV_PATH}: {file} contains what looks like a {label}: "
                    "it must not hold credentials"
                )
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['msg']}"
                for e in exc.errors(include_input=False, include_url=False)
            )
            raise AgentRegistryError(f"{ENV_PATH}: {file} is invalid: {problems}") from None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> AgentDefinitions | None:
        """The definitions in ``AGENT_REGISTRY_PATH``, or ``None`` when it is not set."""
        env = os.environ if env is None else env
        path = env.get(ENV_PATH, "").strip()
        return cls.load(path) if path else None


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    # json keeps the last of two equal keys: the first definition of an agent
    # would silently not count.
    data = dict(pairs)
    if len(data) != len(pairs):
        names = [name for name, _ in pairs]
        repeated = sorted({name for name in names if names.count(name) > 1})
        raise ValueError(f"repeated key {repeated[0]!r}")
    return data


def _check_grants(
    agent: str, definition: AgentDefinition, registry: ToolRegistry, permissions: ToolPermissions
) -> None:
    for grant in definition.grants:
        for pattern in grant.tools:
            where = f"the agent registry, {agent!r}: {pattern!r}"
            matched = [tool for tool in registry if _matches(pattern, tool.name)]
            if not matched:
                raise AgentRegistryError(f"{where} matches no configured tool")
            permitted = [tool for tool in matched if permissions.allowed(agent, tool.name)]
            if not permitted:
                raise AgentRegistryError(
                    f"{where} is not granted to this agent in the tools file, "
                    "which the registry can only narrow"
                )
            usable = [tool for tool in permitted if definition.within_risk(tool)]
            if not usable:
                raise AgentRegistryError(
                    f"{where} is above the agent's max_risk ({definition.max_risk.value})"
                )
            for tool in usable:
                known = tool.input_schema.get("properties", {})
                for argument in grant.arguments:
                    if argument not in known:
                        raise AgentRegistryError(
                            f"{where} restricts argument {argument!r}, "
                            f"which {tool.name} does not have"
                        )
                if grant.arguments:
                    if tool.input_schema.get("additionalProperties") is not False:
                        # Another argument could reach what the limited one cannot.
                        raise AgentRegistryError(
                            f"{where} restricts arguments, but the schema of {tool.name} accepts "
                            'unknown ones: it needs "additionalProperties": false'
                        )
                    _check_not_voided(agent, definition, tool)


def _check_not_voided(agent: str, definition: AgentDefinition, tool: Tool) -> None:
    """A restriction means nothing next to a grant of the same tool without one."""
    for other in definition.grants:
        if not other.arguments and other.expires_at is None and other.covers(tool.name):
            raise AgentRegistryError(
                f"the agent registry, {agent!r}: the argument restrictions of {tool.name} have no "
                "effect, because another grant that does not expire allows it without any"
            )
