"""Controlled tool registry (Phase 4 — Tools and Integrations).

- :class:`Tool`: one action on an external system, with a JSON Schema for
  its arguments and an access level (``read`` or ``write``).
- :class:`ToolRegistry`, :class:`ToolPermissions`, :class:`ApprovalPolicy`:
  which tools exist, which agent may call which tool (deny by default) and
  which calls need a human approval (``write`` tools, by default).
- :func:`floor_requires_approval`, :func:`use_image_provenance`: the calls
  that always need one in runs that involve images.
- :class:`ToolExecutor`: the execution boundary every call goes through
  (permission, agent policy, schema, Guardian, approval, timeout, result size).
- :class:`ApprovalService`: approval requests, decisions and their outcome,
  kept in SQLite (:class:`SQLiteApprovalStore`).
- REST API tools and business application connectors (:mod:`app.tools.rest`),
  declared in the tools file (:mod:`app.tools.config`).

Built-in integrations (Slack) live in :mod:`app.integrations` and register
their tools here.
"""

from .approvals import (
    Approval,
    ApprovalConflictError,
    ApprovalNotFoundError,
    ApprovalNotifier,
    ApprovalService,
    ApprovalStatus,
    ApprovalStore,
    InMemoryApprovalStore,
    SQLiteApprovalStore,
)
from .base import (
    ReadRisk,
    Tool,
    ToolAccess,
    ToolCallRecord,
    ToolCallStatus,
    ToolContext,
    ToolError,
    ToolRisk,
    model_name,
    tool_name,
)
from .config import ToolsConfig, ToolsConfigError, ToolsSettings
from .executor import AgentToolbox, ToolCallObserver, ToolExecutor, ToolGuard, ToolLimits
from .factory import Tooling, build_tooling
from .policy import AgentIdentity, AgentPolicy, PolicyDecision
from .provenance import (
    TEXT_ONLY,
    ImageProvenance,
    current_image_provenance,
    involves_images,
    use_image_provenance,
)
from .registry import (
    ApprovalPolicy,
    ToolPermissions,
    ToolRegistry,
    UnknownToolError,
    floor_requires_approval,
)
from .rest import RestAuth, RestConnector, RestConnectorConfig, RestOperation, RestOperationTool

__all__ = [
    "TEXT_ONLY",
    "AgentIdentity",
    "AgentPolicy",
    "AgentToolbox",
    "Approval",
    "ApprovalConflictError",
    "ApprovalNotFoundError",
    "ApprovalNotifier",
    "ApprovalPolicy",
    "ApprovalService",
    "ApprovalStatus",
    "ApprovalStore",
    "ImageProvenance",
    "InMemoryApprovalStore",
    "PolicyDecision",
    "ReadRisk",
    "RestAuth",
    "RestConnector",
    "RestConnectorConfig",
    "RestOperation",
    "RestOperationTool",
    "SQLiteApprovalStore",
    "Tool",
    "ToolAccess",
    "ToolCallObserver",
    "ToolCallRecord",
    "ToolCallStatus",
    "ToolContext",
    "ToolError",
    "ToolExecutor",
    "ToolGuard",
    "ToolLimits",
    "ToolPermissions",
    "ToolRegistry",
    "ToolRisk",
    "Tooling",
    "ToolsConfig",
    "ToolsConfigError",
    "ToolsSettings",
    "UnknownToolError",
    "build_tooling",
    "current_image_provenance",
    "floor_requires_approval",
    "involves_images",
    "model_name",
    "tool_name",
    "use_image_provenance",
]
