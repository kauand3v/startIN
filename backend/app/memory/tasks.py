"""Task memory: runs and their tasks, kept in SQLite.

Every run is written when it is created and again whenever it, or one of its
tasks, changes state, with its plan, the status, output, citations, model and
token usage of each task, the review and the Guardian findings. Outputs the
Guardian blocked are never part of a run, so they are never written. Runs
outlive the process: one that waits for a person still waits after a restart,
and one that was working when the server stopped is marked failed on the next
start, with its plan and what its tasks had done, so it can be resumed.

The progress of a task that calls tools (:class:`~app.agents.TaskCheckpoint`:
its conversation with the model) is kept apart, until the task succeeds.

While a run is active the store keeps the live object, so readers see its
current state.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Collection

from app.agents import TaskCheckpoint
from app.core.db import SQLiteDatabase
from app.orchestration.state import FINISHED, Run, RunStatus

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    tenant_id TEXT,
    conversation_id TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_runs_tenant ON runs (tenant_id, created_at);
CREATE TABLE IF NOT EXISTS run_checkpoints (
    run_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (run_id, task_id)
);
"""

_ACTIVE = (RunStatus.PLANNING.value, RunStatus.RUNNING.value, RunStatus.REVIEWING.value)


class SQLiteRunStore:
    """A :class:`~app.orchestration.RunStore` that persists runs."""

    def __init__(self, db: SQLiteDatabase):
        self._db = db
        self._live: dict[str, Run] = {}
        db.executescript(SCHEMA)
        columns = {row["name"] for row in db.query("PRAGMA table_info(runs)")}
        if "request_key" not in columns:
            db.execute("ALTER TABLE runs ADD COLUMN request_key TEXT")
        db.executescript(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_runs_request ON runs (request_key) "
            "WHERE request_key IS NOT NULL; "
            "CREATE INDEX IF NOT EXISTS ix_runs_status ON runs (status);"
        )

    def _write(self, run: Run) -> None:
        self._db.execute(
            "INSERT INTO runs (id, tenant_id, conversation_id, status, created_at, finished_at, "
            "data, request_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET "
            "status = excluded.status, finished_at = excluded.finished_at, data = excluded.data",
            (
                run.id,
                run.tenant_id,
                run.conversation_id,
                run.status.value,
                run.created_at.isoformat(),
                run.finished_at.isoformat() if run.finished_at else None,
                run.model_dump_json(),
                run.request_key,
            ),
        )

    def save(self, run: Run) -> None:
        self._write(run)
        if run.finished:
            self._live.pop(run.id, None)
        else:
            self._live[run.id] = run

    def update(self, run: Run) -> None:
        self.save(run)

    def get(self, run_id: str) -> Run | None:
        if run := self._live.get(run_id):
            return run
        row = self._db.query_one("SELECT data FROM runs WHERE id = ?", (run_id,))
        return _load(row) if row else None

    def list(self, *, tenant_id: str | None = None, limit: int | None = None) -> list[Run]:
        """Runs of ``tenant_id`` (``None``: runs without a tenant), most recent first."""
        rows = self._db.query(
            "SELECT id, data FROM runs WHERE tenant_id IS ? ORDER BY created_at DESC, id LIMIT ?",
            (tenant_id, -1 if limit is None else limit),
        )
        return [self._live.get(row["id"]) or _load(row) for row in rows]

    def find_request(self, request_key: str) -> Run | None:
        row = self._db.query_one("SELECT id FROM runs WHERE request_key = ?", (request_key,))
        return self.get(row["id"]) if row else None

    def waiting(self) -> Collection[Run]:
        rows = self._db.query(
            "SELECT id, data FROM runs WHERE status = ?", (RunStatus.WAITING.value,)
        )
        return [self._live.get(row["id"]) or _load(row) for row in rows]

    def claim(self, run: Run) -> bool:
        taken = self._db.execute(
            "UPDATE runs SET status = ? WHERE id = ? AND status = ?",
            (RunStatus.RUNNING.value, run.id, RunStatus.WAITING.value),
        )
        if taken != 1:
            return False
        run.go_on()
        self.save(run)
        return True

    def take_over(self, source: Run, run: Run) -> bool:
        with self._db.transaction():
            stored = self._db.query_one("SELECT data FROM runs WHERE id = ?", (source.id,))
            if stored is not None and _load(stored).resumed_by is not None:
                return False
            source.resumed_by = run.id
            self._write(source)
            self._write(run)
            self._db.execute(
                "UPDATE run_checkpoints SET run_id = ? WHERE run_id = ?", (run.id, source.id)
            )
        self._live[run.id] = run
        return True

    def save_checkpoint(self, run_id: str, task_id: str, checkpoint: TaskCheckpoint) -> None:
        self._db.execute(
            "INSERT INTO run_checkpoints (run_id, task_id, data) VALUES (?, ?, ?) "
            "ON CONFLICT (run_id, task_id) DO UPDATE SET data = excluded.data",
            (run_id, task_id, checkpoint.model_dump_json()),
        )

    def checkpoint(self, run_id: str, task_id: str) -> TaskCheckpoint | None:
        row = self._db.query_one(
            "SELECT data FROM run_checkpoints WHERE run_id = ? AND task_id = ?", (run_id, task_id)
        )
        return TaskCheckpoint.model_validate_json(row["data"]) if row else None

    def drop_checkpoint(self, run_id: str, task_id: str) -> None:
        self._db.execute(
            "DELETE FROM run_checkpoints WHERE run_id = ? AND task_id = ?", (run_id, task_id)
        )

    def forget_conversation(self, tenant_id: str, conversation_id: str) -> None:
        ended = sorted(status.value for status in FINISHED)
        marks = ", ".join("?" for _ in ended)
        self._db.execute(
            "DELETE FROM run_checkpoints WHERE run_id IN (SELECT id FROM runs "  # noqa: S608
            f"WHERE tenant_id = ? AND conversation_id = ? AND status IN ({marks}))",
            (tenant_id, conversation_id, *ended),
        )

    def recover(self) -> int:
        """Mark runs left active by a stopped server as failed. Returns how many.

        Runs that wait for a person are left as they are."""
        marks = ", ".join("?" for _ in _ACTIVE)
        rows = self._db.query(f"SELECT data FROM runs WHERE status IN ({marks})", _ACTIVE)  # noqa: S608
        for row in rows:
            run = _load(row)
            run.abort("interrupted: the server stopped before the run finished")
            self._write(run)
        if rows:
            logger.warning("runs interrupted by a restart marked failed count=%d", len(rows))
        return len(rows)


def _load(row: sqlite3.Row) -> Run:
    return Run.model_validate_json(row["data"])
