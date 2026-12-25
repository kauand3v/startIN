"""Helpers for agent governance tests: definitions, a service on an in-memory
database, and tools that record their calls. No test makes a network call."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.db import SQLiteDatabase
from app.governance import AgentDefinitions, AgentGovernance, SQLiteGovernanceStore
from app.security import AuditLog, InMemoryAuditStore
from app.tools import ReadRisk, ToolAccess
from tests.tools.conftest import Clock, EchoTool

#: The time of tests.tools.conftest.Clock when it starts.
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def at(**delta: float) -> str:
    return (NOW + timedelta(**delta)).isoformat()


def definition(**fields: Any) -> dict[str, Any]:
    """A valid definition of an agent, with ``fields`` changed."""
    return {
        "version": "1.0.0",
        "owner": "Sales operations",
        "organization": "Example Ltd",
        "purpose": "Keeps the CRM tidy.",
        "environments": ["test"],
        "max_risk": "write",
    } | fields


def grant(*tools: str, **fields: Any) -> dict[str, Any]:
    return {"tools": list(tools), **fields}


def governance(
    agents: dict[str, dict[str, Any]] | None = None,
    *,
    clock: Clock | None = None,
    db: SQLiteDatabase | None = None,
    audit: AuditLog | None = None,
    environment: str = "test",
) -> AgentGovernance:
    """The service; with ``agents``, as if they were the registry file."""
    return AgentGovernance(
        SQLiteGovernanceStore(db or SQLiteDatabase(":memory:")),
        AgentDefinitions.model_validate({"agents": agents}) if agents is not None else None,
        environment=environment,
        audit=audit or AuditLog(InMemoryAuditStore()),
        clock=clock or Clock(),
    )


NOTE_SCHEMA = {
    "type": "object",
    "properties": {
        "contact_id": {"type": ["string", "array", "object", "integer", "boolean", "null"]},
        "text": {"type": "string"},
    },
    "additionalProperties": False,
}


def crm_tools() -> dict[str, EchoTool]:
    """``find`` (low-risk read), ``export`` (sensitive read), ``peek`` (a read
    nobody classified) and ``note`` (write)."""
    tools = [
        EchoTool("crm.find", read_risk=ReadRisk.LOW),
        EchoTool("crm.export", read_risk=ReadRisk.SENSITIVE),
        EchoTool("crm.peek"),
        EchoTool("crm.note", access=ToolAccess.WRITE, schema=NOTE_SCHEMA),
    ]
    return {tool.name: tool for tool in tools}
