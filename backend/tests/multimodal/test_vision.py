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
    ConsentRegistry,
    InMemoryConsentStore,
    Modality,
    MultimodalSettings,
    image_notice,
)
from app.multimodal.vision import endpoint_host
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


NOTICE = image_notice(["openai/gpt-4o"], MultimodalSettings())


def loader(service, notice=NOTICE) -> AttachmentImages:
    return AttachmentImages(
        service, consents=ConsentRegistry(InMemoryConsentStore()), notice=lambda: notice
    )


def ref(record, label="A1"):
    return RunAttachment(
        label=label,
        id=record.id,
        media_type=record.mime_type,
        width=record.width,
        height=record.height,
    )


# -- the loader -------------------------------------------------------------


def test_images_may_be_sent_only_while_the_notice_is_accepted(service):
    consents = ConsentRegistry(InMemoryConsentStore())
    current = {"notice": NOTICE}
    images = AttachmentImages(service, consents=consents, notice=lambda: current["notice"])
    assert not images.may_send("acme", "key:1")
    consents.accept(tenant_id="acme", principal_id="key:1", notice=NOTICE)
    assert images.may_send("acme", "key:1")
    assert not images.may_send("globex", "key:1") and not images.may_send("acme", "key:2")
    assert not images.may_send("acme", None)
    consents.revoke(tenant_id="acme", principal_id="key:1", modality=Modality.IMAGE)
    assert not images.may_send("acme", "key:1")
    consents.accept(tenant_id="acme", principal_id="key:1", notice=NOTICE)
    current["notice"] = None  # no model sees images any more
    assert not images.may_send("acme", "key:1")
    current["notice"] = NOTICE
    with mock.patch.object(consents, "has_accepted", side_effect=RuntimeError("db down")):
        assert not images.may_send("acme", "key:1")  # cannot tell: not sent


def test_the_loader_reads_the_stored_images_in_order(service):
    first, second = upload(service), upload(service, color=(200, 0, 0))
    images = asyncio.run(loader(service).load("acme", [ref(second, "A1"), ref(first, "A2")]))
    assert [i.sha256 for i in images] == [second.sha256, first.sha256]
    assert all(isinstance(i, ImageInput) and i.media_type == "image/png" for i in images)
    assert images[0].data == service.files.read("acme", second.id)


def test_the_loader_refuses_a_deleted_expired_or_foreign_attachment(service):
    record = upload(service)
    images = loader(service)
    with pytest.raises(AttachmentUnavailableError, match="A1 was deleted or has expired"):
        asyncio.run(images.load("globex", [ref(record)]))
    service._clock.now += timedelta(days=8)
    with pytest.raises(AttachmentUnavailableError, match="A1 was deleted or has expired"):
        asyncio.run(images.load("acme", [ref(record)]))


def test_the_loader_never_sends_a_file_that_is_not_the_stored_image(service, caplog):
    record = upload(service)
    service.files.write("acme", record.id, png(color=(1, 2, 3)))  # replaced behind its back
    with pytest.raises(AttachmentUnavailableError, match="A1 is damaged"):
        asyncio.run(loader(service).load("acme", [ref(record)]))
    assert "does not match its record" in caplog.text


def test_the_loader_reports_unavailable_storage(service):
    record = upload(service)
    with (
        mock.patch.object(service.files, "read", side_effect=PermissionError(13, "denied")),
        pytest.raises(AttachmentUnavailableError, match="storage is unavailable"),
    ):
        asyncio.run(loader(service).load("acme", [ref(record)]))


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


def test_the_notice_names_the_endpoints_and_changes_with_them():
    settings = MultimodalSettings()
    hosts = {"openai": "api.openai.com", "anthropic": "api.anthropic.com"}
    notice = image_notice(["openai/gpt-4o", "openai/gpt-4.1"], settings, endpoints=hosts)
    assert notice is not None
    assert "They are reached at api.openai.com (openai)." in notice.text
    assert "anthropic" not in notice.text  # only the providers it lists
    proxied = image_notice(
        ["openai/gpt-4o", "openai/gpt-4.1"],
        settings,
        endpoints=hosts | {"openai": endpoint_host("https://u:secret@gw.example:8443/v1")},
    )
    assert proxied is not None and proxied.version != notice.version
    assert "gw.example:8443 (openai)" in proxied.text and "secret" not in proxied.text
    assert endpoint_host("https://api.openai.com/v1") == "api.openai.com"
    assert endpoint_host("http://ollama:11434") == "ollama:11434"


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


def test_the_notice_separates_the_images_from_what_is_derived_from_them():
    settings = MultimodalSettings()
    hosts = {"openai": "api.openai.com", "anthropic": "api.anthropic.com"}
    reviewer = ["anthropic/claude-sonnet-5-5"]
    notice = image_notice(["openai/gpt-4o"], settings, hosts, reviewer_models=reviewer)
    assert notice is not None
    # Who receives the images themselves: the agents' models, and only them.
    assert notice.providers == ("openai/gpt-4o",)
    images, _, derived = notice.text.partition("Only those models receive the images themselves.")
    assert "openai/gpt-4o" in images and "api.openai.com (openai)" in images
    assert "anthropic" not in images
    # Who receives what is derived from them.
    assert "Information derived from the images" in derived
    assert "is also sent, without the images, to the Reviewer" in derived
    assert (
        "(with one of these models: anthropic/claude-sonnet-5-5; reached at "
        "api.anthropic.com (anthropic))"
    ) in derived
    assert "to the models of its later runs" in derived
    assert "including models not named here" in derived
    assert (
        "Neither the Reviewer nor later runs automatically receive the original images."
    ) in derived


def test_the_notice_version_changes_with_the_reviewer():
    settings = MultimodalSettings()
    hosts = {"openai": "api.openai.com"}

    def version(reviewer_models, endpoints=hosts):
        notice = image_notice(
            ["ollama/llava"], settings, endpoints, reviewer_models=reviewer_models
        )
        assert notice is not None
        return notice.version

    versions = {
        version(["openai/gpt-4o"]),
        version(["openai/gpt-4.1"]),
        version(["openai/gpt-4o"], {"openai": "gw.example"}),
        version([]),  # a Reviewer whose models are not known
        version(None),  # results are not reviewed
    }
    assert len(versions) == 5


def test_the_notice_without_a_reviewer_names_none():
    notice = image_notice(["openai/gpt-4o"], MultimodalSettings())
    assert notice is not None and "Reviewer" not in notice.text
    assert "Later runs do not automatically receive the original images." in notice.text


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


def test_uses_recorded_while_deleting_are_deleted_too(service):
    first, joined = upload(service), upload(service)
    service.record_use("acme", [first.id], run_id="r1", conversation_id="c1")
    real_delete = service.files.delete
    calls = []

    def a_run_joins_meanwhile(tenant_id, attachment_id):
        # A run of c1 admitted while the first file was being removed.
        calls.append(attachment_id)
        if len(calls) == 1:
            service.record_use("acme", [joined.id], run_id="r2", conversation_id="c1")
        real_delete(tenant_id, attachment_id)

    with mock.patch.object(service.files, "delete", side_effect=a_run_joins_meanwhile):
        deleted = asyncio.run(service.delete_for_conversation("acme", "c1"))
    assert deleted == [first.id, joined.id]
    assert service.list("acme") == []
    assert service.registry.used_in_conversation("acme", "c1") == []


def test_a_stale_use_is_dropped_and_endless_additions_give_up(service):
    # A use whose attachment row is gone (written by hand here) is dropped.
    service.registry._db.execute(
        "INSERT INTO attachment_uses VALUES (?, 'acme', 'r1', 'c1', '2026-12-18T12:00:00+00:00')",
        ("f" * 32,),
    )
    assert asyncio.run(service.delete_for_conversation("acme", "c1")) == []
    assert service.registry.used_in_conversation("acme", "c1") == []

    service.record_use("acme", [upload(service).id], run_id="r0", conversation_id="c2")

    def another_one_every_time(tenant_id, attachment_id):
        service.record_use("acme", [upload(service).id], run_id=attachment_id, conversation_id="c2")

    with (
        mock.patch.object(service.files, "delete", side_effect=another_one_every_time),
        pytest.raises(RuntimeError, match="kept being added"),
    ):
        asyncio.run(service.delete_for_conversation("acme", "c2"))
