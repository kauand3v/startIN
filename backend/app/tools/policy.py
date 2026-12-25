"""What the tool executor needs to know about the policy of the calling agent.

The policy itself (agent definitions, grants, suspensions) lives in
:mod:`app.governance`; this module only holds the answers it gives, so that
the executor does not depend on how they are reached. An executor without a
policy (``agent_policy=None``) works from the tools file and the tenant
permissions alone.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict

from .base import Tool


class AgentIdentity(BaseModel):
    """Which definition of an agent was in force: recorded with what it did."""

    model_config = ConfigDict(frozen=True)

    #: The version its owner declared, e.g. ``1.2.0``.
    version: str
    #: Fingerprint of the whole definition: changes with any change of it.
    revision: str


class PolicyDecision(BaseModel):
    """Whether the policy lets an agent work, or make a call."""

    model_config = ConfigDict(frozen=True)

    allowed: bool = True
    #: Why not, for logs and the audit trail, e.g. ``agent_suspended``.
    code: str | None = None
    #: Why not, for people and models. Follows the agent's or the tool's name.
    reason: str | None = None
    #: The call is allowed, but a human must approve it first.
    requires_approval: bool = False


ALLOWED = PolicyDecision()


class AgentPolicy(Protocol):
    """Implemented by :class:`app.governance.AgentGovernance`."""

    def identity(self, agent: str) -> AgentIdentity | None: ...

    def check_tool(self, agent: str, tool: Tool, tenant_id: str | None) -> PolicyDecision:
        """Whether ``agent`` may use ``tool`` at all in runs of ``tenant_id``, now."""
        ...

    def check_call(
        self, agent: str, tool: Tool, arguments: Mapping[str, Any], tenant_id: str | None
    ) -> PolicyDecision:
        """:meth:`check_tool`, and whether these ``arguments`` are allowed."""
        ...
