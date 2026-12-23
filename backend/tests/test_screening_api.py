"""The image screening over HTTP (IMAGE_SCREENING): from the upload to the run.

The text of the images comes from a stand-in for the OCR engine, except in the
last tests, which start the real one. Whatever is refused reaches no model."""

import asyncio
import random
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from app.agents import GuardianAgent, GuardianPolicy
from app.main import create_app, default_services
from app.multimodal import (
    ImageScreener,
    MultimodalSettings,
    image_notice,
    reconcile_deleted_conversations,
)
from app.multimodal.ocr import OcrError
from benchmarks.ocr import corpus
from tests.multimodal.test_ocr import draw
from tests.multimodal.test_screening import FakeReader, encoded
from tests.test_attachments_api import URL, upload
from tests.test_auth_api import bearer, settings, wait
from tests.test_vision_api import (  # noqa: F401 (clean_env is a fixture)
    CONSENT,
    NOTICE,
    RUNS,
    VisionWorld,
    clean_env,
    consent,
    default_flags,
    start,
    uploaded,
)

KEY = corpus.CREDENTIALS["GitHub classic"][1](random.Random(1))  # noqa: S311


class ScreenedWorld(VisionWorld):
    def __init__(self, tmp_path, **kwargs):
        super().__init__(tmp_path, **kwargs)
        self.reader = FakeReader()
        self.use_rules()

    def use_rules(self, **policy):
        """As if the server had started with these Guardian rules."""
        self.service.screener = ImageScreener(
            self.reader, GuardianAgent(GuardianPolicy(**policy)), audit=self.audit
        )

    @property
    def service(self):
        return self.runtime.attachments

    def fail(self, on=True):
        self.reader.error = OcrError("timeout") if on else None

    def screened(self):
        return [
            (e.outcome.value, e.actor, e.details["stage"], e.details["outcome"])
            for e in reversed(self.events("attachment.screened"))
        ]


@pytest.fixture
def world(tmp_path):
    w = ScreenedWorld(tmp_path)
    yield w
    w.db.close()


def refusal(answer) -> tuple[int, str]:
    return answer.status_code, answer.json()["code"]


# -- upload -----------------------------------------------------------------


def test_an_image_without_findings_reaches_the_model(world):
    world.reader.text = "Quarterly report"
    with world.client() as c:
        made = upload(c, world.alice).json()
        listed = c.get(URL, headers=bearer(world.alice)).json()
        consent(c, world.alice)
        run = start(c, world.alice, [made["id"]])
        body = wait(c, run.json()["id"], bearer(world.alice))
    assert made["screening"] == {"outcome": "no_findings", "rules": []}
    assert listed == [made]
    assert body["status"] == "completed" and len(world.image_calls()) == 1
    # Read once: the result kept at the upload was used twice.
    assert len(world.reader.images) == 1
    actor = f"key:{world.alice.key.id}"
    assert world.screened() == [("success", actor, "upload", "no_findings")]
    assert world.reader.closed


def test_a_blocked_image_is_kept_visible_and_refused_to_runs(world):
    world.reader.text = f"token {KEY}"
    with world.client() as c:
        made = upload(c, world.alice).json()
        shown = c.get(f"{URL}/{made['id']}/content", headers=bearer(world.alice))
        consent(c, world.alice)
        run = start(c, world.alice, [made["id"]])
        runs = c.get(RUNS, headers=bearer(world.alice)).json()
        deleted = c.delete(f"{URL}/{made['id']}", headers=bearer(world.alice))
    assert made["screening"] == {"outcome": "blocked", "rules": ["secret_detected"]}
    assert shown.status_code == 200 and shown.content
    assert refusal(run) == (422, "image_rejected")
    assert run.json()["detail"] == (
        "image A1 was blocked by the image screening (rules: secret_detected)"
    )
    assert runs == [] and world.provider.calls == []
    assert world.events("attachment.used") == []
    assert deleted.status_code == 204
    assert [event[0] for event in world.screened()] == ["denied", "denied"]


def test_one_blocked_image_keeps_every_image_from_the_model(world):
    world.reader.text = KEY
    with world.client() as c:
        blocked = uploaded(c, world.alice)
        world.reader.text = ""
        clean = uploaded(c, world.alice)
        consent(c, world.alice)
        run = start(c, world.alice, [clean, blocked])
    assert refusal(run) == (422, "image_rejected") and "image A2" in run.json()["detail"]
    assert world.provider.calls == []


# -- admission --------------------------------------------------------------


def test_an_image_that_cannot_be_screened_is_not_used_until_it_is(world):
    world.fail()
    with world.client() as c:
        made = upload(c, world.alice)
        consent(c, world.alice)
        refused = start(c, world.alice, [made.json()["id"]])
        runs = c.get(RUNS, headers=bearer(world.alice)).json()
        assert world.provider.calls == [] and runs == []
        world.fail(False)
        run = start(c, world.alice, [made.json()["id"]])
        wait(c, run.json()["id"], bearer(world.alice))
        now = c.get(f"{URL}/{made.json()['id']}", headers=bearer(world.alice)).json()
    assert made.status_code == 201
    assert made.json()["screening"] == {"outcome": "pending", "rules": []}
    assert refusal(refused) == (503, "image_screening_unavailable")
    assert int(refused.headers["retry-after"]) > 0
    assert run.status_code == 202 and len(world.image_calls()) == 1
    assert now["screening"]["outcome"] == "no_findings"
    assert [event[::2] for event in world.screened()] == [
        ("failure", "upload"),
        ("failure", "admission"),
        ("success", "admission"),
    ]


def test_new_rules_apply_to_images_already_uploaded(world):
    world.reader.text = "Project Aurora"
    with world.client() as c:
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        world.use_rules(blocked_patterns=["aurora"])
        pending = c.get(f"{URL}/{photo}", headers=bearer(world.alice)).json()
        run = start(c, world.alice, [photo])
        blocked = c.get(f"{URL}/{photo}", headers=bearer(world.alice)).json()
    assert pending["screening"]["outcome"] == "pending"
    assert refusal(run) == (422, "image_rejected") and "blocked_pattern" in run.json()["detail"]
    assert blocked["screening"] == {"outcome": "blocked", "rules": ["blocked_pattern"]}
    assert world.provider.calls == []


def test_a_result_that_cannot_be_recorded_refuses_the_run(world):
    world.fail()
    with world.client() as c:
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        world.fail(False)
        with mock.patch.object(world.service.registry, "set_screening", side_effect=OSError):
            run = start(c, world.alice, [photo])
        runs = c.get(RUNS, headers=bearer(world.alice)).json()
    assert refusal(run) == (503, "attachment_storage_unavailable")
    assert runs == [] and world.provider.calls == []


def test_screening_at_admission_takes_a_media_slot(tmp_path):
    world = ScreenedWorld(tmp_path, max_active=1)
    try:
        with world.client() as c:
            screened = uploaded(c, world.alice)
            world.fail()
            pending = uploaded(c, world.alice)
            world.fail(False)
            consent(c, world.alice)
            with world.runtime.slots.acquire("globex"):
                busy = start(c, world.alice, [pending])
                ready = start(c, world.alice, [screened])
        assert refusal(busy) == (429, "too_many_media_requests")
        assert ready.status_code == 202
    finally:
        world.db.close()


def test_the_screening_comes_after_every_other_check(world):
    world.fail()
    with world.client() as c:
        photo = uploaded(c, world.alice)
        reads = len(world.reader.images)
        assert refusal(start(c, world.alice, [photo])) == (428, "consent_required")
        consent(c, world.bob)
        assert refusal(start(c, world.bob, [photo])) == (404, "attachment_not_found")
    assert len(world.reader.images) == reads


# -- the run ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "error", "event"),
    [
        (
            lambda w: w.use_rules(blocked_patterns=["aurora"]),
            "attachment A1 was blocked by the image screening (rules: blocked_pattern)",
            ("denied", "system", "run", "blocked"),
        ),
        (
            lambda w: (w.use_rules(blocked_patterns=["x"]), w.fail()),
            "attachment A1 could not be screened",
            ("failure", "system", "run", "unavailable"),
        ),
        (
            lambda w: (
                w.use_rules(blocked_patterns=["x"]),
                setattr(w.service.registry, "set_screening", mock.Mock(side_effect=OSError)),
            ),
            "the screening of attachment A1 could not be recorded",
            ("success", "system", "run", "no_findings"),
        ),
    ],
)
def test_the_run_checks_again_before_any_model_is_called(world, change, error, event):
    """Admitted, then something changes before the run loads its images."""
    world.reader.text = "Project Aurora"
    record_use = world.service.record_use

    def then_change(*args, **kwargs):
        record_use(*args, **kwargs)
        change(world)

    with world.client() as c, mock.patch.object(world.service, "record_use", then_change):
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        run = start(c, world.alice, [photo])
        body = wait(c, run.json()["id"], bearer(world.alice))
        trace = c.get(f"{RUNS}/{body['id']}/trace", headers=bearer(world.alice)).json()
    assert run.status_code == 202
    assert body["status"] == "failed" and body["error"] == f"images not sent: {error}"
    assert world.provider.calls == []
    assert world.screened()[-1] == event
    (images,) = [span for span in trace["spans"] if span["name"] == "images"]
    assert images["status"] == "error"


def test_resuming_a_run_screens_its_images_with_the_rules_in_use(world):
    world.reader.text = "Project Aurora"
    world.provider.fail = True
    with world.client() as c:
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        run = start(c, world.alice, [photo])
        failed = wait(c, run.json()["id"], bearer(world.alice))
        calls = len(world.provider.calls)
        world.use_rules(blocked_patterns=["aurora"])
        resumed = c.post(f"{RUNS}/{failed['id']}/resume", headers=bearer(world.alice))
    assert failed["status"] == "failed"
    assert refusal(resumed) == (422, "image_rejected")
    assert len(world.provider.calls) == calls


# -- what is kept -----------------------------------------------------------


def test_the_text_of_an_image_is_kept_nowhere(world, tmp_path, caplog):
    """Not in an answer, a log, a trace, the audit log or the database."""
    caplog.set_level("DEBUG")
    world.reader.text = f"BLUEPRINT-OF-AURORA {KEY}"
    answers = []
    with world.client() as c:
        blocked = upload(c, world.alice)
        consent(c, world.alice)
        answers += [blocked, start(c, world.alice, [blocked.json()["id"]])]
        world.reader.text = "BLUEPRINT-OF-AURORA"
        clean = upload(c, world.alice)
        run = start(c, world.alice, [clean.json()["id"]])
        wait(c, run.json()["id"], bearer(world.alice))
        world.reader.error = RuntimeError(f"cannot read BLUEPRINT-OF-AURORA {KEY}")
        answers += [clean, run, upload(c, world.alice)]
        for path in (URL, RUNS, f"{RUNS}/{run.json()['id']}", f"{RUNS}/{run.json()['id']}/trace"):
            answers.append(c.get(path, headers=bearer(world.alice)))
    kept = [answer.text for answer in answers]
    kept.append(caplog.text)
    kept += [event.model_dump_json() for event in world.audit.list(tenant_id="acme")]
    world.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    files = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert any(path.name.endswith(".db") for path in files)
    kept += [path.read_bytes().decode("latin-1") for path in files]
    assert len(world.events("attachment.screened")) == 4
    for text in ("BLUEPRINT", KEY, KEY[4:20]):
        assert not [entry for entry in kept if text in entry], text


def test_the_result_goes_with_a_deleted_conversation(world):
    with world.client() as c:
        conversation = c.post("/api/v1/conversations", json={}, headers=bearer(world.alice)).json()
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        run = start(c, world.alice, [photo], conversation_id=conversation["id"])
        wait(c, run.json()["id"], bearer(world.alice))
    assert world.db.query("SELECT screening FROM attachments")[0]["screening"]
    # Deleted while attachments were off: the reconciliation removes the image.
    world.conversations.delete("acme", conversation["id"])
    reconcile_deleted_conversations(world.db, world.service.files)
    assert world.db.query("SELECT * FROM attachments") == []


# -- off, and startup -------------------------------------------------------


def test_without_screening_nothing_changes(tmp_path):
    world = VisionWorld(tmp_path)
    try:
        with world.client() as c:
            made = upload(c, world.alice).json()
            consent(c, world.alice)
            run = start(c, world.alice, [made["id"]])
            wait(c, run.json()["id"], bearer(world.alice))
            listed = c.get(URL, headers=bearer(world.alice)).json()
        assert "screening" not in made and listed == [made]
        assert run.status_code == 202 and len(world.image_calls()) == 1
        assert world.events("attachment.screened") == []
        (row,) = world.db.query("SELECT screening FROM attachments")
        assert row["screening"] is None
    finally:
        world.db.close()


def test_the_notice_says_whether_images_are_screened():
    on = image_notice(["openai/gpt-4o"], MultimodalSettings())
    off = image_notice(["openai/gpt-4o"], MultimodalSettings(image_screening="off"))
    assert "is read on this server" in on.text and "can miss text" in on.text
    assert "is read on this server" not in off.text
    assert on.version != off.version


def test_the_api_is_unchanged_while_the_flags_are_off():
    spec = create_app(settings()).openapi()
    assert not [path for path in spec["paths"] if "attachments" in path or "vision" in path]
    assert "ScreeningResponse" not in spec["components"]["schemas"]


def test_images_are_screened_unless_switched_off(tmp_path, clean_env):  # noqa: F811
    """With the real engine, from the environment to the refusal."""
    clean_env.setenv("DEFAULT_MODEL", "openai/gpt-4o")
    clean_env.setenv("OPENAI_API_KEY", "sk-test")
    clean_env.delenv("IMAGE_SCREENING")
    app = create_app(default_flags(tmp_path, image_input_enabled=True))
    headers = {"Authorization": f"Bearer {'k' * 40}", "X-Tenant-ID": "acme"}

    def send(c, image):
        files = {"file": ("a.png", encoded(image), "image/png")}
        return c.post(URL, files=files, headers=headers).json()

    with TestClient(app) as c:
        engine = app.state.multimodal.attachments.screener.reader
        process = engine._process
        clean = send(c, draw("Quarterly report"))
        blocked = send(c, draw(f"export TOKEN={KEY}"))
        version = c.get(NOTICE, headers=headers).json()["version"]
        c.post(CONSENT, json={"notice_version": version}, headers=headers)
        run = c.post(RUNS, json={"objective": "o", "attachments": [blocked["id"]]}, headers=headers)
    assert clean["screening"]["outcome"] == "no_findings"
    assert blocked["screening"] == {"outcome": "blocked", "rules": ["secret_detected"]}
    assert refusal(run) == (422, "image_rejected")
    assert process.poll() is not None  # stopped with the server


def test_the_engine_is_not_started_without_image_input(tmp_path, clean_env):  # noqa: F811
    clean_env.delenv("IMAGE_SCREENING")
    services = default_services(default_flags(tmp_path))
    try:
        assert services.multimodal.attachments.screener is None
    finally:
        asyncio.run(services.close())


def test_production_does_not_start_without_screening(tmp_path, clean_env):  # noqa: F811
    clean_env.setenv("DEFAULT_MODEL", "openai/gpt-4o")
    clean_env.setenv("OPENAI_API_KEY", "sk-test")
    flags = default_flags(tmp_path, image_input_enabled=True)
    flags.environment = "production"  # the shared key of the tests is refused there
    with pytest.raises(ValueError, match="IMAGE_SCREENING=off"):
        default_services(flags)
