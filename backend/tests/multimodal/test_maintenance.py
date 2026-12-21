"""Attachment expiry and maintenance, whatever the feature flags.

:func:`purge_attachments` is the one expiry routine: the attachment service
runs it while ATTACHMENTS_ENABLED is on, :class:`AttachmentMaintenance` while
it (or MULTIMODAL_ENABLED) is off. These tests build the stored state
directly (rows, uses, files, conversations) and check what a purge or a
maintenance round removes and what it must keep."""

import asyncio
import io
import logging
import os
import threading
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image

from app.core.db import SQLiteDatabase
from app.memory import ConversationStore
from app.multimodal import (
    AttachmentFiles,
    AttachmentMaintenance,
    AttachmentRegistry,
    AttachmentService,
    ImageLimits,
    MultimodalSettings,
    PurgeReport,
    build_attachment_service,
    purge_attachments,
)
from app.multimodal import maintenance as maintenance_module
from app.multimodal.attachments import ORPHAN_GRACE_SECONDS
from app.multimodal.formats import Modality
from app.multimodal.validation import MediaLimits
from app.security.audit import AuditLog, AuditOutcome, InMemoryAuditStore

LIMITS = ImageLimits(
    media=MediaLimits(modality=Modality.IMAGE, formats=frozenset({"png"}), max_bytes=1_000_000),
    max_pixels=1_000_000,
    max_side=256,
)
_runs = iter(range(1, 1_000_000))


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 6), (10, 20, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    def __call__(self):
        return self.now


class World:
    """One database with conversations and attachments, uploaded while the
    attachment service was on. ``maintenance()`` is what the backend runs
    once the service is off: it never builds the service."""

    def __init__(self, tmp_path):
        self.db = SQLiteDatabase(tmp_path / "koreai.db")
        self.root = tmp_path / "attachments"
        self.conversations = ConversationStore(self.db)
        self.files = AttachmentFiles(self.root)
        self.files.prepare()
        self.clock = Clock()
        self.service = AttachmentService(
            AttachmentRegistry(self.db),
            self.files,
            limits=LIMITS,
            retention=timedelta(days=7),
            max_per_tenant=100,
            clock=self.clock,
        )
        self.audit = AuditLog(InMemoryAuditStore())

    def upload(self, tenant="acme", filename="ana-silva.png") -> str:
        record, _ = asyncio.run(
            self.service.upload(
                tenant_id=tenant,
                principal_id="key:abc",
                data=png(),
                filename=filename,
                content_type="image/png",
            )
        )
        return record.id

    def conversation(self, tenant="acme") -> str:
        return self.conversations.create(tenant).id

    def use(self, attachment_id, conversation_id=None, tenant="acme") -> str:
        run_id = f"run-{next(_runs)}"
        self.service.record_use(
            tenant, [attachment_id], run_id=run_id, conversation_id=conversation_id
        )
        return run_id

    def delete_conversation(self, conversation_id, tenant="acme") -> None:
        # What DELETE /api/v1/conversations/{id} does while ATTACHMENTS_ENABLED is off.
        assert self.conversations.delete(tenant, conversation_id)

    def maintenance(self, **kwargs) -> AttachmentMaintenance:
        return AttachmentMaintenance(
            self.db, attachments_dir=self.root, audit=self.audit, clock=self.clock, **kwargs
        )

    def purge(self) -> PurgeReport:
        return purge_attachments(self.db, AttachmentFiles(self.root), now=self.clock())

    def rows(self, tenant=None) -> set[str]:
        if tenant is None:
            return {row["id"] for row in self.db.query("SELECT id FROM attachments")}
        rows = self.db.query("SELECT id FROM attachments WHERE tenant_id = ?", (tenant,))
        return {row["id"] for row in rows}

    def uses(self) -> set[tuple[str, str | None]]:
        rows = self.db.query("SELECT attachment_id, conversation_id FROM attachment_uses")
        return {(row["attachment_id"], row["conversation_id"]) for row in rows}

    def stored(self, tenant="acme") -> set[str]:
        directory = self.root / tenant
        return {path.name for path in directory.iterdir()} if directory.exists() else set()

    def expired_events(self):
        return self.audit.list(tenant_id=None, action="attachment.expired")

    def age(self, path, seconds=ORPHAN_GRACE_SECONDS + 10) -> None:
        old = self.clock.now.timestamp() - seconds
        os.utime(path, (old, old))


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.db.close()


# Expiry -------------------------------------------------------------------


def test_expired_attachments_are_deleted_and_live_ones_kept(world):
    old = world.upload()
    world.use(old)
    world.clock.now += timedelta(days=6)
    young = world.upload()
    world.use(young)
    world.clock.now += timedelta(days=1, seconds=1)  # old expired, young has 6 days left

    report = world.maintenance().run_once()

    assert report.purge is not None
    assert (report.purge.expired, report.purge.failed, report.purge.skipped) == (1, 0, None)
    assert world.rows() == world.stored() == {young}
    assert {use[0] for use in world.uses()} == {young}
    (event,) = world.expired_events()
    assert event.actor == "system" and event.outcome == AuditOutcome.SUCCESS
    assert event.details == {"count": 1}


def test_an_attachment_expires_on_its_own_date_not_on_the_retention_setting(world):
    # The policy is the stored expires_at: the round reads no retention setting.
    a = world.upload()
    expires = world.service.get("acme", a).expires_at
    world.clock.now = expires - timedelta(seconds=1)
    assert world.purge().expired == 0 and world.rows() == {a}
    world.clock.now = expires + timedelta(seconds=1)
    assert world.purge().expired == 1 and world.rows() == set()


def test_live_attachments_used_by_live_conversations_survive(world):
    alive = world.conversation()
    a, b = world.upload(), world.upload()
    world.use(a, alive)
    world.use(b, alive)
    world.clock.now += timedelta(days=6, hours=23)

    report = world.maintenance().run_once()

    assert report.purge.removed == 0 and report.reconciliation.changed is False
    assert world.rows() == world.stored() == {a, b}
    assert world.uses() == {(a, alive), (b, alive)}
    assert world.expired_events() == []


def test_an_expired_attachment_goes_even_when_a_live_conversation_used_it(world):
    # As with the flag on: expiry is not held back by references; the
    # conversation keeps only the label, and resuming such a run answers 409.
    alive = world.conversation()
    a = world.upload()
    world.use(a, alive)
    world.clock.now += timedelta(days=7, seconds=1)

    world.maintenance().run_once()

    assert world.rows() == world.stored() == world.uses() == set()
    assert world.conversations.exists("acme", alive)


def test_a_missing_file_still_lets_the_rows_go(world):
    a = world.upload()
    world.use(a)
    (world.root / "acme" / a).unlink()
    world.clock.now += timedelta(days=8)

    report = world.purge()

    assert (report.expired, report.failed) == (1, 0)
    assert world.rows() == world.uses() == set()


def test_a_missing_directory_removes_only_rows_and_creates_nothing(world):
    a = world.upload()
    (world.root / "acme" / a).unlink()
    (world.root / "acme").rmdir()
    world.root.rmdir()
    world.clock.now += timedelta(days=8)

    report = world.purge()

    assert (report.expired, report.failed) == (1, 0) and world.rows() == set()
    assert not world.root.exists()


def test_attachments_stored_before_phase_7_2b_have_no_uses_table(world):
    world.upload()
    world.db.execute("DROP TABLE attachment_uses")
    world.clock.now += timedelta(days=8)

    report = world.purge()

    assert (report.expired, report.uses_removed) == (1, 0) and world.rows() == set()


def test_without_an_attachments_table_nothing_is_done_or_created(tmp_path):
    db = SQLiteDatabase(tmp_path / "koreai.db")
    audit = AuditLog(InMemoryAuditStore())
    try:
        maintenance = AttachmentMaintenance(db, attachments_dir="relative/not/checked", audit=audit)
        report = maintenance.run_once()
        tables = {row["name"] for row in db.query("SELECT name FROM sqlite_master")}
    finally:
        db.close()
    assert report.purge == PurgeReport() and not report.reconciliation.changed
    assert not {"attachments", "attachment_uses"} & tables
    assert not any(path.is_dir() for path in tmp_path.iterdir())  # no directory made
    assert audit.list(tenant_id=None) == []


def test_many_expired_attachments_are_purged_in_batches(world):
    ids = {world.upload() for _ in range(7)}
    world.clock.now += timedelta(days=8)

    report = purge_attachments(world.db, world.files, now=world.clock(), batch_size=2)

    assert report.expired == 7 and world.rows() == set()
    assert not ids & world.stored()


# Strays -------------------------------------------------------------------


def test_stray_files_are_removed_with_the_flag_off_too(world):
    record = world.upload()
    tenant = world.root / "acme"
    stray, partial, fresh = tenant / ("c" * 32), tenant / ".dead.part", tenant / ("d" * 32)
    for path in (stray, partial, fresh):
        path.write_bytes(b"x")
    for path in (stray, partial, tenant / record):
        world.age(path)
    (world.root / "loose-file").write_bytes(b"not in a tenant directory")

    report = world.maintenance().run_once().purge

    assert (report.strays, report.expired) == (2, 0)
    assert world.stored() == {record, fresh.name}
    assert (world.root / "loose-file").exists()  # only tenant directories are looked at


# Deleted conversations and expiry together ----------------------------------


def test_one_round_handles_deleted_conversations_and_expiry_together(world):
    gone, alive = world.conversation(), world.conversation()
    expired_gone = world.upload()  # used only by the deleted conversation; expires
    expired_alone = world.upload()  # used by a run without a conversation; expires
    shared = world.upload()  # used by both conversations; expires
    world.use(expired_gone, gone)
    world.use(expired_alone)
    world.use(shared, gone)
    world.use(shared, alive)
    world.clock.now += timedelta(days=6)
    only_gone = world.upload()  # live, used only by the deleted conversation
    world.use(only_gone, gone)
    idle = world.upload()  # live, never used
    world.delete_conversation(gone)
    world.clock.now += timedelta(days=1, seconds=1)  # the first three are past their date

    report = world.maintenance().run_once()

    # The reconciliation goes first: what only the deleted conversation used,
    # expired or not; then expiry takes the rest that expired.
    assert sorted(report.reconciliation.deleted) == sorted(
        [("acme", only_gone), ("acme", expired_gone)]
    )
    assert report.reconciliation.kept == 1  # shared, still used by alive...
    assert report.purge.expired == 2  # ...but expired, like expired_alone
    assert world.rows() == world.stored() == {idle}
    assert world.uses() == set()
    deleted = world.audit.list(tenant_id="acme", action="attachment.deleted")
    assert {e.target_id for e in deleted} == {only_gone, expired_gone}
    assert all(e.details["reason"] == "conversation_reconciled" for e in deleted)
    (expired,) = world.expired_events()
    assert expired.details == {"count": 2}

    # A second round changes nothing and audits nothing.
    again = world.maintenance().run_once()
    assert not again.reconciliation.changed and again.purge == PurgeReport()
    assert world.rows() == {idle} and len(world.expired_events()) == 1
    assert len(world.audit.list(tenant_id=None, action="attachment.reconciled")) == 1


def test_repeated_rounds_are_idempotent(world):
    a = world.upload()
    world.upload()
    world.clock.now += timedelta(days=8)
    first = world.purge()
    snapshot = (world.rows(), world.uses(), world.stored())
    for _ in range(3):
        assert world.purge() == PurgeReport()
    assert first.expired == 2 and a not in snapshot[0]
    assert (world.rows(), world.uses(), world.stored()) == snapshot


# Tenants ------------------------------------------------------------------


def test_expiry_is_scoped_to_the_tenant_of_each_row(world):
    world.clock.now -= timedelta(days=1)
    old = world.upload(tenant="globex")  # expires a day before acme's
    world.use(old, tenant="globex")
    world.clock.now += timedelta(days=1)
    live = world.upload(tenant="acme")
    world.use(live, tenant="acme")
    world.clock.now += timedelta(days=6, hours=12)
    # A fresh file named like globex's attachment under acme's directory.
    world.files.write("acme", old, b"not globex's")
    world.age(world.root / "acme" / old, seconds=0)

    report = world.purge()

    assert report.expired == 1
    assert world.rows("globex") == world.stored("globex") == set()
    assert world.rows("acme") == {live} and world.stored("acme") == {live, old}
    assert world.uses() == {(live, None)}


def test_a_use_naming_another_tenants_attachment_keeps_and_touches_nothing(world):
    theirs = world.upload(tenant="globex")
    world.use(theirs, tenant="globex")
    world.use(theirs, tenant="acme")  # acme has no attachment with that id

    report = world.purge()

    assert report.uses_removed == 1 and report.removed == 0
    rows = world.db.query("SELECT tenant_id FROM attachment_uses")
    assert [row["tenant_id"] for row in rows] == ["globex"]
    assert world.rows("globex") == world.stored("globex") == {theirs}


def test_a_stray_is_judged_against_its_own_tenant(world):
    live = world.upload(tenant="acme")
    # The same name under another tenant's directory has no row there.
    world.files.write("globex", live, b"copied")
    world.age(world.root / "globex" / live)
    world.age(world.root / "acme" / live)

    report = world.purge()

    assert report.strays == 1
    assert world.stored("acme") == {live} and world.stored("globex") == set()


# Unsafe roots and links -----------------------------------------------------


@pytest.mark.parametrize("kind", ["link", "shared", "file"])
def test_a_root_that_must_not_be_used_keeps_everything(world, tmp_path, kind, caplog):
    a = world.upload()
    world.clock.now += timedelta(days=8)
    real = tmp_path / "real"
    world.root.rename(real)
    if kind == "link":
        world.root.symlink_to(real)
    elif kind == "shared":
        world.root.mkdir()
        world.root.chmod(0o1777)
    else:
        world.root.write_bytes(b"not a directory")

    with caplog.at_level(logging.ERROR):
        report = world.maintenance().run_once().purge

    assert report.skipped == "unsafe_root" and report.expired == 0
    assert world.rows() == {a}  # kept for a later round
    assert (real / "acme" / a).is_file()  # nothing followed or removed
    assert "must not be used" in caplog.text
    (event,) = world.expired_events()
    assert event.outcome == AuditOutcome.FAILURE
    assert event.details == {"count": 0, "skipped": "unsafe_root"}


def test_a_linked_tenant_directory_is_not_followed(world, tmp_path):
    a = world.upload()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / a).write_bytes(b"outside the root")
    (world.root / "acme" / a).unlink()
    (world.root / "acme").rmdir()
    (world.root / "acme").symlink_to(outside)  # the tenant directory is a link
    world.clock.now += timedelta(days=8)

    report = world.purge()

    assert (report.failed, report.expired) == (1, 0)
    assert (outside / a).read_bytes() == b"outside the root"
    assert world.rows() == {a}  # kept, for a later round


def test_a_link_in_place_of_a_file_is_removed_not_its_target(world, tmp_path):
    a = world.upload()
    target = tmp_path / "elsewhere"
    target.write_bytes(b"not an attachment")
    path = world.root / "acme" / a
    path.unlink()
    path.symlink_to(target)
    world.clock.now += timedelta(days=8)

    report = world.purge()

    assert report.expired == 1 and world.rows() == set()
    assert not path.is_symlink() and target.read_bytes() == b"not an attachment"


# Failures -----------------------------------------------------------------


def test_a_file_that_cannot_be_removed_keeps_its_rows_for_the_next_round(world, caplog):
    stuck, _fine = world.upload(), world.upload()
    world.use(stuck)
    # A directory where the file should be: unlink fails, even for root.
    path = world.root / "acme" / stuck
    path.unlink()
    path.mkdir()
    (path / "inner").write_bytes(b"x")
    world.clock.now += timedelta(days=8)

    with caplog.at_level(logging.ERROR):
        report = world.maintenance().run_once().purge

    assert (report.expired, report.failed) == (1, 1)
    assert world.rows() == {stuck} and {u[0] for u in world.uses()} == {stuck}
    assert "kept for the next purge" in caplog.text and stuck in caplog.text
    assert str(world.root) not in caplog.text  # no path in the log
    (event,) = world.expired_events()
    assert event.outcome == AuditOutcome.FAILURE
    assert event.details == {"count": 1, "failed": 1}
    # Once the file can be removed, the next round deletes it.
    (path / "inner").unlink()
    path.rmdir()
    path.write_bytes(b"image")
    again = world.maintenance().run_once().purge
    assert (again.expired, again.failed) == (1, 0)
    assert world.rows() == world.uses() == world.stored() == set()


def test_a_database_failure_after_the_file_went_is_finished_next_round(world, monkeypatch, caplog):
    a = world.upload()
    world.use(a)
    world.clock.now += timedelta(days=8)
    real = world.db.transaction

    def failing():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(world.db, "transaction", failing)
    with caplog.at_level(logging.ERROR):
        report = world.maintenance().run_once()

    assert report.purge is None  # never raised out of the round
    assert "could not be purged" in caplog.text and "error=RuntimeError" in caplog.text
    assert world.rows() == {a} and world.stored() == set()  # the file went, the rows stayed
    (event,) = world.expired_events()
    assert event.outcome == AuditOutcome.FAILURE and event.details == {"error": "RuntimeError"}

    monkeypatch.setattr(world.db, "transaction", real)
    again = world.maintenance().run_once().purge
    assert again.expired == 1 and world.rows() == world.uses() == set()


def test_an_unreadable_database_never_stops_a_round(tmp_path, caplog):
    db = SQLiteDatabase(tmp_path / "koreai.db")
    db.close()  # every query fails
    audit = AuditLog(InMemoryAuditStore())
    with caplog.at_level(logging.ERROR):
        report = AttachmentMaintenance(db, attachments_dir=tmp_path, audit=audit).run_once()
    assert report.purge is None and report.reconciliation is None
    assert "could not be purged" in caplog.text and "could not be reconciled" in caplog.text


def test_a_relative_directory_never_stops_a_round(world, caplog):
    a = world.upload()
    world.clock.now += timedelta(days=8)
    maintenance = AttachmentMaintenance(
        world.db, attachments_dir="relative", audit=world.audit, clock=world.clock
    )
    with caplog.at_level(logging.ERROR):
        report = maintenance.run_once()
    assert report.purge is None and world.rows() == {a}
    assert "error=ValueError" in caplog.text


def test_a_stray_that_cannot_be_removed_is_counted_and_retried(world, monkeypatch):
    world.upload()
    stray = world.root / "acme" / ("f" * 32)
    stray.write_bytes(b"x")
    world.age(stray)
    remove = AttachmentFiles.remove_name

    def refuse(self, tenant_id, name):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(AttachmentFiles, "remove_name", refuse)
    report = world.purge()
    assert (report.strays, report.failed) == (0, 1) and stray.exists()

    monkeypatch.setattr(AttachmentFiles, "remove_name", remove)
    assert world.purge().strays == 1 and not stray.exists()


def test_one_unreadable_tenant_directory_does_not_stop_the_sweep(world, monkeypatch):
    world.upload(tenant="acme")
    world.upload(tenant="globex")
    strays = {}
    for tenant in ("acme", "globex"):
        strays[tenant] = world.root / tenant / ("c" * 32)
        strays[tenant].write_bytes(b"x")
        world.age(strays[tenant])
    real = os.scandir

    def scandir(path="."):
        if str(path) == str(world.root / "acme"):
            raise PermissionError(13, "denied")
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    report = world.purge()

    assert (report.strays, report.failed) == (1, 1)
    assert strays["acme"].exists() and not strays["globex"].exists()


class _VanishedEntry:
    """A directory entry whose file goes (an upload renaming its partial
    write, an attachment being deleted) between the listing and the stat."""

    def __init__(self, entry):
        self._entry, self.name, self.path = entry, entry.name, entry.path

    def is_file(self, *, follow_symlinks=True):
        return self._entry.is_file(follow_symlinks=follow_symlinks)

    def stat(self, *, follow_symlinks=True):
        os.unlink(self.path)
        raise FileNotFoundError(2, "No such file or directory")


def test_a_file_gone_while_listed_is_skipped_and_the_tenant_still_swept(world, monkeypatch):
    world.upload(tenant="acme")
    stray, gone = world.root / "acme" / ("c" * 32), world.root / "acme" / ("d" * 32)
    for path in (stray, gone):
        path.write_bytes(b"x")
        world.age(path)
    real = os.scandir

    class Listing:
        def __init__(self, path):
            self._it = real(path)

        def __enter__(self):
            return [_VanishedEntry(e) if e.name == gone.name else e for e in self._it]

        def __exit__(self, *exc):
            self._it.close()

    def scandir(path="."):
        return Listing(path) if str(path) == str(world.root / "acme") else real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    report = world.purge()

    assert (report.strays, report.failed) == (1, 0)
    assert not stray.exists() and not gone.exists()


def test_a_tenant_directory_gone_while_listed_is_not_a_failure(world, monkeypatch):
    world.upload(tenant="globex")
    (world.root / "acme").mkdir()
    stray = world.root / "globex" / ("c" * 32)
    stray.write_bytes(b"x")
    world.age(stray)
    real = os.scandir

    def scandir(path="."):
        if str(path) == str(world.root / "acme"):
            raise FileNotFoundError(2, "No such file or directory")
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    report = world.purge()

    assert (report.strays, report.failed) == (1, 0)
    assert not stray.exists()


def test_expired_rows_are_read_through_the_expiry_index(world, monkeypatch):
    world.upload()
    world.clock.now += timedelta(days=8)
    real, reads = world.db.query, []

    def recording(sql, params=()):
        if "expires_at <=" in sql:
            reads.append((sql, params))
        return real(sql, params)

    monkeypatch.setattr(world.db, "query", recording)
    world.purge()

    sql, params = reads[0]
    plan = real(f"EXPLAIN QUERY PLAN {sql}", params)
    assert any("USING INDEX ix_attachments_expiry" in row["detail"] for row in plan)


def test_kept_rows_do_not_stop_the_paging(world):
    ids = sorted(world.upload() for _ in range(4))  # one expires_at for all
    stuck = ids[1]
    path = world.root / "acme" / stuck
    path.unlink()
    path.mkdir()
    (path / "inner").write_bytes(b"x")
    world.clock.now += timedelta(days=8)

    report = purge_attachments(world.db, world.files, now=world.clock(), batch_size=1)

    assert (report.expired, report.failed) == (3, 1) and world.rows() == {stuck}


def _lock_is_free(db) -> bool:
    # From another thread: the database's lock is reentrant for this one.
    free = []

    def probe():
        if db._lock.acquire(timeout=0.5):
            db._lock.release()
            free.append(True)

    thread = threading.Thread(target=probe)
    thread.start()
    thread.join()
    return bool(free)


def test_no_database_lock_is_held_while_a_file_is_removed(world, monkeypatch):
    gone = world.conversation()
    expired, of_gone = world.upload(), world.upload()
    world.use(of_gone, gone)
    world.delete_conversation(gone)
    world.clock.now += timedelta(days=8)
    delete = AttachmentFiles.delete
    seen = []

    def checking(self, tenant_id, attachment_id):
        seen.append((attachment_id, _lock_is_free(world.db)))
        return delete(self, tenant_id, attachment_id)

    monkeypatch.setattr(AttachmentFiles, "delete", checking)
    world.maintenance().run_once()  # reconciliation, then expiry

    assert sorted(seen) == sorted([(of_gone, True), (expired, True)])
    assert world.rows() == world.stored() == set()


# Concurrent use -------------------------------------------------------------


def test_a_use_recorded_after_the_purge_deleted_its_attachment_is_removed_later(world):
    a, b = world.upload(), world.upload()
    world.clock.now += timedelta(days=6)
    fresh = world.upload()
    world.clock.now += timedelta(days=1, seconds=1)
    world.purge()
    # A run admitted just before a and live expired records its use now.
    world.use(a)
    world.use(fresh)
    assert {u[0] for u in world.uses()} == {a, fresh}

    report = world.purge()

    assert report.uses_removed == 1 and world.rows() == {fresh} and b not in world.stored()
    assert {u[0] for u in world.uses()} == {fresh}  # the live one's use is kept


def test_an_attachment_deleted_meanwhile_is_not_counted(world, monkeypatch):
    a = world.upload()
    world.use(a)
    world.clock.now += timedelta(days=8)
    delete = world.files.delete

    def delete_while_a_caller_deletes_the_row(tenant_id, attachment_id):
        world.service.registry.delete(tenant_id, attachment_id)  # e.g. with its conversation
        return delete(tenant_id, attachment_id)

    def patched(self, tenant_id, attachment_id):
        return delete_while_a_caller_deletes_the_row(tenant_id, attachment_id)

    monkeypatch.setattr(AttachmentFiles, "delete", patched)

    report = world.purge()

    assert report.expired == 0 and world.rows() == world.uses() == world.stored() == set()


def test_reads_and_the_purge_agree_on_what_has_expired(world):
    # A row the service still serves is never purged, and the reverse.
    a = world.upload()
    expires = world.service.get("acme", a).expires_at
    for offset in (timedelta(seconds=-1), timedelta(0), timedelta(seconds=1)):
        world.clock.now = expires + offset
        served = bool(world.service.list("acme"))
        expired = bool(
            world.db.query(
                "SELECT 1 FROM attachments WHERE expires_at <= ?", (world.clock.now.isoformat(),)
            )
        )
        assert served != expired


# The service's purge (ATTACHMENTS_ENABLED on) ----------------------------------


def test_the_service_purge_uses_the_same_routine_and_keeps_failed_rows(world, tmp_path):
    audit = AuditLog(InMemoryAuditStore())
    settings = MultimodalSettings(tmp_dir=str(tmp_path / "media"))
    service = build_attachment_service(settings, world.db, default_dir=world.root, audit=audit)
    service._clock = world.clock
    stuck, _fine = world.upload(), world.upload()
    path = world.root / "acme" / stuck
    path.unlink()
    path.mkdir()
    (path / "inner").write_bytes(b"x")
    world.clock.now += timedelta(days=8)

    assert service.purge() == 1  # _fine went; stuck kept its row

    assert world.rows() == {stuck}
    (event,) = audit.list(tenant_id=None, action="attachment.expired")
    assert event.outcome == AuditOutcome.FAILURE
    assert event.details == {"count": 1, "failed": 1}
    (path / "inner").unlink()
    path.rmdir()
    assert service.purge() == 1 and world.rows() == set()
    events = audit.list(tenant_id=None, action="attachment.expired")
    assert sorted((e.outcome, tuple(e.details.items())) for e in events) == [
        (AuditOutcome.FAILURE, (("count", 1), ("failed", 1))),
        (AuditOutcome.SUCCESS, (("count", 1),)),
    ]


# Privacy --------------------------------------------------------------------


def test_nothing_of_the_image_is_logged_or_audited(world, caplog):
    a = world.upload(filename="ana-silva-passport.png")
    data = (world.root / "acme" / a).read_bytes()
    world.clock.now += timedelta(days=8)

    with caplog.at_level(logging.DEBUG):
        world.maintenance().run_once()

    audited = " ".join(e.model_dump_json() for e in world.audit.store.events)
    for text in (caplog.text, audited):
        assert "ana-silva" not in text and "passport" not in text
        assert data.hex()[:32] not in text and str(world.root) not in text
    assert world.stored() == set()


# The periodic rounds ----------------------------------------------------------


def test_rounds_run_in_the_background_and_stop_on_close(world):
    a = world.upload()
    maintenance = world.maintenance(interval_seconds=0.01)

    async def scenario():
        maintenance.start()
        assert maintenance.running
        world.clock.now += timedelta(days=8)  # expires while the backend runs
        for _ in range(200):
            if not world.rows():
                break
            await asyncio.sleep(0.01)
        await maintenance.aclose()

    asyncio.run(scenario())
    assert world.rows() == world.stored() == set() and a not in world.stored()
    assert not maintenance.running


def test_the_interval_defaults_to_the_purge_interval(world, monkeypatch):
    assert world.maintenance().interval_seconds == 3600.0
    monkeypatch.setattr(maintenance_module, "PURGE_INTERVAL_SECONDS", 5.0)
    assert world.maintenance().interval_seconds == 5.0


def test_a_conversation_deleted_while_the_backend_runs_is_reconciled_by_a_round(world):
    conversation = world.conversation()
    a = world.upload()
    world.use(a, conversation)
    maintenance = world.maintenance(interval_seconds=0.01)

    async def scenario():
        maintenance.start()
        world.delete_conversation(conversation)  # no restart afterwards
        for _ in range(200):
            if not world.rows():
                break
            await asyncio.sleep(0.01)
        await maintenance.aclose()

    asyncio.run(scenario())
    assert world.rows() == world.stored() == world.uses() == set()


def test_a_failing_round_is_logged_and_the_next_one_runs(world, monkeypatch, caplog):
    maintenance = world.maintenance(interval_seconds=0.01)
    calls = []

    def run_once():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("unexpected")

    monkeypatch.setattr(maintenance, "run_once", run_once)

    async def scenario():
        maintenance.start()
        for _ in range(200):
            if len(calls) >= 2:
                break
            await asyncio.sleep(0.01)
        await maintenance.aclose()

    asyncio.run(scenario())
    assert len(calls) >= 2
    assert "attachment maintenance round failed error=RuntimeError" in caplog.text


def test_aclose_waits_for_a_round_in_progress(world, monkeypatch):
    maintenance = world.maintenance(interval_seconds=0.01)
    entered, release = threading.Event(), threading.Event()
    order = []

    def run_once():
        entered.set()
        release.wait(5)
        order.append("round")

    monkeypatch.setattr(maintenance, "run_once", run_once)

    async def scenario():
        maintenance.start()
        assert await asyncio.to_thread(entered.wait, 5)
        closing = asyncio.create_task(maintenance.aclose())
        await asyncio.sleep(0.05)
        assert not closing.done()
        release.set()
        await closing
        order.append("closed")

    asyncio.run(scenario())
    assert order == ["round", "closed"]


def test_aclose_without_start_does_nothing(world):
    asyncio.run(world.maintenance().aclose())
