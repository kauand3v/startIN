"""Agent governance: who each agent is and what it may do, checked as it works.

- :mod:`.definitions`: the agent registry file (``AGENT_REGISTRY_PATH``):
  identity, owner, version, environments, data scope and tool grants.
- :mod:`.service`: the decisions, and suspending or reinstating an agent.
- :mod:`.store`: suspensions and the history of definitions, in SQLite.

The orchestrator and the tool executor enforce it, in addition to the tools
file, the tenant permissions (:mod:`app.security.tenants`), the approval
policy and the Guardian: it narrows them and lifts nothing. The Planner, the
Reviewer and the Guardian are part of the platform, not agents in this sense.
See ``docs/agent-governance.md``.
"""

from .definitions import (
    AgentDefinition,
    AgentDefinitions,
    AgentRegistryError,
    DataScope,
    ToolGrant,
)
from .service import (
    DENIAL_CODES,
    AgentGovernance,
    AlreadySuspendedError,
    NotSuspendedError,
)
from .store import ALL_TENANTS, Revision, SQLiteGovernanceStore, Suspension

__all__ = [
    "ALL_TENANTS",
    "DENIAL_CODES",
    "AgentDefinition",
    "AgentDefinitions",
    "AgentGovernance",
    "AgentRegistryError",
    "AlreadySuspendedError",
    "DataScope",
    "NotSuspendedError",
    "Revision",
    "SQLiteGovernanceStore",
    "Suspension",
    "ToolGrant",
]
