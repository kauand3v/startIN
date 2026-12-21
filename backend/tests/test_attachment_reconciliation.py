"""Attachments of conversations deleted while ATTACHMENTS_ENABLED is off are
removed at the next startup, whatever the flags then.

The backend is restarted on the same database and attachment directory:
first with image input on (runs are given images, in conversations and
alone), then with the attachment flag off (a conversation is deleted, and
its images stay, since the attachment store is not built), then again with
the flags under test: the startup reconciliation deletes the images only
deleted conversations used, and keeps everything else."""

import sqlite3
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_attachments_api import URL, png
from tests.test_auth_api import bearer, settings, wait
from tests.test_vision_api import VisionWorld, consent, start, uploaded

CONVERSATIONS = "/api/v1/conversations"
ENV_KEYS = (
    "STT_MODEL",
    "ATTACHMENTS_DIR",
    "TENANT_PERMISSIONS_PATH",
    "DEFAULT_MODEL",
    "FALLBACK_MODEL",
    "MODEL_ROUTES",
    "VISION_MODELS",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "CACHE_BACKEND",
    "SLACK_BOT_TOKEN",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("MEDIA_TMP_DIR", str(tmp_path / "media"))


def flags(tmp_path, **values):
    return settings(sqlite_path=str(tmp_path / "koreai.db"), tools_enabled=False, **values)


def rows(tmp_path, sql, params=()):
    with sqlite3.connect(tmp_path / "koreai.db") as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(sql, params)]


def state(tmp_path):
    attachments = {row["id"] for row in rows(tmp_path, "SELECT id FROM attachments")}
    uses = {
        (row["attachment_id"], row["conversation_id"])
        for row in rows(tmp_path, "SELECT attachment_id, conversation_id FROM attachment_uses")
    }
    stored = {path.name for path in (tmp_path / "attachments" / "acme").iterdir()}
    return attachments, uses, stored


def events(tmp_path, action):
    sql = "SELECT * FROM audit_events WHERE action = ? ORDER BY occurred_at"
    return rows(tmp_path, sql, (action,))


def with_images(tmp_path):
    """Phase 1: image input on. Returns the ids of what it made."""
    world = VisionWorld(tmp_path)
    # The restarted backend expires attachments by the real clock (its startup
    # purge, with the flag on): upload at the real time too, not at the
    # world's fixed date, or the images would expire a week after that date.
    world.clock.now = datetime.now(UTC)
    try:
        with world.client() as c:
            gone = c.post(CONVERSATIONS, headers=bearer(world.alice)).json()["id"]
            alive = c.post(CONVERSATIONS, headers=bearer(world.alice)).json()["id"]
            only_gone = uploaded(c, world.alice, filename="ana-silva.jpg")
            shared = uploaded(c, world.alice, png(), filename="b.png", ctype="image/png")
            alone = uploaded(c, world.alice)
            idle = uploaded(c, world.alice)
            consent(c, world.alice)
            for attachments, extra in (
                ([only_gone, shared], {"conversation_id": gone}),
                ([shared], {"conversation_id": alive}),
                ([alone], {}),
            ):
                run = start(c, world.alice, attachments, **extra)
                assert run.status_code == 202, run.text
                assert wait(c, run.json()["id"], bearer(world.alice))["status"] == "completed"
        return world.alice, {
            "gone": gone,
            "alive": alive,
            "only_gone": only_gone,
            "shared": shared,
            "alone": alone,
            "idle": idle,
        }
    finally:
        world.db.close()


@pytest.mark.parametrize(
    "restart",
    [
        pytest.param({"multimodal_enabled": True, "memory_enabled": True}, id="attachments-off"),
        pytest.param({"memory_enabled": True}, id="multimodal-off"),
        pytest.param({}, id="memory-off"),
        pytest.param(
            {"multimodal_enabled": True, "attachments_enabled": True, "memory_enabled": True},
            id="attachments-on",
        ),
    ],
)
def test_a_conversation_deleted_with_the_flag_off_loses_its_images_at_next_startup(
    tmp_path, restart
):
    alice, ids = with_images(tmp_path)
    headers = bearer(alice)

    # Phase 2: the attachment flag is turned off, then the conversation deleted.
    with TestClient(create_app(flags(tmp_path, multimodal_enabled=True, memory_enabled=True))) as c:
        deleted = c.delete(f"{CONVERSATIONS}/{ids['gone']}", headers=headers)
        listing = c.get(URL, headers=headers)
    assert deleted.status_code == 204 and listing.status_code == 404
    attachments, uses, stored = state(tmp_path)
    # The problem being fixed: the conversation is gone, its images are not.
    assert ids["only_gone"] in attachments and ids["only_gone"] in stored
    assert (ids["only_gone"], ids["gone"]) in uses

    # Phase 3: the next startup reconciles, whatever the flags.
    app = create_app(flags(tmp_path, **restart))
    with TestClient(app) as c:
        listing = c.get(URL, headers=headers)
        paths = c.get("/openapi.json").json()["paths"]
        runtime = app.state.multimodal
        images = app.state.orchestrator.images

    attachments, uses, stored = state(tmp_path)
    assert attachments == stored == {ids["shared"], ids["alone"], ids["idle"]}
    assert uses == {(ids["shared"], ids["alive"]), (ids["alone"], None)}
    (event,) = events(tmp_path, "attachment.deleted")
    assert (event["tenant_id"], event["actor"]) == ("acme", "system")
    assert event["target_id"] == ids["only_gone"]
    assert "conversation_reconciled" in event["details"] and ids["gone"] in event["details"]
    assert "ana-silva" not in event["details"]
    (summary,) = events(tmp_path, "attachment.reconciled")
    assert summary["outcome"] == "success" and summary["tenant_id"] is None

    # Cleanup enables nothing: the routes exist only with the flag on.
    if restart.get("attachments_enabled"):
        assert listing.status_code == 200
    else:
        assert listing.status_code == 404
        assert not any(path.startswith(URL) for path in paths)
        assert runtime is None or runtime.attachments is None
        assert images is None

    # Phase 4: another startup changes nothing.
    with TestClient(create_app(flags(tmp_path, **restart))):
        pass
    assert state(tmp_path) == (attachments, uses, stored)
    assert len(events(tmp_path, "attachment.deleted")) == 1
    assert len(events(tmp_path, "attachment.reconciled")) == 1


def test_startup_with_nothing_to_reconcile_creates_no_attachment_directory(tmp_path):
    with TestClient(create_app(flags(tmp_path, memory_enabled=True))) as c:
        assert c.get("/health").status_code == 200
    assert not (tmp_path / "attachments").exists()
    assert events(tmp_path, "attachment.reconciled") == []
