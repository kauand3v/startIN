"""Phase 7.2b: reading a run's images from the attachment store, the image
processing notice, and the attachments' uses (deleted with a conversation)."""

import asyncio
from datetime import timedelta
from unittest import mock

import pytest

from app.core.llm import ImageInput
from app.multimodal import (
    AttachmentFiles,
    AttachmentImages,
    AttachmentRegistry,
    AttachmentService,
    Modality,
    MultimodalSettings,
    image_notice,
)
from app.orchestration import AttachmentUnavailableError, RunAttachment

from .test_attachments import LIMITS, Clock, png


@pytest.fixture
def service(tmp_path):
    from app.core.db import SQLiteDatabase

    db = SQLiteDatabase(tmp_path / "koreai.db")
    files = AttachmentFiles(tmp_path / "attachments")
    files.prepare()
    svc = AttachmentService(
        AttachmentRegistry(db),
        files,
        limits=LIMITS,
        retention=timedelta(days=7),
        max_per_tenant=20,
        clock=Clock(),
    )
    yield svc
    db.close()


def upload(service, tenant="acme", color=(10, 20, 30)):
    record, _ = asyncio.run(
        service.upload(
            tenant_id=tenant,
            principal_id="key:1",
            data=png(color=color),
            filename="secret-plan.png",
            content_type="image/png",
        )
    )
    return record


def ref(record, label="A1"):
    return RunAttachment(
        label=label,
        id=record.id,
        media_type=record.mime_type,
        width=record.width,
        height=record.height,
    )


# -- the loader -------------------------------------------------------------


def test_the_loader_reads_the_stored_images_in_order(service):
    first, second = upload(service), upload(service, color=(200, 0, 0))
    images = asyncio.run(
        AttachmentImages(service).load("acme", [ref(second, "A1"), ref(first, "A2")])
    )
    assert [i.sha256 for i in images] == [second.sha256, first.sha256]
    assert all(isinstance(i, ImageInput) and i.media_type == "image/png" for i in images)
    assert images[0].data == service.files.read("acme", second.id)


def test_the_loader_refuses_a_deleted_expired_or_foreign_attachment(service):
    record = upload(service)
    loader = AttachmentImages(service)
    with pytest.raises(AttachmentUnavailableError, match="A1 was deleted or has expired"):
        asyncio.run(loader.load("globex", [ref(record)]))
    service._clock.now += timedelta(days=8)
    with pytest.raises(AttachmentUnavailableError, match="A1 was deleted or has expired"):
        asyncio.run(loader.load("acme", [ref(record)]))


def test_the_loader_never_sends_a_file_that_is_not_the_stored_image(service, caplog):
    record = upload(service)
    service.files.write("acme", record.id, png(color=(1, 2, 3)))  # replaced behind its back
    with pytest.raises(AttachmentUnavailableError, match="A1 is damaged"):
        asyncio.run(AttachmentImages(service).load("acme", [ref(record)]))
    assert "does not match its record" in caplog.text


def test_the_loader_reports_unavailable_storage(service):
    record = upload(service)
    with (
        mock.patch.object(service.files, "read", side_effect=PermissionError(13, "denied")),
        pytest.raises(AttachmentUnavailableError, match="storage is unavailable"),
    ):
        asyncio.run(AttachmentImages(service).load("acme", [ref(record)]))


# -- the notice -------------------------------------------------------------


def test_the_notice_names_every_destination_and_the_retention():
    settings = MultimodalSettings()
    assert image_notice([], settings) is None
    notice = image_notice(["openai/gpt-4o", "anthropic/claude-sonnet-5-5"], settings)
    assert notice is not None
    assert notice.modality is Modality.IMAGE
    assert notice.providers == ("openai/gpt-4o", "anthropic/claude-sonnet-5-5")
    assert "openai/gpt-4o, anthropic/claude-sonnet-5-5" in notice.text
    assert "for 7 days" in notice.text and "1568 pixels" in notice.text
    assert "does not delete anything a provider received" in notice.text
    one_day = image_notice(["openai/gpt-4o"], MultimodalSettings(attachments_retention_days=1))
    assert one_day is not None and "for 1 day," in one_day.text


def test_the_notice_version_changes_with_its_models_or_text():
    settings = MultimodalSettings()
    base = image_notice(["openai/gpt-4o"], settings)
    same = image_notice(["openai/gpt-4o"], settings)
    more = image_notice(["openai/gpt-4o", "google/gemini-3.8-flash"], settings)
    extra = image_notice(["openai/gpt-4o"], MultimodalSettings(image_notice_extra="ZDR on."))
    assert base is not None and same is not None and more is not None and extra is not None
    assert base.version == same.version
    assert len({base.version, more.version, extra.version}) == 3
    assert extra.text.endswith("ZDR on.")


def test_image_input_settings(monkeypatch):
    assert MultimodalSettings().image_input_max_per_run == 5
    settings = MultimodalSettings.from_env(
        {"IMAGE_INPUT_MAX_PER_RUN": "3", "IMAGE_NOTICE_EXTRA": "x"}
    )
    assert (settings.image_input_max_per_run, settings.image_notice_extra) == (3, "x")
    with pytest.raises(ValueError):
        MultimodalSettings(image_input_max_per_run=21)


# -- uses and conversations -------------------------------------------------


def test_deleting_a_conversation_deletes_the_attachments_its_runs_used(service):
    used, also_used, other_conversation, unused = (upload(service) for _ in range(4))
    foreign = upload(service, tenant="globex")
    service.record_use("acme", [used.id, also_used.id], run_id="r1", conversation_id="c1")
    service.record_use("acme", [used.id], run_id="r2", conversation_id="c1")
    service.record_use("acme", [other_conversation.id], run_id="r3", conversation_id="c2")
    service.record_use("globex", [foreign.id], run_id="r4", conversation_id="c1")

    deleted = asyncio.run(service.delete_for_conversation("acme", "c1"))

    assert sorted(deleted) == sorted([used.id, also_used.id])
    remaining = {record.id for record in service.list("acme")}
    assert remaining == {other_conversation.id, unused.id}
    assert not (service.files.root / "acme" / used.id).exists()
    assert service.list("globex")[0].id == foreign.id  # another tenant's c1 is untouched
    assert service.registry.used_in_conversation("acme", "c1") == []
    assert service.registry.used_in_conversation("globex", "c1") == [foreign.id]
    # Deleting again finds nothing more.
    assert asyncio.run(service.delete_for_conversation("acme", "c1")) == []


def test_an_attachment_deleted_before_its_conversation_is_not_counted(service):
    record = upload(service)
    service.record_use("acme", [record.id], run_id="r1", conversation_id="c1")
    asyncio.run(service.delete("acme", record.id))
    assert service.registry.used_in_conversation("acme", "c1") == []  # uses go with it
    assert asyncio.run(service.delete_for_conversation("acme", "c1")) == []


def test_uses_go_with_expired_attachments(service):
    record = upload(service)
    service.record_use("acme", [record.id], run_id="r1", conversation_id=None)
    service.record_use("acme", [record.id], run_id="r1", conversation_id=None)  # idempotent
    rows = service.registry._db.query("SELECT * FROM attachment_uses")
    assert len(rows) == 1 and rows[0]["conversation_id"] is None
    service._clock.now += timedelta(days=8)
    assert service.purge() == 1
    assert service.registry._db.query("SELECT * FROM attachment_uses") == []


def test_a_file_that_cannot_be_removed_is_left_to_the_purge(service, caplog):
    record = upload(service)
    service.record_use("acme", [record.id], run_id="r1", conversation_id="c1")
    with mock.patch.object(service.files, "delete", side_effect=PermissionError(13, "denied")):
        deleted = asyncio.run(service.delete_for_conversation("acme", "c1"))
    assert deleted == [record.id]
    assert service.list("acme") == []
    assert "the purge will retry" in caplog.text
