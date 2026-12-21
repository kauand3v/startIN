"""Attachments of deleted conversations, reconciled at startup.

A conversation deleted while ATTACHMENTS_ENABLED was off leaves its
attachment uses, and the attachments only it used, behind. These tests build
that state directly (rows, files, a deleted conversation) and check what
:func:`reconcile_deleted_conversations` removes and what it must keep."""

import asyncio
import io
import logging
import os
import shutil
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image

from app.core.db import SQLiteDatabase
from app.memory import ConversationStore
from app.multimodal import (
    AttachmentFiles,
    AttachmentRegistry,
    AttachmentService,
    ImageLimits,
    reconcile_at_startup,
    reconcile_deleted_conversations,
)
from app.multimodal import reconciliation as module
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
    """One database with conversations and attachments, as the backend has it."""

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

    def use(self, attachment_id, conversation_id, tenant="acme") -> str:
        run_id = f"run-{next(_runs)}"
        self.service.record_use(
            tenant, [attachment_id], run_id=run_id, conversation_id=conversation_id
        )
        return run_id

    def delete_conversation(self, conversation_id, tenant="acme") -> None:
        # What DELETE /api/v1/conversations/{id} does while ATTACHMENTS_ENABLED is off.
        assert self.conversations.delete(tenant, conversation_id)

    def reconcile(self, **kwargs):
        return reconcile_deleted_conversations(self.db, self.files, audit=self.audit, **kwargs)

    def rows(self) -> set[str]:
        return {row["id"] for row in self.db.query("SELECT id FROM attachments")}

    def uses(self) -> set[tuple[str, str | None]]:
        rows = self.db.query("SELECT attachment_id, conversation_id FROM attachment_uses")
        return {(row["attachment_id"], row["conversation_id"]) for row in rows}

    def stored(self, tenant="acme") -> set[str]:
        directory = self.root / tenant
        return {path.name for path in directory.iterdir()} if directory.exists() else set()

    def events(self, action, tenant="acme"):
        return self.audit.list(tenant_id=tenant, action=action)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.db.close()


# What is deleted ----------------------------------------------------------


def test_attachments_only_a_deleted_conversation_used_are_deleted(world):
    conversation = world.conversation()
    a, b = world.upload(), world.upload()
    world.use(a, conversation)
    world.use(b, conversation)
    world.use(b, conversation)  # a second run of the same conversation
    world.delete_conversation(conversation)

    report = world.reconcile()

    assert sorted(report.deleted) == sorted([("acme", a), ("acme", b)])
    assert (report.kept, report.uses_removed, report.failed) == (0, 3, 0)
    assert world.rows() == set() and world.uses() == set() and world.stored() == set()
    events = world.events("attachment.deleted")
    assert sorted(e.target_id for e in events) == sorted([a, b])
    for event in events:
        assert event.actor == "system" and event.target_type == "attachment"
        assert event.details == {"reason": "conversation_reconciled", "conversations": conversation}
    (summary,) = world.audit.list(tenant_id=None, action="attachment.reconciled")
    assert summary.outcome == AuditOutcome.SUCCESS
    assert summary.details == {"deleted": 2, "kept": 0, "uses_removed": 3, "failed": 0}


def test_attachments_of_existing_conversations_survive(world):
    conversation = world.conversation()
    a = world.upload()
    world.use(a, conversation)
    before = world.service.get("acme", a)

    report = world.reconcile()

    assert not report.changed and report.failed == 0
    assert world.rows() == {a} and world.uses() == {(a, conversation)}
    assert world.stored() == {a}
    assert world.service.get("acme", a) == before  # expiry untouched
    assert world.audit.list(tenant_id=None, action="attachment.") == []
    assert world.events("attachment.") == []


def test_an_attachment_another_conversation_still_uses_is_kept(world):
    deleted, alive = world.conversation(), world.conversation()
    shared = world.upload()
    world.use(shared, deleted)
    world.use(shared, alive)
    world.delete_conversation(deleted)

    report = world.reconcile()

    assert report.deleted == [] and (report.kept, report.uses_removed) == (1, 1)
    assert world.rows() == {shared} and world.stored() == {shared}
    assert world.uses() == {(shared, alive)}  # only the stale use went
    assert world.events("attachment.deleted") == []
    # Deleting the other conversation too lets the next reconciliation delete it.
    world.delete_conversation(alive)
    assert world.reconcile().deleted == [("acme", shared)]
    assert world.rows() == set() and world.stored() == set()


def test_uploads_no_conversation_used_are_preserved(world):
    idle = world.upload()
    alone = world.upload()
    world.use(alone, None)  # a run without a conversation
    gone = world.conversation()
    world.use(world.upload(), gone)
    world.delete_conversation(gone)

    world.reconcile()

    assert world.rows() == {idle, alone} and world.stored() == {idle, alone}
    assert world.uses() == {(alone, None)}


def test_a_run_without_a_conversation_does_not_keep_an_attachment_of_a_deleted_one(world):
    # As when the conversation is deleted with the flag on: only a use by a
    # conversation that still exists keeps an attachment.
    conversation = world.conversation()
    a = world.upload()
    world.use(a, conversation)
    world.use(a, None)
    world.delete_conversation(conversation)

    report = world.reconcile()

    assert report.deleted == [("acme", a)] and report.uses_removed == 2
    assert world.rows() == set() and world.uses() == set()


def test_stale_uses_of_attachments_already_gone_are_removed(world):
    conversation = world.conversation()
    a = world.upload()
    world.use(a, conversation)
    world.db.execute("DELETE FROM attachments WHERE id = ?", (a,))  # row gone...
    (world.root / "acme" / a).unlink()  # ...and file gone
    world.delete_conversation(conversation)

    report = world.reconcile()

    assert world.uses() == set() and report.uses_removed == 1
    assert report.deleted == []  # nothing left to delete, so nothing audited
    assert world.events("attachment.deleted") == []


def test_reconciliation_is_idempotent(world):
    deleted, alive = world.conversation(), world.conversation()
    a, shared, kept = world.upload(), world.upload(), world.upload()
    world.use(a, deleted)
    world.use(shared, deleted)
    world.use(shared, alive)
    world.use(kept, alive)
    world.delete_conversation(deleted)
    first = world.reconcile()
    state = (world.rows(), world.uses(), world.stored())
    events = len(world.audit.store.events)

    second = world.reconcile()
    third = world.reconcile()

    assert first.deleted == [("acme", a)] and first.kept == 1
    for again in (second, third):
        assert not again.changed and again.failed == 0 and again.skipped is None
    assert (world.rows(), world.uses(), world.stored()) == state
    assert world.rows() == {shared, kept}
    assert len(world.audit.store.events) == events  # nothing more audited


def test_many_attachments_are_reconciled_in_batches(world):
    conversation = world.conversation()
    ids = [world.upload() for _ in range(7)]
    for attachment_id in ids:
        world.use(attachment_id, conversation)
    world.delete_conversation(conversation)

    report = world.reconcile(batch_size=3)

    assert sorted(i for _, i in report.deleted) == sorted(ids)
    assert world.rows() == set() and world.stored() == set()


# Tenants ------------------------------------------------------------------


def test_a_conversation_of_another_tenant_is_not_a_valid_reference(world):
    # An acme use names a conversation id that exists, but as globex's: the
    # acme reference is stale all the same.
    theirs_conversation = world.conversation("globex")
    ours = world.upload("acme")
    theirs = world.upload("globex")
    world.use(ours, theirs_conversation, tenant="acme")
    world.use(theirs, theirs_conversation, tenant="globex")
    shared_id = theirs_conversation

    report = world.reconcile()

    assert report.deleted == [("acme", ours)] and report.kept == 0
    assert world.rows() == {theirs}
    assert world.uses() == {(theirs, shared_id)}
    assert world.stored("acme") == set() and world.stored("globex") == {theirs}
    assert [e.target_id for e in world.events("attachment.deleted", "acme")] == [ours]
    assert world.events("attachment.deleted", "globex") == []


def test_a_use_of_another_tenant_keeps_nothing_and_deletes_nothing_of_theirs(world):
    # A use row naming globex as tenant never touches acme's attachment, and
    # a live acme conversation does not keep a globex use valid.
    acme_conversation = world.conversation("acme")
    a = world.upload("acme")
    world.use(a, acme_conversation, tenant="acme")
    world.use(a, acme_conversation, tenant="globex")  # globex has no such conversation

    report = world.reconcile()

    # The globex use is stale; acme's attachment row and file are not globex's.
    assert report.deleted == [] and report.uses_removed == 1
    assert world.rows() == {a} and world.stored("acme") == {a}
    assert world.uses() == {(a, acme_conversation)}


# Files --------------------------------------------------------------------


def test_a_missing_attachment_directory_is_handled(world):
    conversation = world.conversation()
    a = world.upload()
    world.use(a, conversation)
    world.delete_conversation(conversation)
    shutil.rmtree(world.root)  # e.g. removed by hand while the flag was off

    report = reconcile_deleted_conversations(world.db, AttachmentFiles(world.root))

    assert report.deleted == [("acme", a)] and report.failed == 0
    assert world.rows() == set() and world.uses() == set()
    assert not world.root.exists()  # checked, never created


def test_a_missing_tenant_directory_is_handled(world):
    conversation = world.conversation()
    a = world.upload()
    world.use(a, conversation)
    world.delete_conversation(conversation)
    (world.root / "acme" / a).unlink()
    (world.root / "acme").rmdir()

    report = world.reconcile()

    assert report.deleted == [("acme", a)] and report.failed == 0
    assert world.rows() == set() and not (world.root / "acme").exists()


@pytest.mark.parametrize("kind", ["link", "shared", "file"])
def test_a_root_that_must_not_be_used_keeps_everything(world, tmp_path, kind, caplog):
    conversation = world.conversation()
    a = world.upload()
    world.use(a, conversation)
    world.delete_conversation(conversation)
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
        report = world.reconcile()

    assert report.skipped == "unsafe_root" and report.deleted == []
    assert world.rows() == {a} and world.uses() == {(a, conversation)}
    assert (real / "acme" / a).is_file()  # nothing followed or removed
    assert "must not be used" in caplog.text
    (summary,) = world.audit.list(tenant_id=None, action="attachment.reconciled")
    assert summary.outcome == AuditOutcome.FAILURE
    assert summary.details["skipped"] == "unsafe_root"


def test_links_under_the_root_are_not_followed(world, tmp_path):
    conversation = world.conversation()
    a = world.upload()
    world.use(a, conversation)
    world.delete_conversation(conversation)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / a).write_bytes(b"outside the root")
    (world.root / "acme" / a).unlink()
    (world.root / "acme").rmdir()
    (world.root / "acme").symlink_to(outside)  # the tenant directory is a link

    report = world.reconcile()

    assert report.failed == 1 and report.deleted == []
    assert (outside / a).read_bytes() == b"outside the root"
    assert world.rows() == {a}  # kept, for a later startup


def test_a_file_that_cannot_be_removed_keeps_its_rows(world, caplog):
    conversation = world.conversation()
    stuck, fine = world.upload(), world.upload()
    world.use(stuck, conversation)
    world.use(fine, conversation)
    world.delete_conversation(conversation)
    # A directory where the file should be: unlink fails, even for root.
    path = world.root / "acme" / stuck
    path.unlink()
    path.mkdir()
    (path / "inner").write_bytes(b"x")

    with caplog.at_level(logging.ERROR):
        report = world.reconcile()

    assert report.deleted == [("acme", fine)] and report.failed == 1
    assert world.rows() == {stuck}  # the row and its stale use stay...
    assert world.uses() == {(stuck, conversation)}
    assert "kept for the next startup" in caplog.text and stuck in caplog.text
    assert str(world.root) not in caplog.text  # no path in the log
    (summary,) = world.audit.list(tenant_id=None, action="attachment.reconciled")
    assert summary.outcome == AuditOutcome.FAILURE and summary.details["failed"] == 1
    # ...so once the file can be removed, the next startup deletes it.
    (path / "inner").unlink()
    path.rmdir()
    path.write_bytes(b"image")
    again = world.reconcile()
    assert again.deleted == [("acme", stuck)] and again.failed == 0
    assert world.rows() == set() and world.uses() == set() and world.stored() == set()


def test_a_database_failure_after_the_file_went_is_finished_next_time(world, monkeypatch):
    conversation = world.conversation()
    a = world.upload()
    world.use(a, conversation)
    world.delete_conversation(conversation)
    real_execute = world.db.execute

    def failing(sql, params=()):
        if sql.startswith("DELETE FROM attachments"):
            raise sqlite3.OperationalError("disk I/O error")
        return real_execute(sql, params)

    monkeypatch.setattr(world.db, "execute", failing)
    with pytest.raises(sqlite3.OperationalError):
        world.reconcile()
    # Rolled back: the row and its use stay, without the file.
    assert world.rows() == {a} and world.uses() == {(a, conversation)}
    assert world.stored() == set()

    monkeypatch.setattr(world.db, "execute", real_execute)
    report = world.reconcile()
    assert report.deleted == [("acme", a)]
    assert world.rows() == set() and world.uses() == set()


# Concurrency --------------------------------------------------------------


def test_a_use_recorded_meanwhile_by_an_existing_conversation_keeps_it(world, monkeypatch):
    deleted, alive = world.conversation(), world.conversation()
    a = world.upload()
    world.use(a, deleted)
    world.delete_conversation(deleted)
    real = module._candidates

    def then_a_run_starts(db, *, after, limit):
        found = real(db, after=after, limit=limit)
        if found and limit > 1:
            # A run of an existing conversation is given the attachment
            # after it was found stale, before it is decided.
            world.use(a, alive)
        return found

    monkeypatch.setattr(module, "_candidates", then_a_run_starts)
    report = world.reconcile()

    assert report.deleted == [] and report.kept == 1
    assert world.rows() == {a} and world.stored() == {a}
    assert world.uses() == {(a, alive)}


# Expiry and purge ---------------------------------------------------------


def test_expiry_and_the_purge_are_unchanged(world):
    alive = world.conversation()
    kept = world.upload()
    world.use(kept, alive)
    old = world.upload()  # used by no conversation: the purge's alone
    expires = world.service.get("acme", kept).expires_at

    world.reconcile()
    assert world.service.get("acme", kept).expires_at == expires
    world.clock.now += timedelta(days=7, seconds=1)
    assert world.reconcile().changed is False  # expiry is not its job
    assert world.rows() == {kept, old}
    assert world.service.purge() == 2  # the purge still deletes both
    assert world.rows() == set() and world.uses() == set()


# Startup ------------------------------------------------------------------


def test_nothing_to_reconcile_creates_nothing(tmp_path):
    db = SQLiteDatabase(tmp_path / "koreai.db")
    try:
        report = reconcile_at_startup(db, attachments_dir="relative/not/checked")
        tables = {row["name"] for row in db.query("SELECT name FROM sqlite_master")}
    finally:
        db.close()
    assert report is not None and not report.changed and report.failed == 0
    assert not {"attachments", "attachment_uses", "conversations"} & tables
    assert not any(path.is_dir() for path in tmp_path.iterdir())  # no directory made


def test_without_conversation_memory_tables_nothing_is_deleted(tmp_path):
    db = SQLiteDatabase(tmp_path / "koreai.db")
    try:
        registry = AttachmentRegistry(db)
        files = AttachmentFiles(tmp_path / "attachments")
        files.prepare()
        service = AttachmentService(
            registry, files, limits=LIMITS, retention=timedelta(days=7), max_per_tenant=10
        )
        record, _ = asyncio.run(
            service.upload(
                tenant_id="acme",
                principal_id="key:abc",
                data=png(),
                filename=None,
                content_type="image/png",
            )
        )
        service.record_use("acme", [record.id], run_id="r1", conversation_id="d" * 32)
        report = reconcile_at_startup(db, attachments_dir=tmp_path / "attachments")
        assert report is not None and not report.changed
        assert registry.exists("acme", record.id)
    finally:
        db.close()


def test_startup_builds_files_for_the_directory_only_when_needed(world, tmp_path):
    conversation = world.conversation()
    a = world.upload()
    world.use(a, conversation)
    world.delete_conversation(conversation)

    report = reconcile_at_startup(world.db, attachments_dir=world.root, audit=world.audit)

    assert report is not None and report.deleted == [("acme", a)]
    assert world.stored() == set()


def test_startup_never_fails(world, caplog):
    conversation = world.conversation()
    a = world.upload()
    world.use(a, conversation)
    world.delete_conversation(conversation)

    with caplog.at_level(logging.ERROR):
        # A relative ATTACHMENTS_DIR cannot be used.
        report = reconcile_at_startup(world.db, attachments_dir="relative", audit=world.audit)

    assert report is None
    assert "could not be reconciled" in caplog.text and "error=ValueError" in caplog.text
    assert world.rows() == {a} and world.uses() == {(a, conversation)}
    (event,) = world.audit.list(tenant_id=None, action="attachment.reconciled")
    assert event.outcome == AuditOutcome.FAILURE and event.details == {"error": "ValueError"}


def test_nothing_of_the_image_is_logged_or_audited(world, caplog):
    conversation = world.conversation()
    a = world.upload(filename="ana-silva-passport.png")
    world.use(a, conversation)
    world.delete_conversation(conversation)
    data = (world.root / "acme" / a).read_bytes()

    with caplog.at_level(logging.DEBUG):
        world.reconcile()

    audited = " ".join(e.model_dump_json() for e in world.audit.store.events)
    for text in (caplog.text, audited):
        assert "ana-silva" not in text and "passport" not in text
        assert data.hex()[:32] not in text
    assert os.listdir(world.root / "acme") == []
