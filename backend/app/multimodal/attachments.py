"""Image attachments: sanitised images kept for a limited time (Phase 7.2a).

An attachment is an uploaded image, decoded and re-encoded by
:mod:`.images` (the original bytes are never kept), stored for
``ATTACHMENTS_RETENTION_DAYS`` (7 by default) and then deleted. Phase 7.2a
stores and serves attachments; Phase 7.2b lets runs give them to models.

Storage is split in two:

- :class:`AttachmentRegistry`: one row per attachment in the ``attachments``
  table (SQLite): tenant, display name, format, size, dimensions, SHA-256,
  who uploaded it, when, and when it expires. No image data.
- :class:`AttachmentFiles`: the sanitised image, one file per attachment at
  ``<ATTACHMENTS_DIR>/<tenant>/<id>``. The root is a private directory
  (``0700``, not a link, not shared); tenant directories are ``0700`` and
  files ``0600``. Every path is opened relative to the root's descriptor
  with ``O_NOFOLLOW``, so a link planted under the root is never followed.
  A file is written under a temporary name and renamed when complete.

Every read filters on the tenant: an attachment of another tenant, an
expired one and one that does not exist are the same ``404``. Expired
attachments disappear from reads at once and are deleted by the purge
(:meth:`AttachmentService.purge`), which also removes files whose row is
gone (an upload interrupted between the two writes, or a deletion whose
file removal failed) once they are older than an hour.

Phase 7.2b records which runs used an attachment (``attachment_uses``:
attachment, tenant, run, conversation, when). Deleting a conversation
deletes the attachments its runs used
(:meth:`AttachmentService.delete_for_conversation`). A use row goes with its
attachment (deleted, or expired and purged), so it is kept no longer than
the image. A conversation deleted while this service is not built
(``ATTACHMENTS_ENABLED`` off) leaves its uses behind: every startup removes
them, and the attachments only deleted conversations used, with
:mod:`.reconciliation` (which uses :meth:`AttachmentFiles.check_root`, never
:meth:`AttachmentFiles.prepare`).
"""

from __future__ import annotations

import asyncio
import builtins
import contextlib
import errno
import hashlib
import logging
import os
import re
import stat
import unicodedata
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, Field

from app.core.db import SQLiteDatabase
from app.core.tenancy import validate_tenant_id

from .errors import MediaError, MediaUnavailableError
from .images import ImageLimits, SanitizedImage, sanitize_image

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS attachments (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    filename TEXT,
    format TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_attachments_tenant ON attachments (tenant_id, created_at);
CREATE INDEX IF NOT EXISTS ix_attachments_expiry ON attachments (expires_at);
CREATE TABLE IF NOT EXISTS attachment_uses (
    attachment_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    conversation_id TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (attachment_id, run_id)
);
CREATE INDEX IF NOT EXISTS ix_attachment_uses_conversation
    ON attachment_uses (tenant_id, conversation_id);
"""

_ID = re.compile(r"^[0-9a-f]{32}$")
#: Rounds of :meth:`AttachmentService.delete_for_conversation` before it gives up.
_CONVERSATION_ROUNDS = 5
#: A file left without its row is removed once it is this old (seconds).
ORPHAN_GRACE_SECONDS = 3600.0
_MAX_FILENAME_CHARS = 255


def _now() -> datetime:
    return datetime.now(UTC)


def is_attachment_id(value: str) -> bool:
    return bool(_ID.fullmatch(value))


def display_name(filename: str | None) -> str | None:
    """The client's file name as shown back: the last path component, with
    control characters removed, at most 255 characters; ``None`` if empty."""
    if not filename:
        return None
    name = unicodedata.normalize("NFC", filename).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C").strip()
    return name[:_MAX_FILENAME_CHARS] or None


class AttachmentNotFoundError(MediaError):
    status_code = 404
    default_code = "attachment_not_found"


class AttachmentQuotaError(MediaError):
    """The tenant already keeps ``ATTACHMENTS_MAX_PER_TENANT`` attachments."""

    status_code = 409
    default_code = "attachment_quota_exceeded"


class AttachmentRecord(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    tenant_id: str
    kind: str = "image"
    #: The client's file name for display (see :func:`display_name`).
    filename: str | None = None
    format: str
    mime_type: str
    size_bytes: int
    width: int
    height: int
    #: SHA-256 of the stored (sanitised) image.
    sha256: str
    #: The principal that uploaded it (``key:<id>`` or ``shared-key``).
    created_by: str
    created_at: datetime = Field(default_factory=_now)
    expires_at: datetime


class AttachmentRegistry:
    """Attachment rows in SQLite. Reads take the current time and skip
    expired rows."""

    def __init__(self, db: SQLiteDatabase):
        self._db = db
        db.executescript(SCHEMA)

    def add(self, record: AttachmentRecord) -> None:
        validate_tenant_id(record.tenant_id)
        row = record.model_dump(mode="json")
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self._db.execute(
            f"INSERT INTO attachments ({columns}) VALUES ({marks})",  # noqa: S608 (fixed columns)
            list(row.values()),
        )

    def get(self, tenant_id: str, attachment_id: str, *, now: datetime) -> AttachmentRecord | None:
        row = self._db.query_one(
            "SELECT * FROM attachments WHERE tenant_id = ? AND id = ? AND expires_at > ?",
            (tenant_id, attachment_id, now.isoformat()),
        )
        return AttachmentRecord.model_validate(dict(row)) if row else None

    def list(self, tenant_id: str, *, now: datetime, limit: int) -> builtins.list[AttachmentRecord]:
        rows = self._db.query(
            "SELECT * FROM attachments WHERE tenant_id = ? AND expires_at > ? "
            "ORDER BY created_at DESC, id LIMIT ?",
            (tenant_id, now.isoformat(), limit),
        )
        return [AttachmentRecord.model_validate(dict(row)) for row in rows]

    def count(self, tenant_id: str, *, now: datetime) -> int:
        row = self._db.query_one(
            "SELECT COUNT(*) AS n FROM attachments WHERE tenant_id = ? AND expires_at > ?",
            (tenant_id, now.isoformat()),
        )
        return int(row["n"]) if row else 0

    def delete(self, tenant_id: str, attachment_id: str) -> bool:
        """Delete the row and the runs' uses of it."""
        with self._db.transaction():
            self._db.execute(
                "DELETE FROM attachment_uses WHERE tenant_id = ? AND attachment_id = ?",
                (tenant_id, attachment_id),
            )
            deleted = self._db.execute(
                "DELETE FROM attachments WHERE tenant_id = ? AND id = ?",
                (tenant_id, attachment_id),
            )
        return deleted > 0

    def record_uses(
        self,
        tenant_id: str,
        attachment_ids: builtins.list[str],
        *,
        run_id: str,
        conversation_id: str | None,
        now: datetime,
    ) -> None:
        with self._db.transaction():
            for attachment_id in attachment_ids:
                self._db.execute(
                    "INSERT OR IGNORE INTO attachment_uses "
                    "(attachment_id, tenant_id, run_id, conversation_id, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (attachment_id, tenant_id, run_id, conversation_id, now.isoformat()),
                )

    def used_in_conversation(self, tenant_id: str, conversation_id: str) -> builtins.list[str]:
        rows = self._db.query(
            "SELECT DISTINCT attachment_id FROM attachment_uses "
            "WHERE tenant_id = ? AND conversation_id = ? ORDER BY attachment_id",
            (tenant_id, conversation_id),
        )
        return [row["attachment_id"] for row in rows]

    def forget_use(self, tenant_id: str, conversation_id: str, attachment_id: str) -> int:
        """Remove a conversation's uses of one attachment (whose row is gone)."""
        return self._db.execute(
            "DELETE FROM attachment_uses "
            "WHERE tenant_id = ? AND conversation_id = ? AND attachment_id = ?",
            (tenant_id, conversation_id, attachment_id),
        )

    def exists(self, tenant_id: str, attachment_id: str) -> bool:
        """Whether a row exists, expired or not."""
        row = self._db.query_one(
            "SELECT 1 FROM attachments WHERE tenant_id = ? AND id = ?", (tenant_id, attachment_id)
        )
        return row is not None

    def expired(self, *, now: datetime, limit: int = 1000) -> builtins.list[tuple[str, str]]:
        rows = self._db.query(
            "SELECT tenant_id, id FROM attachments WHERE expires_at <= ? LIMIT ?",
            (now.isoformat(), limit),
        )
        return [(row["tenant_id"], row["id"]) for row in rows]


_DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


class AttachmentFiles:
    """Sanitised images on the local file system (see the module docstring)."""

    def __init__(self, root: str | Path):
        root = Path(root)
        if not root.is_absolute():
            raise ValueError("ATTACHMENTS_DIR must be an absolute path")
        self.root = root

    def prepare(self) -> None:
        """Create the root if needed and check it. Raises ``ValueError`` for
        a root that must not be used."""
        if self.root.is_symlink():
            raise ValueError(f"ATTACHMENTS_DIR must not be a symbolic link: {self.root}")
        if self.root.exists() and not self.root.is_dir():
            raise ValueError(f"ATTACHMENTS_DIR is not a directory: {self.root}")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self._check(self.root.lstat())
        if stat.S_IMODE(info.st_mode) & 0o077:
            self.root.chmod(0o700)

    def check_root(self) -> bool:
        """Check the root without creating or changing it (for cleanup while
        ``ATTACHMENTS_ENABLED`` is off). ``False`` if it does not exist, so
        holds no file; ``ValueError`` for a root that must not be used, with
        the rules of :meth:`prepare`."""
        try:
            info = self.root.lstat()
        except FileNotFoundError:
            return False
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(f"ATTACHMENTS_DIR must not be a symbolic link: {self.root}")
        self._check(info)
        return True

    def _check(self, info: os.stat_result) -> os.stat_result:
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"ATTACHMENTS_DIR is not a directory: {self.root}")
        if info.st_mode & (stat.S_IWOTH | stat.S_ISVTX):
            raise ValueError(
                f"ATTACHMENTS_DIR must be a directory of its own, not a shared one: {self.root}"
            )
        return info

    @contextlib.contextmanager
    def _dir(self, tenant_id: str, *, create: bool) -> Iterator[int]:
        validate_tenant_id(tenant_id)
        root = os.open(self.root, _DIR_FLAGS)
        try:
            if create:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(tenant_id, 0o700, dir_fd=root)
            tenant = os.open(tenant_id, _DIR_FLAGS, dir_fd=root)
        finally:
            os.close(root)
        try:
            yield tenant
        finally:
            os.close(tenant)

    @staticmethod
    def _check_id(attachment_id: str) -> None:
        if not is_attachment_id(attachment_id):
            raise ValueError("invalid attachment id")

    def write(self, tenant_id: str, attachment_id: str, data: bytes) -> None:
        self._check_id(attachment_id)
        partial = f".{attachment_id}.{uuid.uuid4().hex[:8]}.part"
        with self._dir(tenant_id, create=True) as tenant:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW
            fd = os.open(partial, flags, 0o600, dir_fd=tenant)
            try:
                with os.fdopen(fd, "wb") as out:
                    out.write(data)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(partial, attachment_id, src_dir_fd=tenant, dst_dir_fd=tenant)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(partial, dir_fd=tenant)
                raise

    def read(self, tenant_id: str, attachment_id: str) -> bytes:
        self._check_id(attachment_id)
        with self._dir(tenant_id, create=False) as tenant:
            fd = os.open(attachment_id, os.O_RDONLY | _NOFOLLOW, dir_fd=tenant)
            with os.fdopen(fd, "rb") as source:
                return source.read()

    def delete(self, tenant_id: str, attachment_id: str) -> bool:
        self._check_id(attachment_id)
        try:
            with self._dir(tenant_id, create=False) as tenant:
                os.unlink(attachment_id, dir_fd=tenant)
        except FileNotFoundError:
            return False
        return True

    def entries(self) -> Iterator[tuple[str, str, float]]:
        """``(tenant, name, mtime)`` of every regular file under the root's
        tenant directories (links and other entries are skipped)."""
        with os.scandir(self.root) as tenants:
            for tenant in tenants:
                if not tenant.is_dir(follow_symlinks=False):
                    continue
                with os.scandir(tenant.path) as files:
                    for entry in files:
                        if entry.is_file(follow_symlinks=False):
                            mtime = entry.stat(follow_symlinks=False).st_mtime
                            yield tenant.name, entry.name, mtime

    def remove_name(self, tenant_id: str, name: str) -> None:
        """Remove one entry found by :meth:`entries` (a file or a leftover
        partial write)."""
        if "/" in name or name in (".", ".."):
            raise ValueError("invalid entry name")
        with self._dir(tenant_id, create=False) as tenant, contextlib.suppress(FileNotFoundError):
            os.unlink(name, dir_fd=tenant)


class AttachmentService:
    def __init__(
        self,
        registry: AttachmentRegistry,
        files: AttachmentFiles,
        *,
        limits: ImageLimits,
        retention: timedelta,
        max_per_tenant: int,
        clock: Callable[[], datetime] = _now,
        on_purge: Callable[[int], None] | None = None,
    ):
        if retention <= timedelta(0):
            raise ValueError("retention must be positive")
        if max_per_tenant < 1:
            raise ValueError("max_per_tenant must be at least 1")
        self.registry = registry
        self.files = files
        self.limits = limits
        self.retention = retention
        self.max_per_tenant = max_per_tenant
        self._clock = clock
        #: Told how many attachments and stray files a purge removed.
        self.on_purge = on_purge

    def now(self) -> datetime:
        return self._clock()

    async def upload(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        data: bytes,
        filename: str | None,
        content_type: str | None,
    ) -> tuple[AttachmentRecord, SanitizedImage]:
        if self.registry.count(tenant_id, now=self.now()) >= self.max_per_tenant:
            raise AttachmentQuotaError(
                f"this tenant already keeps {self.max_per_tenant} attachments: "
                "delete some or wait for them to expire"
            )
        image = await asyncio.to_thread(
            sanitize_image, data, self.limits, content_type=content_type, filename=filename
        )
        created = self.now()
        record = AttachmentRecord(
            tenant_id=tenant_id,
            filename=display_name(filename),
            format=image.format,
            mime_type=image.mime_type,
            size_bytes=len(image.data),
            width=image.width,
            height=image.height,
            sha256=hashlib.sha256(image.data).hexdigest(),
            created_by=principal_id,
            created_at=created,
            expires_at=created + self.retention,
        )
        try:
            await asyncio.to_thread(self.files.write, tenant_id, record.id, image.data)
        except OSError as exc:
            logger.error("attachment could not be stored error=%s", _errno_name(exc))
            raise MediaUnavailableError(
                "attachment storage is unavailable", code="attachment_storage_unavailable"
            ) from None
        try:
            self.registry.add(record)
        except BaseException:
            with contextlib.suppress(OSError):
                self.files.delete(tenant_id, record.id)
            raise
        return record, image

    def get(self, tenant_id: str, attachment_id: str) -> AttachmentRecord:
        record = None
        if is_attachment_id(attachment_id):
            record = self.registry.get(tenant_id, attachment_id, now=self.now())
        if record is None:
            raise AttachmentNotFoundError("attachment not found")
        return record

    def list(self, tenant_id: str, *, limit: int = 50) -> builtins.list[AttachmentRecord]:
        return self.registry.list(tenant_id, now=self.now(), limit=limit)

    async def read(self, tenant_id: str, attachment_id: str) -> tuple[AttachmentRecord, bytes]:
        record = self.get(tenant_id, attachment_id)
        try:
            data = await asyncio.to_thread(self.files.read, tenant_id, attachment_id)
        except FileNotFoundError:
            logger.error("attachment file is missing attachment=%s", attachment_id)
            raise AttachmentNotFoundError("attachment not found") from None
        except OSError as exc:
            logger.error("attachment could not be read error=%s", _errno_name(exc))
            raise MediaUnavailableError(
                "attachment storage is unavailable", code="attachment_storage_unavailable"
            ) from None
        return record, data

    async def delete(self, tenant_id: str, attachment_id: str) -> AttachmentRecord:
        """Delete an attachment now: its row first (so it is gone for every
        reader), then its file. A file that cannot be removed now is removed
        by the next purge."""
        record = self.get(tenant_id, attachment_id)
        self.registry.delete(tenant_id, attachment_id)
        try:
            await asyncio.to_thread(self.files.delete, tenant_id, attachment_id)
        except OSError as exc:
            logger.error(
                "attachment file removal failed, the purge will retry error=%s",
                _errno_name(exc),
            )
        return record

    def record_use(
        self,
        tenant_id: str,
        attachment_ids: builtins.list[str],
        *,
        run_id: str,
        conversation_id: str | None,
    ) -> None:
        """Record that a run (of a conversation, if any) was given these attachments."""
        self.registry.record_uses(
            tenant_id,
            attachment_ids,
            run_id=run_id,
            conversation_id=conversation_id,
            now=self.now(),
        )

    async def delete_for_conversation(
        self,
        tenant_id: str,
        conversation_id: str,
        *,
        on_deleted: Callable[[str], None] | None = None,
    ) -> builtins.list[str]:
        """Delete the attachments the runs of a conversation used, rows then
        files, like :meth:`delete`, calling ``on_deleted`` with each id as
        its row goes (so a failure part way still reports those deleted).
        Returns the ids deleted now (those already deleted are not counted).
        A database error is raised; a file that cannot be removed is left to
        the purge.

        Uses recorded meanwhile (a run of the conversation admitted while a
        file was being removed) are deleted too: it returns only once the
        conversation has no use left, checked with no await before the
        return, so a caller that deletes the conversation right after leaves
        no attachment behind. After a few rounds it gives up (raises)."""
        deleted: builtins.list[str] = []
        for _ in range(_CONVERSATION_ROUNDS):
            used = self.registry.used_in_conversation(tenant_id, conversation_id)
            if not used:
                return deleted
            for attachment_id in used:
                if not self.registry.delete(tenant_id, attachment_id):
                    # No row (already gone): drop the stale use.
                    self.registry.forget_use(tenant_id, conversation_id, attachment_id)
                    continue
                deleted.append(attachment_id)
                if on_deleted is not None:
                    on_deleted(attachment_id)
                try:
                    await asyncio.to_thread(self.files.delete, tenant_id, attachment_id)
                except OSError as exc:
                    logger.error(
                        "attachment file removal failed, the purge will retry error=%s",
                        _errno_name(exc),
                    )
        raise RuntimeError("attachments kept being added to the conversation while deleting it")

    def purge(self) -> int:
        """Delete expired attachments and stray files. Returns how many
        attachments and files were removed. Never raises for one entry."""
        now = self.now()
        removed = 0
        while batch := self.registry.expired(now=now):
            for tenant_id, attachment_id in batch:
                self.registry.delete(tenant_id, attachment_id)
                try:
                    self.files.delete(tenant_id, attachment_id)
                except (OSError, ValueError) as exc:
                    logger.error("expired attachment file removal failed error=%s", _name(exc))
                removed += 1
        removed += self._remove_strays(now.timestamp())
        if removed and self.on_purge is not None:
            self.on_purge(removed)
        return removed

    def _remove_strays(self, now: float) -> int:
        removed = 0
        try:
            entries = list(self.files.entries())
        except FileNotFoundError:
            return 0
        for tenant_id, name, mtime in entries:
            if now - mtime < ORPHAN_GRACE_SECONDS:
                continue
            try:
                if is_attachment_id(name) and self.registry.exists(tenant_id, name):
                    continue
                self.files.remove_name(tenant_id, name)
                removed += 1
            except (OSError, ValueError) as exc:
                logger.error("stray attachment file removal failed error=%s", _name(exc))
        return removed


def _name(exc: BaseException) -> str:
    return type(exc).__name__


def _errno_name(exc: OSError) -> str:
    code = errno.errorcode.get(exc.errno or 0)
    return f"{type(exc).__name__}({code})" if code else type(exc).__name__
