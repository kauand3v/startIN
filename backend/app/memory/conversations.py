"""Conversation memory, in SQLite.

A conversation belongs to one tenant and holds its messages in order: the
objective of each completed run (``user``) and its result (``assistant``),
with the result's citations. A new run in the conversation receives the most
recent messages as context, within a message count and a character budget,
so the planner and agents can resolve follow-ups such as "and the deadline?".

Every method takes the tenant and filters on it: another tenant's
conversation behaves exactly like one that does not exist.

Images (image run containment): the table ``conversation_image_runs`` names
the runs of a conversation that were given images (``attached``), written by
:meth:`ConversationStore.mark_images` before such a run can start, and the
runs recorded after one of them (``inherited``), whose text may derive from
the images. A conversation with an ``attached`` run has *image history*
(:meth:`ConversationStore.has_image_history`): its later runs keep the
restrictions of runs with images. The mark holds no image and does not
depend on the attachments, so it outlives them; it goes only with the
conversation, whose deletion removes its messages too. Conversations of
databases from before the table existed are marked when the store is built.
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter

from app.agents.base import HistoryMessage, ImageContext
from app.core.db import SQLiteDatabase
from app.core.tenancy import validate_tenant_id
from app.knowledge.citations import Citation, strip_markers

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_conversations_tenant ON conversations (tenant_id, updated_at);
CREATE TABLE IF NOT EXISTS conversation_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    tenant_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    run_id TEXT,
    citations TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_conversation_messages
    ON conversation_messages (conversation_id, id);
CREATE TABLE IF NOT EXISTS conversation_image_runs (
    conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    tenant_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    context TEXT NOT NULL CHECK (context IN ('attached', 'inherited')),
    created_at TEXT NOT NULL,
    PRIMARY KEY (conversation_id, run_id)
);
"""

# Runs with images recorded before conversation_image_runs existed (or by an
# earlier version of the backend, after a rollback). A run whose record cannot
# be read counts as one with images.
_MARK_EARLIER_IMAGE_RUNS = """
INSERT OR IGNORE INTO conversation_image_runs
    (conversation_id, tenant_id, run_id, context, created_at)
SELECT conversations.id, conversations.tenant_id, runs.id, 'attached', runs.created_at
FROM runs JOIN conversations
    ON conversations.id = runs.conversation_id AND conversations.tenant_id = runs.tenant_id
WHERE CASE WHEN json_valid(runs.data)
    THEN coalesce(json_array_length(runs.data, '$.attachments'), 0) > 0 ELSE 1 END
"""
# Their conversations' messages recorded since then.
_MARK_EARLIER_FOLLOWING_RUNS = """
INSERT OR IGNORE INTO conversation_image_runs
    (conversation_id, tenant_id, run_id, context, created_at)
SELECT messages.conversation_id, messages.tenant_id, messages.run_id, 'inherited',
    messages.created_at
FROM conversation_messages AS messages JOIN conversation_image_runs AS images
    ON images.conversation_id = messages.conversation_id AND images.context = 'attached'
WHERE messages.run_id IS NOT NULL AND messages.created_at >= images.created_at
"""

_HAS_IMAGE_HISTORY = (
    "EXISTS (SELECT 1 FROM conversation_image_runs AS images "
    "WHERE images.conversation_id = conversations.id AND images.context = 'attached') "
    "AS has_image_history"
)

_CITATIONS = TypeAdapter(list[Citation])


def _now() -> datetime:
    return datetime.now(UTC)


class MemorySettings(BaseModel):
    """How much of a conversation a run receives.

    ``MEMORY_HISTORY_MESSAGES``: most recent messages (``0`` turns history off);
    ``MEMORY_HISTORY_MAX_CHARS``: character budget for them, newest kept first.
    """

    history_messages: int = Field(default=10, ge=0, le=100)
    history_max_chars: int = Field(default=12_000, ge=500)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> MemorySettings:
        env = os.environ if env is None else env
        keys = {
            "history_messages": "MEMORY_HISTORY_MESSAGES",
            "history_max_chars": "MEMORY_HISTORY_MAX_CHARS",
        }
        values = {
            field: value for field, key in keys.items() if (value := env.get(key, "").strip())
        }
        return cls.model_validate(values)


class Conversation(BaseModel):
    id: str
    tenant_id: str
    created_at: datetime
    updated_at: datetime
    has_image_history: bool = Field(
        default=False,
        description="Whether one of its runs was given images: its later runs may receive "
        "text derived from them, and keep the restrictions of runs with images.",
    )


class ConversationMessage(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    run_id: str | None = None
    citations: list[Citation] = Field(default_factory=list)
    created_at: datetime
    image_context: ImageContext | None = Field(
        default=None,
        description="attached: its run was given images. inherited: its run was given none, "
        "but it was recorded after another run of the conversation was. Null: neither.",
    )


def _message(row: sqlite3.Row) -> ConversationMessage:
    data = dict(row)
    data["citations"] = _CITATIONS.validate_json(data["citations"])
    return ConversationMessage.model_validate(data)


def _history_message(message: ConversationMessage, content: str) -> HistoryMessage:
    return HistoryMessage(role=message.role, content=content, image_context=message.image_context)


class ConversationStore:
    def __init__(self, db: SQLiteDatabase, settings: MemorySettings | None = None):
        self._db = db
        self.settings = settings or MemorySettings()
        db.executescript(SCHEMA)
        self._mark_earlier_image_runs()

    def _mark_earlier_image_runs(self) -> None:
        """Mark the conversations that had runs with images before the mark
        existed. Safe to repeat: only what is missing is added."""
        runs = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'runs'"
        if self._db.query_one(runs) is None:
            return
        with self._db.transaction():
            self._db.execute(_MARK_EARLIER_IMAGE_RUNS)
            self._db.execute(_MARK_EARLIER_FOLLOWING_RUNS)

    def create(self, tenant_id: str) -> Conversation:
        validate_tenant_id(tenant_id)
        now = _now()
        conversation = Conversation(
            id=uuid.uuid4().hex, tenant_id=tenant_id, created_at=now, updated_at=now
        )
        self._db.execute(
            "INSERT INTO conversations (id, tenant_id, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (conversation.id, tenant_id, now.isoformat(), now.isoformat()),
        )
        return conversation

    def get(self, tenant_id: str, conversation_id: str) -> Conversation | None:
        row = self._db.query_one(
            f"SELECT *, {_HAS_IMAGE_HISTORY} FROM conversations "  # noqa: S608
            "WHERE tenant_id = ? AND id = ?",
            (tenant_id, conversation_id),
        )
        return Conversation.model_validate(dict(row)) if row else None

    def exists(self, tenant_id: str, conversation_id: str) -> bool:
        return self.get(tenant_id, conversation_id) is not None

    def list(self, tenant_id: str, *, limit: int = 50) -> list[Conversation]:
        rows = self._db.query(
            f"SELECT *, {_HAS_IMAGE_HISTORY} FROM conversations "  # noqa: S608
            "WHERE tenant_id = ? ORDER BY updated_at DESC, id LIMIT ?",
            (tenant_id, limit),
        )
        return [Conversation.model_validate(dict(row)) for row in rows]

    def messages(
        self, tenant_id: str, conversation_id: str, *, limit: int | None = None
    ) -> list[ConversationMessage]:
        """Messages of the conversation, oldest first (the last ``limit`` if given)."""
        rows = self._db.query(
            "SELECT messages.id, messages.role, messages.content, messages.run_id, "
            "messages.citations, messages.created_at, images.context AS image_context "
            "FROM conversation_messages AS messages LEFT JOIN conversation_image_runs AS images "
            "ON images.conversation_id = messages.conversation_id "
            "AND images.run_id = messages.run_id "
            "WHERE messages.tenant_id = ? AND messages.conversation_id = ? "
            "ORDER BY messages.id DESC LIMIT ?",
            (tenant_id, conversation_id, -1 if limit is None else limit),
        )
        return [_message(row) for row in reversed(rows)]

    def delete(self, tenant_id: str, conversation_id: str) -> bool:
        """Delete the conversation, all its messages and its image mark."""
        with self._db.transaction():
            self._db.execute(
                "DELETE FROM conversation_messages WHERE tenant_id = ? AND conversation_id = ?",
                (tenant_id, conversation_id),
            )
            deleted = self._db.execute(
                "DELETE FROM conversations WHERE tenant_id = ? AND id = ?",
                (tenant_id, conversation_id),
            )
        return deleted > 0

    def mark_images(self, tenant_id: str, conversation_id: str, *, run_id: str) -> bool:
        """Record that run ``run_id`` of the conversation is given images.

        Called before the run can start, so no text derived from the images
        can reach the conversation unmarked. ``False``: ``tenant_id`` has no
        such conversation. Raises when the mark cannot be written: the run
        must then not start.
        """
        with self._db.transaction():
            if not self.exists(tenant_id, conversation_id):
                return False
            self._db.execute(
                "INSERT INTO conversation_image_runs "
                "(conversation_id, tenant_id, run_id, context, created_at) "
                "VALUES (?, ?, ?, 'attached', ?) "
                "ON CONFLICT (conversation_id, run_id) DO UPDATE SET context = 'attached'",
                (conversation_id, tenant_id, run_id, _now().isoformat()),
            )
        return True

    def has_image_history(
        self, tenant_id: str, conversation_id: str, *, exclude_run: str | None = None
    ) -> bool:
        """Whether a run of the conversation, other than ``exclude_run``, was
        given images (also when it failed, or its images were deleted since)."""
        row = self._db.query_one(
            "SELECT 1 FROM conversation_image_runs WHERE tenant_id = ? AND conversation_id = ? "
            "AND context = 'attached' AND run_id IS NOT ? LIMIT 1",
            (tenant_id, conversation_id, exclude_run),
        )
        return row is not None

    def record_turn(
        self,
        tenant_id: str,
        conversation_id: str,
        *,
        run_id: str,
        objective: str,
        output: str,
        citations: list[Citation],
    ) -> None:
        """Append a completed run's objective and result, marked when a run of
        the conversation was given images.

        Does nothing if the conversation was deleted while the run was going.
        """
        now = _now().isoformat()
        with self._db.transaction():
            updated = self._db.execute(
                "UPDATE conversations SET updated_at = ? WHERE tenant_id = ? AND id = ?",
                (now, tenant_id, conversation_id),
            )
            if not updated:
                return
            self._db.execute(
                "INSERT OR IGNORE INTO conversation_image_runs "
                "(conversation_id, tenant_id, run_id, context, created_at) "
                "SELECT conversation_id, tenant_id, ?, 'inherited', ? "
                "FROM conversation_image_runs "
                "WHERE tenant_id = ? AND conversation_id = ? AND context = 'attached' LIMIT 1",
                (run_id, now, tenant_id, conversation_id),
            )
            insert = (
                "INSERT INTO conversation_messages "
                "(conversation_id, tenant_id, role, content, run_id, citations, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)"
            )
            self._db.execute(
                insert, (conversation_id, tenant_id, "user", objective, run_id, "[]", now)
            )
            cited = json.dumps([c.model_dump(mode="json") for c in citations])
            self._db.execute(
                insert, (conversation_id, tenant_id, "assistant", output, run_id, cited, now)
            )

    def history(self, tenant_id: str, conversation_id: str) -> list[HistoryMessage]:
        """The latest messages for a new run's prompt, oldest first.

        Citation labels are removed: they refer to an earlier run's passages
        and would be confused with the new run's labels.
        """
        if self.settings.history_messages == 0:
            return []
        recent = self.messages(tenant_id, conversation_id, limit=self.settings.history_messages)
        budget = self.settings.history_max_chars
        kept: list[HistoryMessage] = []
        for message in reversed(recent):
            content = strip_markers(message.content).strip()
            if len(content) > budget:
                if not kept:  # always keep part of the newest message
                    kept.append(_history_message(message, content[-budget:]))
                break
            budget -= len(content)
            kept.append(_history_message(message, content))
        return list(reversed(kept))
