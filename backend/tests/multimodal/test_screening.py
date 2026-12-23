"""The image screening: what is checked, what is kept, and what happens when
it cannot be done. The text comes from a stand-in for the OCR engine."""

import asyncio
import io
import json
import random
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image

from app.agents import GuardianAgent, GuardianPolicy
from app.core.db import SQLiteDatabase
from app.multimodal import (
    AttachmentFiles,
    AttachmentNotFoundError,
    AttachmentRegistry,
    AttachmentService,
    ImageRejectedError,
    ImageScreener,
    MediaUnavailableError,
    MultimodalSettings,
    ScreeningUnavailableError,
    build_image_screener,
    ocr,
    screening,
)
from app.multimodal.ocr import OcrError
from app.security import AuditLog, SQLiteAuditStore
from benchmarks.ocr import corpus

KEY = corpus.CREDENTIALS["AWS access key"][1](random.Random(1))  # noqa: S311


class FakeReader:
    """Reads ``text`` in every image, or fails with ``error``."""

    def __init__(self, text="", name="fake 1"):
        self.name = name
        self.text = text
        self.error: Exception | None = None
        self.images: list[Image.Image] = []
        self.closed = False

    async def read(self, *renderings):
        self.images.extend(renderings)
        if self.error is not None:
            raise self.error
        return [self.text, ""]

    async def aclose(self):
        self.closed = True


def encoded(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def screen(reader, data=None, **policy):
    screener = ImageScreener(reader, GuardianAgent(GuardianPolicy(**policy)))
    return asyncio.run(screener.screen(data or encoded(Image.new("RGB", (8, 8)))))


# -- what is checked --------------------------------------------------------


def test_clean_text_has_no_findings():
    result = screen(FakeReader("Quarterly report"))
    assert (result.outcome, result.rules, result.count) == ("no_findings", (), 0)
    assert result.engine == "fake 1"


@pytest.mark.parametrize(
    ("text", "rules", "count"),
    [
        (f"key: {KEY}", ("secret_detected",), 1),
        (f"key: {KEY[:9]} {KEY[9:]}", ("secret_detected",), 1),  # found once repaired
        ("Project AURORA plan", ("blocked_pattern",), 1),
        (f"project aurora {KEY}", ("blocked_pattern", "secret_detected"), 2),
    ],
)
def test_a_finding_blocks_and_names_its_rule_only(text, rules, count):
    result = screen(FakeReader(text), blocked_patterns=["project aurora"])
    assert (result.outcome, result.rules, result.count) == ("blocked", rules, count)
    kept = result.model_dump_json().lower()
    assert "aurora" not in kept and KEY.lower() not in kept and "aws" not in kept


def test_every_reading_is_checked():
    class Two(FakeReader):
        async def read(self, *renderings):
            return ["nothing here", KEY]

    assert screen(Two()).outcome == "blocked"


def test_a_transparent_image_is_read_on_white_on_black_and_without_transparency():
    image = Image.new("RGBA", (2, 1), (255, 255, 255, 0))
    image.putpixel((1, 0), (200, 0, 0, 255))
    reader = FakeReader()
    screen(reader, encoded(image))
    assert [[i.getpixel((x, 0)) for x in (0, 1)] for i in reader.images] == [
        [(255, 255, 255), (200, 0, 0)],
        [(255, 255, 255), (200, 0, 0)],
        [(0, 0, 0), (200, 0, 0)],
    ]
    opaque = FakeReader()
    screen(opaque, encoded(Image.new("RGBA", (2, 1), (1, 2, 3, 255))))
    assert len(opaque.images) == 1


@pytest.mark.parametrize("error", [OcrError("timeout"), RuntimeError(f"cannot read {KEY}")])
def test_an_image_that_cannot_be_read_is_not_screened(error, caplog):
    reader = FakeReader()
    reader.error = error
    with pytest.raises(ScreeningUnavailableError) as caught:
        screen(reader)
    assert caught.value.status_code == 503 and caught.value.retry_after
    assert caught.value.code == "image_screening_unavailable"
    assert KEY not in caplog.text and KEY not in str(caught.value)


def test_a_check_that_fails_is_not_a_result(monkeypatch, caplog):
    def broken(text):
        raise ValueError(text)

    monkeypatch.setattr(screening.ocr_repair, "repair", broken)
    with pytest.raises(ScreeningUnavailableError):
        screen(FakeReader(KEY))
    with pytest.raises(ScreeningUnavailableError):
        screen(FakeReader(), b"not an image")
    assert KEY not in caplog.text


def test_the_policy_changes_with_the_engine_and_the_rules():
    def policy(name="fake 1", **rules):
        return ImageScreener(FakeReader(name=name), GuardianAgent(GuardianPolicy(**rules))).policy

    assert policy() == policy()
    # What does not decide the result does not count.
    assert policy() == policy(max_objective_chars=10)
    others = [policy("fake 2"), policy(blocked_patterns=["x"]), policy(detect_secrets=False)]
    assert len({policy(), *others}) == 4


# -- what is kept -----------------------------------------------------------


@pytest.fixture
def db(tmp_path):
    database = SQLiteDatabase(tmp_path / "k.db")
    yield database
    database.close()


class Store:
    def __init__(self, db, tmp_path, reader):
        self.audit = AuditLog(SQLiteAuditStore(db))
        files = AttachmentFiles(tmp_path / "attachments")
        files.prepare()
        self.reader = reader
        self.now = datetime(2026, 12, 23, tzinfo=UTC)
        self.service = AttachmentService(
            AttachmentRegistry(db),
            files,
            limits=MultimodalSettings().image_limits(),
            retention=timedelta(days=7),
            max_per_tenant=10,
            clock=lambda: self.now,
            screener=self.screener(),
        )

    def screener(self, **policy):
        return ImageScreener(self.reader, GuardianAgent(GuardianPolicy(**policy)), audit=self.audit)

    def upload(self):
        record, _ = asyncio.run(
            self.service.upload(
                tenant_id="acme",
                principal_id="key:1",
                data=encoded(Image.new("RGB", (8, 8))),
                filename=None,
                content_type=None,
            )
        )
        return record

    def require(self, record, **kwargs):
        asyncio.run(
            self.service.require_screened(record, actor="key:2", stage="admission", **kwargs)
        )

    def events(self):
        events = self.audit.list(tenant_id="acme", action="attachment.screened")
        return [(e.actor, e.outcome.value, e.details) for e in reversed(events)]


@pytest.fixture
def store(db, tmp_path):
    return Store(db, tmp_path, FakeReader())


def test_a_result_is_kept_and_not_made_again(store):
    record = store.upload()
    assert record.screening.outcome == "no_findings"
    kept = store.service.get("acme", record.id)
    assert kept.screening == record.screening
    store.require(kept)
    assert len(store.reader.images) == 1
    details = {"stage": "upload", "outcome": "no_findings", "count": 0}
    assert store.events() == [("key:1", "success", details)]


def test_a_blocked_image_is_kept_and_refused(store):
    store.reader.text = KEY
    record = store.upload()
    for _ in range(2):
        with pytest.raises(ImageRejectedError) as caught:
            store.require(store.service.get("acme", record.id), label="image A1")
    assert caught.value.status_code == 422 and caught.value.code == "image_rejected"
    assert caught.value.message == (
        "image A1 was blocked by the image screening (rules: secret_detected)"
    )
    assert asyncio.run(store.service.read("acme", record.id))[1]
    blocked = {"outcome": "blocked", "count": 1, "rules": "secret_detected"}
    refused = ("key:2", "denied", {"stage": "admission"} | blocked)
    assert store.events() == [
        ("key:1", "denied", {"stage": "upload"} | blocked),
        refused,
        refused,
    ]


def test_an_image_not_screened_at_its_upload_is_screened_before_use(store):
    store.reader.error = OcrError("crashed")
    record = store.upload()
    assert record.screening is None and store.service.needs_screening(record)
    with pytest.raises(ScreeningUnavailableError):
        store.require(record)
    store.reader.error = None
    store.require(record)
    assert store.service.get("acme", record.id).screening.outcome == "no_findings"
    unavailable = {"outcome": "unavailable"}
    assert store.events() == [
        ("key:1", "failure", {"stage": "upload"} | unavailable),
        ("key:2", "failure", {"stage": "admission"} | unavailable),
        ("key:2", "success", {"stage": "admission", "outcome": "no_findings", "count": 0}),
    ]


def test_new_rules_screen_the_image_again(store):
    store.reader.text = "Project Aurora"
    record = store.upload()
    assert record.screening.outcome == "no_findings"
    store.service.screener = store.screener(blocked_patterns=["aurora"])
    with pytest.raises(ImageRejectedError):
        store.require(record)
    assert store.service.get("acme", record.id).screening.rules == ("blocked_pattern",)
    # And the other way: an old finding does not outlive the rule that made it.
    store.service.screener = store.screener()
    store.require(store.service.get("acme", record.id))


def test_an_image_whose_result_cannot_be_kept_is_not_used(store, db):
    store.reader.error = OcrError("crashed")
    record = store.upload()
    store.reader.error = None
    db.execute(
        "CREATE TRIGGER full BEFORE UPDATE ON attachments BEGIN SELECT RAISE(ABORT, 'full'); END"
    )
    with pytest.raises(MediaUnavailableError) as caught:
        store.require(record)
    assert caught.value.code == "attachment_storage_unavailable"


def test_an_attachment_deleted_while_it_is_screened_is_not_used(store):
    store.reader.error = OcrError("crashed")
    record = store.upload()
    store.reader.error = None
    data = asyncio.run(store.service.read("acme", record.id))[1]
    asyncio.run(store.service.delete("acme", record.id))
    with pytest.raises(AttachmentNotFoundError):
        store.require(record, data=data)


def test_a_file_that_is_not_the_image_stored_is_not_screened(store):
    store.reader.error = OcrError("crashed")
    record = store.upload()
    store.reader.error = None
    reads = len(store.reader.images)
    store.service.files.write("acme", record.id, encoded(Image.new("RGB", (9, 9))))
    with pytest.raises(MediaUnavailableError, match="damaged"):
        store.require(record)
    assert len(store.reader.images) == reads
    assert store.service.get("acme", record.id).screening is None


def test_the_result_goes_with_the_attachment(store, db):
    deleted, expired = store.upload(), store.upload()
    asyncio.run(store.service.delete("acme", deleted.id))
    store.now += timedelta(days=8)
    assert store.service.purge() == 1
    assert db.query("SELECT * FROM attachments") == []
    assert expired.id != deleted.id
    # No other table holds screenings.
    columns = db.query(
        "SELECT m.name FROM sqlite_master m, pragma_table_info(m.name) c "
        "WHERE m.type = 'table' AND c.name LIKE '%screening%'"
    )
    assert [row["name"] for row in columns] == ["attachments"]


def test_a_database_from_before_the_screening_is_upgraded(tmp_path):
    db = SQLiteDatabase(tmp_path / "old.db")
    db.execute(
        "CREATE TABLE attachments (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, "
        "kind TEXT NOT NULL, filename TEXT, format TEXT NOT NULL, mime_type TEXT NOT NULL, "
        "size_bytes INTEGER NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL, "
        "sha256 TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL, "
        "expires_at TEXT NOT NULL)"
    )
    db.execute(
        "INSERT INTO attachments VALUES ('" + "a" * 32 + "', 'acme', 'image', NULL, 'png', "
        "'image/png', 1, 1, 1, 'x', 'key:1', '2026-12-20T00:00:00+00:00', "
        "'2026-12-30T00:00:00+00:00')"
    )
    store = Store(db, tmp_path, FakeReader())
    old = store.service.get("acme", "a" * 32)
    assert old.screening is None and store.service.needs_screening(old)
    assert store.upload().screening is not None
    AttachmentRegistry(db)  # a second start changes nothing
    db.close()


@pytest.mark.parametrize("kept", ["{", json.dumps({"outcome": "fine"})])
def test_a_kept_result_that_makes_no_sense_is_made_again(store, db, kept):
    record = store.upload()
    db.execute("UPDATE attachments SET screening = ?", (kept,))
    again = store.service.get("acme", record.id)
    assert again.screening is None and store.service.needs_screening(again)


# -- startup ----------------------------------------------------------------


def build(*, production, detect_secrets=True, **settings):
    return build_image_screener(
        MultimodalSettings(**settings),
        GuardianAgent(GuardianPolicy(detect_secrets=detect_secrets)),
        production=production,
    )


@pytest.fixture
def no_engine(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr, "WORKER", tmp_path / "missing.py")


def test_off_is_refused_in_production_and_warned_about_elsewhere(caplog):
    with pytest.raises(ValueError, match="IMAGE_SCREENING=off.*in production"):
        build(production=True, image_screening="off")
    assert build(production=False, image_screening="off") is None
    assert "IMAGE_SCREENING=off: images are given to models without being" in caplog.text


def test_production_needs_the_credential_rules(no_engine, caplog):
    with pytest.raises(ValueError, match="GUARDIAN_DETECT_SECRETS=false.*in production"):
        build(production=True, detect_secrets=False)
    with pytest.raises(ValueError, match="which does not work"):
        build(production=False, detect_secrets=False)
    assert "GUARDIAN_DETECT_SECRETS=false" in caplog.text


@pytest.mark.parametrize("production", [True, False])
def test_an_engine_that_does_not_start_stops_startup(no_engine, production):
    with pytest.raises(ValueError, match=r"pip install '\.\[ocr\]'"):
        build(production=production)
