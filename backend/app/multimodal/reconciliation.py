"""Attachments of deleted conversations, reconciled at startup (and every
hour while the attachment service is not built).

Deleting a conversation deletes the attachments its runs used, but only
when the attachment service is built (``ATTACHMENTS_ENABLED``, see
:mod:`app.api.routes.conversations`). A conversation deleted while that flag
(or ``MULTIMODAL_ENABLED``) is off leaves behind its ``attachment_uses`` rows
and the attachments, rows and files, that only it used. The purge does not
remove them: it deletes expired attachments and stray files only.

:func:`reconcile_deleted_conversations` removes them. The database is the
source of truth:

- A use is **stale** when it names a conversation and no conversation *of
  the use's tenant* has that id. A conversation of another tenant with the
  same id is not a valid reference.
- An attachment with a stale use is **deleted** (its file, then its row and
  every use of it) unless a use of the same tenant names a conversation that
  still exists: then it is **kept**, and only its stale uses are removed.
- Attachments no conversation used (uploads never given to a run, or given
  only to runs without a conversation) are never touched, and nothing here
  reads or changes ``expires_at``: expiry stays the purge's job.

Each attachment is decided in a write transaction (``BEGIN IMMEDIATE``):
its uses are read again inside it, so a use recorded meanwhile by an
existing conversation keeps it. Its file is then removed, outside any
transaction (no database lock is held for file I/O), and its rows in a
second transaction. Nothing can give it a new use in between: at startup no
request is served yet, and the hourly rounds run only while the attachment
service is not built, when no run can be given attachments. If the file
cannot be removed the rows stay, so nothing is lost track of, and the next
startup (or maintenance round) tries again. If the database fails after the
file went, the rows stay without a file, and the next one deletes them (a
missing file counts as removed).

Files are removed only through :class:`.AttachmentFiles`: ``<root>/<tenant>/
<32 hex>``, opened relative to the root's descriptor without following
links. The root is checked first, without creating or changing it: a root
that must not be used (a link, not a directory, a shared directory) stops
the reconciliation and keeps every row for a later round. A root that does
not exist holds no file, so only rows are removed.

It runs at startup (:func:`reconcile_at_startup`, called by
:func:`app.main.default_services`) before the backend accepts requests,
whatever ``MULTIMODAL_ENABLED``, ``ATTACHMENTS_ENABLED`` and
``MEMORY_ENABLED`` say, and, while the attachment service is not built (a
conversation deleted then keeps its attachments), every hour with the purge
of expired attachments (:class:`.maintenance.AttachmentMaintenance`). With
the service built, deleting a conversation deletes its attachments at once,
so startup is enough. It builds no attachment service, so it enables no
route, upload or read, and it creates no table and no directory. Each
attachment deleted is audited as ``attachment.deleted`` (actor ``system``,
``reason: conversation_reconciled``), and a round that changed or failed
something as ``attachment.reconciled`` (counts only). It never logs or
audits image data or file names.
"""

from __future__ import annotations

import errno
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from app.core.db import SQLiteDatabase
from app.security.audit import AuditLog, AuditOutcome

from .attachments import AttachmentFiles
from .runtime import SYSTEM_ACTOR

logger = logging.getLogger(__name__)

#: Candidate attachments read per query.
BATCH_SIZE = 500

_TABLES = frozenset({"attachments", "attachment_uses", "conversations"})
# A use of attachment_uses that names a conversation its tenant does not have.
_STALE = (
    "attachment_uses.conversation_id IS NOT NULL AND NOT EXISTS ("
    "SELECT 1 FROM conversations WHERE conversations.id = attachment_uses.conversation_id "
    "AND conversations.tenant_id = attachment_uses.tenant_id)"
)
# A use that names a conversation its tenant still has.
_LIVE = (
    "EXISTS (SELECT 1 FROM conversations "
    "WHERE conversations.id = attachment_uses.conversation_id "
    "AND conversations.tenant_id = attachment_uses.tenant_id)"
)


@dataclass
class ReconciliationReport:
    """What one reconciliation did."""

    #: ``(tenant, attachment id)`` of each attachment deleted.
    deleted: list[tuple[str, str]] = field(default_factory=list)
    #: Attachments kept because an existing conversation still uses them.
    kept: int = 0
    #: Use rows removed: the stale uses of kept attachments, and every use
    #: of deleted ones.
    uses_removed: int = 0
    #: Attachments left for the next startup or maintenance round (their file
    #: could not be removed).
    failed: int = 0
    #: Why nothing was attempted (``"unsafe_root"``), if so.
    skipped: str | None = None

    @property
    def changed(self) -> bool:
        return bool(self.deleted or self.kept or self.uses_removed)


def reconcile_deleted_conversations(
    db: SQLiteDatabase,
    files: AttachmentFiles,
    *,
    audit: AuditLog | None = None,
    batch_size: int = BATCH_SIZE,
) -> ReconciliationReport:
    """Remove the stale uses, and the attachments only deleted conversations
    used (see the module docstring). Idempotent: a second call finds nothing.
    A file that cannot be removed is counted in ``failed`` and its rows are
    kept; a database error is raised (what was committed stays done)."""
    report = ReconciliationReport()
    if not _candidates(db, after=("", ""), limit=1):
        return report
    try:
        root_exists = files.check_root()
    except ValueError as exc:
        logger.error(
            "attachments of deleted conversations were not removed, the attachment "
            "directory must not be used (retried at the next startup or maintenance "
            "round): %s",
            exc,
        )
        report.skipped = "unsafe_root"
        _record_summary(audit, report)
        return report
    if not root_exists:
        logger.warning(
            "the attachment directory does not exist: removing only the database "
            "records of attachments of deleted conversations"
        )
    after = ("", "")
    while batch := _candidates(db, after=after, limit=batch_size):
        for tenant_id, attachment_id in batch:
            _reconcile_one(db, files, audit, report, tenant_id, attachment_id)
        after = batch[-1]
    _record_summary(audit, report)
    if report.changed or report.failed:
        logger.info(
            "attachments of deleted conversations reconciled deleted=%d kept=%d "
            "uses_removed=%d failed=%d",
            len(report.deleted),
            report.kept,
            report.uses_removed,
            report.failed,
        )
    return report


def reconcile_at_startup(
    db: SQLiteDatabase,
    *,
    attachments_dir: str | Path,
    files: AttachmentFiles | None = None,
    audit: AuditLog | None = None,
) -> ReconciliationReport | None:
    """Run :func:`reconcile_deleted_conversations` for the backend's startup
    (and for :class:`.maintenance.AttachmentMaintenance`'s rounds).

    ``files`` is the attachment service's (``ATTACHMENTS_ENABLED`` on);
    otherwise one is made for ``attachments_dir`` only if there is something
    to reconcile, and never prepared (no directory is created). Never raises:
    a failure is logged and audited, returns ``None``, and the backend starts
    (the next startup or maintenance round tries again)."""
    try:
        if not _candidates(db, after=("", ""), limit=1):
            return ReconciliationReport()
        if files is None:
            files = AttachmentFiles(attachments_dir)
        return reconcile_deleted_conversations(db, files, audit=audit)
    except Exception as exc:
        logger.error(
            "attachments of deleted conversations could not be reconciled, retried at "
            "the next startup or maintenance round error=%s",
            _error_name(exc),
        )
        if audit is not None:
            audit.record(
                "attachment.reconciled",
                actor=SYSTEM_ACTOR,
                outcome=AuditOutcome.FAILURE,
                details={"error": type(exc).__name__},
            )
        return None


def attachments_dir_from_env(
    default: str | Path, env: Mapping[str, str] | None = None
) -> str | Path:
    """``ATTACHMENTS_DIR`` as :class:`.MultimodalSettings` reads it, else ``default``
    (for startup while ``MULTIMODAL_ENABLED`` is off, without validating the
    other multimodal settings)."""
    env = os.environ if env is None else env
    return env.get("ATTACHMENTS_DIR", "").strip() or default


def _tables_present(db: SQLiteDatabase) -> bool:
    rows = db.query(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN (?, ?, ?)",
        tuple(sorted(_TABLES)),
    )
    return {row["name"] for row in rows} == _TABLES


def _candidates(db: SQLiteDatabase, *, after: tuple[str, str], limit: int) -> list[tuple[str, str]]:
    """``(tenant, attachment)`` pairs with a stale use, in order, after ``after``.
    None when the tables do not exist (attachments or memory never enabled)."""
    if not _tables_present(db):
        return []
    rows = db.query(
        "SELECT DISTINCT tenant_id, attachment_id FROM attachment_uses "  # noqa: S608 (fixed SQL)
        f"WHERE {_STALE} AND (tenant_id, attachment_id) > (?, ?) "
        "ORDER BY tenant_id, attachment_id LIMIT ?",
        (*after, limit),
    )
    return [(row["tenant_id"], row["attachment_id"]) for row in rows]


def _reconcile_one(
    db: SQLiteDatabase,
    files: AttachmentFiles,
    audit: AuditLog | None,
    report: ReconciliationReport,
    tenant_id: str,
    attachment_id: str,
) -> None:
    key = (tenant_id, attachment_id)
    with db.transaction():
        # Read again under the write lock: what was read before may have changed.
        stale = db.query(
            "SELECT conversation_id FROM attachment_uses "  # noqa: S608 (fixed SQL)
            f"WHERE tenant_id = ? AND attachment_id = ? AND {_STALE}",
            key,
        )
        if not stale:
            return
        live = db.query_one(
            "SELECT 1 FROM attachment_uses "  # noqa: S608 (fixed SQL)
            f"WHERE tenant_id = ? AND attachment_id = ? AND {_LIVE} LIMIT 1",
            key,
        )
        if live is not None:
            report.uses_removed += db.execute(
                "DELETE FROM attachment_uses "  # noqa: S608 (fixed SQL)
                f"WHERE tenant_id = ? AND attachment_id = ? AND {_STALE}",
                key,
            )
            report.kept += 1
            return
    # Only deleted conversations use it. The file goes outside the transaction,
    # so no database lock is held for file I/O (the hourly rounds run while
    # requests are served). Nothing can give it a new use meanwhile: at startup
    # no request is served yet, and the hourly rounds run only while the
    # attachment service is not built, when no run can be given attachments.
    try:
        file_removed = files.delete(tenant_id, attachment_id)
    except (OSError, ValueError) as exc:
        # Keep the rows: the next startup (or maintenance round) tries again.
        logger.error(
            "attachment of a deleted conversation not removed, kept for the next "
            "startup or maintenance round tenant=%s attachment=%s error=%s",
            tenant_id,
            attachment_id,
            _error_name(exc),
        )
        report.failed += 1
        return
    with db.transaction():
        report.uses_removed += db.execute(
            "DELETE FROM attachment_uses WHERE tenant_id = ? AND attachment_id = ?", key
        )
        row_removed = db.execute("DELETE FROM attachments WHERE tenant_id = ? AND id = ?", key)
    if not (file_removed or row_removed):
        return  # only references to an attachment already gone
    report.deleted.append(key)
    if audit is not None:
        conversations = sorted({row["conversation_id"] for row in stale})
        audit.record(
            "attachment.deleted",
            actor=SYSTEM_ACTOR,
            tenant_id=tenant_id,
            target_type="attachment",
            target_id=attachment_id,
            details={"reason": "conversation_reconciled", "conversations": ",".join(conversations)},
        )


def _record_summary(audit: AuditLog | None, report: ReconciliationReport) -> None:
    failed = bool(report.failed or report.skipped)
    if audit is None or not (report.changed or failed):
        return
    details: dict[str, object] = {
        "deleted": len(report.deleted),
        "kept": report.kept,
        "uses_removed": report.uses_removed,
        "failed": report.failed,
    }
    if report.skipped:
        details["skipped"] = report.skipped
    audit.record(
        "attachment.reconciled",
        actor=SYSTEM_ACTOR,
        outcome=AuditOutcome.FAILURE if failed else AuditOutcome.SUCCESS,
        details=details,
    )


def _error_name(exc: BaseException) -> str:
    code = errno.errorcode.get(exc.errno or 0) if isinstance(exc, OSError) else None
    return f"{type(exc).__name__}({code})" if code else type(exc).__name__
