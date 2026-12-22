"""Attachment maintenance while the attachment service is not built.

The attachment **features** and the attachment **cleanup** are separate.
The features (the attachment and vision routes, uploads, reads, runs given
images) exist only with ``MULTIMODAL_ENABLED`` and ``ATTACHMENTS_ENABLED``
(and ``IMAGE_INPUT_ENABLED``). The cleanup runs whatever the flags, as long
as the backend opens its database (``RUNS_API_ENABLED``):

- With the attachment service built, the service does it: the purge of
  expired attachments and stray files at startup and every hour
  (:meth:`.runtime.MultimodalRuntime.start`), conversation deletion deletes
  the attachments its runs used, and the startup reconciliation
  (:func:`.reconciliation.reconcile_at_startup`) catches what a conversation
  deleted while the flag was off left behind.
- Without it, :class:`AttachmentMaintenance` does it: one round at startup,
  before the backend accepts requests, then one every hour while the backend
  runs. A round reconciles the attachments of deleted conversations
  (:func:`.reconciliation.reconcile_at_startup`), then purges expired
  attachments and stray files with :func:`.attachments.purge_attachments`,
  the function the service's purge uses: the same expiry policy (each
  attachment's own ``expires_at``, set at upload) and the same safeguards
  whatever the flags.

A round builds no attachment service. It mounts no route and enables no
upload, read or image input; it creates no table and no directory (the
directory is checked with :meth:`.attachments.AttachmentFiles.check_root`,
never prepared). It only deletes. While the flags are off nothing can record
a new attachment use (no run can be given images), so a round can run while
requests are served: a conversation deleted meanwhile is reconciled by this
round or the next.

A round never raises: a failure is logged and audited, kept rows and files
are retried by the next round, and the backend keeps running. Expiry is
audited as ``attachment.expired`` (counts only), the reconciliation as
``attachment.deleted`` and ``attachment.reconciled``; no image data, file
name or file path is logged or audited.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.core.db import SQLiteDatabase
from app.security.audit import AuditLog, AuditOutcome

from .attachments import (
    PURGE_INTERVAL_SECONDS,
    AttachmentFiles,
    PurgeReport,
    attachment_tables,
    purge_attachments,
    record_purge,
)
from .reconciliation import ReconciliationReport, reconcile_at_startup
from .runtime import SYSTEM_ACTOR

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class MaintenanceReport:
    """What one round did; ``None`` for a part that failed (logged and audited)."""

    reconciliation: ReconciliationReport | None
    purge: PurgeReport | None


class AttachmentMaintenance:
    """Reconciliation and expiry of attachments while the attachment service
    is not built (see the module docstring)."""

    def __init__(
        self,
        db: SQLiteDatabase,
        *,
        attachments_dir: str | Path,
        audit: AuditLog | None = None,
        clock: Callable[[], datetime] | None = None,
        interval_seconds: float | None = None,
    ):
        self.db = db
        #: ``ATTACHMENTS_DIR`` (see :func:`.reconciliation.attachments_dir_from_env`).
        self.attachments_dir = attachments_dir
        self.audit = audit
        self._clock = _now if clock is None else clock
        #: Time between two rounds while the backend runs (see :meth:`start`):
        #: the service's purge interval unless given.
        self.interval_seconds = (
            PURGE_INTERVAL_SECONDS if interval_seconds is None else interval_seconds
        )
        self._task: asyncio.Task[None] | None = None
        self._round: asyncio.Future[MaintenanceReport] | None = None

    def run_once(self) -> MaintenanceReport:
        """One round: deleted conversations, then expired attachments and
        stray files. Never raises."""
        reconciliation = reconcile_at_startup(
            self.db, attachments_dir=self.attachments_dir, audit=self.audit
        )
        return MaintenanceReport(reconciliation=reconciliation, purge=self._purge())

    def _purge(self) -> PurgeReport | None:
        try:
            if "attachments" not in attachment_tables(self.db):
                return PurgeReport()  # attachments never enabled: nothing to check
            # AttachmentFiles refuses a relative ATTACHMENTS_DIR (ValueError):
            # built inside the try, like the reconciliation does.
            report = purge_attachments(
                self.db, AttachmentFiles(self.attachments_dir), now=self._clock()
            )
        except Exception as exc:
            logger.error(
                "expired attachments could not be purged, retried at the next round error=%s",
                type(exc).__name__,
            )
            if self.audit is not None:
                self.audit.record(
                    "attachment.expired",
                    actor=SYSTEM_ACTOR,
                    outcome=AuditOutcome.FAILURE,
                    details={"error": type(exc).__name__},
                )
            return None
        record_purge(self.audit, report, actor=SYSTEM_ACTOR)
        if report.removed or report.failed:
            logger.info(
                "expired attachments purged expired=%d strays=%d uses_removed=%d failed=%d",
                report.expired,
                report.strays,
                report.uses_removed,
                report.failed,
            )
        return report

    @property
    def running(self) -> bool:
        """Whether the periodic rounds are scheduled."""
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        """Run a round every :attr:`interval_seconds` in the background, the
        first one an interval from now (the startup round has just run).
        Called by the app at startup (it needs a running event loop)."""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._periodically(), name="attachment-maintenance")

    async def _periodically(self) -> None:
        while True:
            await asyncio.sleep(self.interval_seconds)
            # The round runs in a thread, which cancelling this task cannot
            # stop: aclose() waits for it before the database is closed.
            self._round = asyncio.ensure_future(asyncio.to_thread(self.run_once))
            self._round.add_done_callback(_report_round_failure)
            await asyncio.wait([self._round])

    async def aclose(self) -> None:
        """Stop the periodic rounds and wait for one in progress."""
        if self._task is not None:
            self._task.cancel()
            await asyncio.wait([self._task])
        if self._round is not None and not self._round.done():
            await asyncio.wait([self._round])


def _report_round_failure(round_: asyncio.Future[MaintenanceReport]) -> None:
    # run_once never raises; anything else is logged, and the next round runs.
    if round_.cancelled():
        return
    exc = round_.exception()
    if exc is not None:
        logger.error("attachment maintenance round failed error=%s", type(exc).__name__)
