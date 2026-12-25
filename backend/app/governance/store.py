"""What governance keeps in SQLite: suspensions and the history of definitions.

- ``agent_suspensions``: the agents stopped right now, each for one tenant or
  for all of them. Read at every check, so a suspension counts at once, also
  when another process wrote it (the command line).
- ``agent_revisions``: every definition of an agent the backend was started
  with, so the revision recorded with a past run can be looked up after the
  file changed. Append-only: nothing in the code updates or deletes a row.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime

from pydantic import BaseModel

from app.core.db import SQLiteDatabase

#: Scope of a suspension for every tenant. Not a valid tenant id.
ALL_TENANTS = "*"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_suspensions (
    agent TEXT NOT NULL,
    scope TEXT NOT NULL,
    reason TEXT NOT NULL,
    suspended_by TEXT NOT NULL,
    suspended_at TEXT NOT NULL,
    PRIMARY KEY (agent, scope)
);
CREATE TABLE IF NOT EXISTS agent_revisions (
    agent TEXT NOT NULL,
    revision TEXT NOT NULL,
    version TEXT NOT NULL,
    definition TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    PRIMARY KEY (agent, revision)
);
"""


class Suspension(BaseModel):
    agent: str
    #: The tenant whose runs may not use the agent, or :data:`ALL_TENANTS`.
    scope: str
    reason: str
    suspended_by: str
    suspended_at: datetime


class Revision(BaseModel):
    agent: str
    revision: str
    version: str
    #: The definition, as canonical JSON.
    definition: str
    first_seen_at: datetime


class SQLiteGovernanceStore:
    def __init__(self, db: SQLiteDatabase):
        self._db = db
        db.executescript(_SCHEMA)

    def suspend(self, suspension: Suspension) -> bool:
        """Store ``suspension``. ``False``: the agent was suspended there
        already, and that suspension is kept."""
        changed = self._db.execute(
            "INSERT INTO agent_suspensions (agent, scope, reason, suspended_by, suspended_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (agent, scope) DO NOTHING",
            (
                suspension.agent,
                suspension.scope,
                suspension.reason,
                suspension.suspended_by,
                suspension.suspended_at.astimezone(UTC).isoformat(),
            ),
        )
        return changed == 1

    def reinstate(self, agent: str, scope: str) -> bool:
        """Remove the suspension of ``agent`` in ``scope``. ``False``: there was none."""
        changed = self._db.execute(
            "DELETE FROM agent_suspensions WHERE agent = ? AND scope = ?", (agent, scope)
        )
        return changed == 1

    def suspensions(self, scopes: Iterable[str] | None = None) -> list[Suspension]:
        """Suspensions in ``scopes`` (all of them by default), by agent and scope."""
        rows = self._db.query("SELECT * FROM agent_suspensions ORDER BY agent, scope")
        wanted = None if scopes is None else set(scopes)
        return [_suspension(row) for row in rows if wanted is None or row["scope"] in wanted]

    def add_revision(self, revision: Revision) -> bool:
        """Record ``revision`` unless it is known already. ``True``: it is new."""
        changed = self._db.execute(
            "INSERT INTO agent_revisions (agent, revision, version, definition, first_seen_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (agent, revision) DO NOTHING",
            (
                revision.agent,
                revision.revision,
                revision.version,
                revision.definition,
                revision.first_seen_at.astimezone(UTC).isoformat(),
            ),
        )
        return changed == 1

    def revisions(self, agent: str | None = None) -> list[Revision]:
        """Known definitions, oldest first."""
        where, params = ("WHERE agent = ?", (agent,)) if agent is not None else ("", ())
        rows = self._db.query(
            f"SELECT * FROM agent_revisions {where} ORDER BY agent, first_seen_at, rowid",  # noqa: S608
            params,
        )
        return [Revision(**{key: row[key] for key in row.keys()}) for row in rows]  # noqa: SIM118


def _suspension(row: sqlite3.Row) -> Suspension:
    return Suspension(**{key: row[key] for key in row.keys()})  # noqa: SIM118
