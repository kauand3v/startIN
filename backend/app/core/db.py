"""SQLite persistence, the initial persistence layer named in the KoreAI spec.

Used by the document registry (:mod:`app.knowledge.documents`) and by
conversation and task memory (:mod:`app.memory`). Each store creates its own
tables with ``CREATE TABLE IF NOT EXISTS`` when it is built.

Queries are short single-row reads and writes, so they run on the calling
thread behind a lock instead of a thread pool. A deployment that outgrows one
SQLite file moves to PostgreSQL, which is planned and not implemented.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

Params = Sequence[Any]


class SQLiteDatabase:
    def __init__(self, path: str | Path):
        """Open (and create if needed) the database at ``path``.

        ``":memory:"`` gives a private in-memory database, for tests.
        """
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        # Autocommit mode; transaction() opens explicit transactions.
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA busy_timeout = 5000")
            if self.path != ":memory:":
                self._conn.execute("PRAGMA journal_mode = WAL")
                self._conn.execute("PRAGMA synchronous = NORMAL")

    def executescript(self, script: str) -> None:
        with self._lock:
            self._conn.executescript(script)

    def execute(self, sql: str, params: Params = ()) -> int:
        """Run one statement and return the number of rows it changed."""
        with self._lock:
            return self._conn.execute(sql, params).rowcount

    def query(self, sql: str, params: Params = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def query_one(self, sql: str, params: Params = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    @contextmanager
    def transaction(self, *, durable: bool = False) -> Iterator[None]:
        """Run the statements of the ``with`` block atomically.

        Inside another transaction the block joins it: it is committed, or
        undone, with the outer one.

        What is committed survives a crash of the process. A power loss or a
        crash of the operating system can undo the last commits, because
        ``synchronous = NORMAL`` does not wait for the disk; with ``durable``
        this commit does wait (``FULL``), which also writes every earlier
        commit and costs an fsync.
        """
        with self._lock:
            if self._conn.in_transaction:
                yield
                return
            if durable:
                # Has no effect once a transaction is open.
                self._conn.execute("PRAGMA synchronous = FULL")
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                try:
                    yield
                    self._conn.execute("COMMIT")
                except BaseException:
                    if self._conn.in_transaction:
                        self._conn.execute("ROLLBACK")
                    raise
            finally:
                if durable:
                    self._conn.execute("PRAGMA synchronous = NORMAL")

    def close(self) -> None:
        with self._lock:
            self._conn.close()
