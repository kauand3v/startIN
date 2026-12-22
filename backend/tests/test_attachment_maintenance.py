"""Attachment retention whatever the flags, over the real backend startup.

The backend is run on one database and attachment directory: first with
image input on (attachments uploaded, some already past their retention,
runs given images in conversations and alone), then with the attachment
flag off (a conversation is deleted), then again with the flags under test.
With the attachment service off (ATTACHMENTS_ENABLED or MULTIMODAL_ENABLED
off), the startup maintenance round deletes the expired attachments and
those only deleted conversations used, keeps every live one, and enables
nothing; while the backend runs, the hourly round does the same. With the
service on, nothing changes: the service purges and reconciles as before."""

import json
import sqlite3
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.db import SQLiteDatabase
from app.main import create_app
from app.memory import ConversationStore
from app.multimodal import maintenance as maintenance_module
from tests.test_attachments_api import URL, png
from tests.test_auth_api import bearer, settings, wait
from tests.test_vision_api import NOTICE, RUNS, VisionWorld, consent, start, uploaded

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
OFF = [
    pytest.param({"multimodal_enabled": True, "memory_enabled": True}, id="attachments-off"),
    pytest.param({"memory_enabled": True}, id="multimodal-off"),
    pytest.param({}, id="memory-off"),
]
ON = {"multimodal_enabled": True, "attachments_enabled": True, "memory_enabled": True}


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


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
    directory = tmp_path / "attachments" / "acme"
    stored = {path.name for path in directory.iterdir()} if directory.exists() else set()
    return attachments, uses, stored


def events(tmp_path, action):
    sql = "SELECT * FROM audit_events WHERE action = ? ORDER BY occurred_at"
    found = rows(tmp_path, sql, (action,))
    for event in found:
        event["details"] = json.loads(event["details"]) if event["details"] else None
    return found


def eventually(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return check()


def with_images(tmp_path, *, expires_in=None):
    """Phase 1: image input on. Uploads two attachments past their 7-day
    retention by the real clock (one a live conversation used while it could)
    and live ones given to runs; ``expires_in`` adds one that expires that
    long from now. Returns the ids."""
    world = VisionWorld(tmp_path)
    now = datetime.now(UTC)
    try:
        with world.client() as c:
            # The service's purge runs once at startup, at the world's clock:
            # let it finish before uploading anything already past its date.
            assert eventually(
                lambda: world.runtime._purge_round is not None and world.runtime._purge_round.done()
            )
            gone = c.post(CONVERSATIONS, headers=bearer(world.alice)).json()["id"]
            alive = c.post(CONVERSATIONS, headers=bearer(world.alice)).json()["id"]
            consent(c, world.alice)
            world.clock.now = now - timedelta(days=7, hours=1)
            expired_alive = uploaded(c, world.alice, filename="ana-silva.jpg")
            expired_idle = uploaded(c, world.alice, png(), filename="b.png", ctype="image/png")
            soon = None
            if expires_in is not None:
                world.clock.now = now - timedelta(days=7) + expires_in
                soon = uploaded(c, world.alice)
            world.clock.now = now
            only_gone = uploaded(c, world.alice)
            shared = uploaded(c, world.alice)
            alone = uploaded(c, world.alice)
            idle = uploaded(c, world.alice)
            for attachments, extra in (
                ([only_gone, shared], {"conversation_id": gone}),
                ([shared], {"conversation_id": alive}),
                ([alone], {}),
            ):
                run = start(c, world.alice, attachments, **extra)
                assert run.status_code == 202, run.text
                assert wait(c, run.json()["id"], bearer(world.alice))["status"] == "completed"
            # A run of the live conversation was given it while it was live.
            world.runtime.attachments.record_use(
                "acme", [expired_alive], run_id="run-before-expiry", conversation_id=alive
            )
        return world.alice, {
            "gone": gone,
            "alive": alive,
            "expired_alive": expired_alive,
            "expired_idle": expired_idle,
            "soon": soon,
            "only_gone": only_gone,
            "shared": shared,
            "alone": alone,
            "idle": idle,
        }
    finally:
        world.db.close()


def delete_conversation(tmp_path, conversation):
    """Phase 2: what DELETE /api/v1/conversations/{id} does with the
    attachment service off: the conversation goes, its attachment uses stay.
    (Done on the database directly: a backend started with the flag off would
    already run its maintenance round, which phase 3 is about.)"""
    db = SQLiteDatabase(tmp_path / "koreai.db")
    try:
        assert ConversationStore(db).delete("acme", conversation)
    finally:
        db.close()


@pytest.mark.parametrize("restart", OFF)
def test_expired_attachments_are_purged_at_startup_with_the_service_off(tmp_path, restart):
    alice, ids = with_images(tmp_path)
    delete_conversation(tmp_path, ids["gone"])
    attachments, uses, stored = state(tmp_path)
    # The gap being closed: past their date, still stored, with the flag off.
    assert {ids["expired_alive"], ids["expired_idle"]} <= attachments & stored

    app = create_app(flags(tmp_path, **restart))
    with TestClient(app) as c:
        maintenance = app.state.attachment_maintenance
        assert maintenance is not None and maintenance.running
        # Done before the first request: the round runs during startup.
        attachments, uses, stored = state(tmp_path)
        listing = c.get(URL, headers=bearer(alice))
        notice = c.get(NOTICE, headers=bearer(alice))
        run = c.post(
            RUNS, json={"objective": "x", "attachments": [ids["idle"]]}, headers=bearer(alice)
        )
        paths = c.get("/openapi.json").json()["paths"]
        runtime = app.state.multimodal
        images = app.state.orchestrator.images
    assert not maintenance.running

    live = {ids["shared"], ids["alone"], ids["idle"]}
    assert attachments == stored == live
    assert uses == {(ids["shared"], ids["alive"]), (ids["alone"], None)}
    (expired,) = events(tmp_path, "attachment.expired")
    assert (expired["actor"], expired["outcome"], expired["tenant_id"]) == (
        "system",
        "success",
        None,
    )
    assert expired["details"] == {"count": 2}
    (deleted,) = events(tmp_path, "attachment.deleted")
    assert deleted["target_id"] == ids["only_gone"]
    assert deleted["details"]["reason"] == "conversation_reconciled"
    for event in events(tmp_path, "attachment.expired") + events(tmp_path, "attachment.deleted"):
        assert "ana-silva" not in json.dumps(event["details"])

    # Maintenance enables nothing: no attachment or vision route, no image input.
    assert listing.status_code == 404 and notice.status_code == 404
    assert run.status_code == 422 and "IMAGE_INPUT_ENABLED" in run.text
    assert not any(path.startswith((URL, "/api/v1/vision")) for path in paths)
    assert runtime is None or runtime.attachments is None
    assert images is None

    # Another startup changes nothing.
    with TestClient(create_app(flags(tmp_path, **restart))):
        pass
    assert state(tmp_path) == (attachments, uses, stored)
    assert len(events(tmp_path, "attachment.expired")) == 1
    assert len(events(tmp_path, "attachment.deleted")) == 1


@pytest.mark.parametrize("restart", OFF)
def test_attachments_expiring_while_the_backend_runs_are_purged_without_restart(
    tmp_path, monkeypatch, restart
):
    alice, ids = with_images(tmp_path, expires_in=timedelta(days=1))
    clock = Clock(datetime.now(UTC))
    monkeypatch.setattr(maintenance_module, "_now", clock)
    monkeypatch.setattr(maintenance_module, "PURGE_INTERVAL_SECONDS", 0.05)

    app = create_app(flags(tmp_path, **restart))
    with TestClient(app):
        assert ids["soon"] in state(tmp_path)[0]  # live at startup
        clock.now += timedelta(days=2)  # the backend keeps running
        assert eventually(lambda: ids["soon"] not in state(tmp_path)[0])
        attachments, _, stored = state(tmp_path)
    assert attachments == stored == {ids["only_gone"], ids["shared"], ids["alone"], ids["idle"]}
    first, second = events(tmp_path, "attachment.expired")
    assert first["details"] == {"count": 2} and second["details"] == {"count": 1}


def test_a_conversation_deleted_with_the_flag_off_loses_its_images_without_restart(
    tmp_path, monkeypatch
):
    alice, ids = with_images(tmp_path)
    monkeypatch.setattr(maintenance_module, "PURGE_INTERVAL_SECONDS", 0.05)

    app = create_app(flags(tmp_path, multimodal_enabled=True, memory_enabled=True))
    with TestClient(app) as c:
        deleted = c.delete(f"{CONVERSATIONS}/{ids['gone']}", headers=bearer(alice))
        assert deleted.status_code == 204
        assert eventually(lambda: ids["only_gone"] not in state(tmp_path)[0])
    attachments, uses, stored = state(tmp_path)
    assert attachments == stored == {ids["shared"], ids["alone"], ids["idle"]}
    assert (ids["shared"], ids["gone"]) not in uses


def test_with_the_service_on_nothing_changes(tmp_path):
    alice, ids = with_images(tmp_path)

    app = create_app(flags(tmp_path, **ON))
    with TestClient(app) as c:
        assert app.state.attachment_maintenance is None  # the service does it
        assert app.state.multimodal.attachments is not None
        # The service's purge runs at once in the background, as before.
        assert eventually(lambda: ids["expired_idle"] not in state(tmp_path)[0])
        listing = c.get(URL, headers=bearer(alice)).json()
        # Deleting a conversation deletes its attachments at once, as before.
        deleted = c.delete(f"{CONVERSATIONS}/{ids['gone']}", headers=bearer(alice))
        attachments, uses, stored = state(tmp_path)
    assert deleted.status_code == 204
    assert {item["id"] for item in listing} == {
        ids["only_gone"],
        ids["shared"],
        ids["alone"],
        ids["idle"],
    }
    # Deleting a conversation with the flag on deletes a shared attachment too.
    assert attachments == stored == {ids["alone"], ids["idle"]}
    (expired,) = events(tmp_path, "attachment.expired")
    assert expired["details"] == {"count": 2}


def test_startup_without_attachment_tables_creates_nothing(tmp_path):
    app = create_app(flags(tmp_path, memory_enabled=True))
    with TestClient(app) as c:
        assert c.get("/health").status_code == 200
        assert app.state.attachment_maintenance.running
    tables = {row["name"] for row in rows(tmp_path, "SELECT name FROM sqlite_master")}
    assert not {"attachments", "attachment_uses"} & tables
    assert not (tmp_path / "attachments").exists()
    assert events(tmp_path, "attachment.expired") == []
