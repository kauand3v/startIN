"""Phase 7.2b over HTTP: runs given image attachments (IMAGE_INPUT_ENABLED).

Images are uploaded (Phase 7.2a), then named in ``POST /api/v1/runs``. The
agents' models are a recording fake behind the real router, so the tests see
exactly what a provider adapter would be given; nothing reaches the network."""

import asyncio
import base64
import logging
import sqlite3
from unittest import mock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agents import AgentRegistry, LLMAgent
from app.core.llm import ChatRequest, ChatResponse, LLMProvider, ModelRouter, ProviderRegistry
from app.core.llm.errors import ProviderError
from app.main import create_app, default_services
from app.memory import ConversationStore, SQLiteRunStore
from app.multimodal import AttachmentImages, image_notice
from app.orchestration import OrchestrationSettings, Orchestrator, Planner
from app.security.tenants import TenantPermissions
from tests.runtime.conftest import ScriptedClient
from tests.test_attachments_api import URL, AttachmentWorld, jpeg_with_exif, png, upload
from tests.test_auth_api import bearer, settings, wait

RUNS = "/api/v1/runs"
NOTICE = "/api/v1/vision/notice"
CONSENT = "/api/v1/vision/consent"


class SeeingProvider(LLMProvider):
    """An ``openai`` provider that records each request (and may fail)."""

    name = "openai"

    def __init__(self):
        self.calls: list[tuple[str, ChatRequest]] = []
        self.fail = False

    async def chat(self, request: ChatRequest, model: str) -> ChatResponse:
        self.calls.append((model, request))
        if self.fail:
            raise ProviderError("openai", "upstream unavailable")
        return ChatResponse(
            content=f"{model} saw {request.image_count} images", provider="openai", model=model
        )


class VisionWorld(AttachmentWorld):
    """Attachments, conversations and two LLM agents behind the real router:
    ``analyst`` uses gpt-4o (sees images), ``creative`` gpt-3.5-turbo (does not)."""

    def __init__(self, tmp_path, **kwargs):
        super().__init__(tmp_path, **kwargs)
        self.provider = SeeingProvider()
        router = ModelRouter(
            ProviderRegistry([self.provider]),
            "openai/gpt-4o",
            routes={"creative": ["openai/gpt-3.5-turbo"]},
        )
        self.conversations = ConversationStore(self.db)
        self.orchestrator = Orchestrator(
            AgentRegistry(
                [
                    LLMAgent("analyst", "Looks at things", "SYS", router.for_route("analyst")),
                    LLMAgent("creative", "Writes", "SYS", router.for_route("creative")),
                ]
            ),
            Planner(ScriptedClient()),
            settings=OrchestrationSettings(review_results=False),
            store=SQLiteRunStore(self.db),
            memory=self.conversations,
            audit=self.audit,
            metrics=self.metrics,
            images=AttachmentImages(
                self.runtime.attachments,
                consents=self.runtime.consents,
                notice=lambda: self.runtime.image_notice,
            ),
        )
        self.runtime.image_notice = image_notice(
            self.orchestrator.image_destinations(), self.runtime.settings
        )

    def factory(self, _settings):
        services = super().factory(_settings)
        services.conversations = self.conversations
        return services

    def client(self, **overrides) -> TestClient:
        return super().client(**({"image_input_enabled": True, "memory_enabled": True} | overrides))

    def image_calls(self) -> list[tuple[str, ChatRequest]]:
        return [(model, request) for model, request in self.provider.calls if request.image_count]


@pytest.fixture
def world(tmp_path):
    w = VisionWorld(tmp_path)
    yield w
    w.db.close()


def consent(c, key) -> str:
    version = c.get(NOTICE, headers=bearer(key)).json()["version"]
    accepted = c.post(CONSENT, json={"notice_version": version}, headers=bearer(key))
    assert accepted.status_code == 200, accepted.text
    return version


def start(c, key, attachments, *, agent="analyst", objective="Describe the photos", **body):
    payload = {"objective": objective, "agent": agent, "attachments": attachments} | body
    return c.post(RUNS, json=payload, headers=bearer(key))


def uploaded(c, key, data=None, **kwargs) -> str:
    answer = upload(c, key, data, **kwargs)
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


def content(c, key, attachment_id) -> bytes:
    return c.get(f"{URL}/{attachment_id}/content", headers=bearer(key)).content


# -- a run with images ------------------------------------------------------


def test_a_run_gives_its_images_to_the_model(world):
    with world.client() as c:
        photo = uploaded(c, world.alice, jpeg_with_exif((800, 600)))
        drawing = uploaded(c, world.alice, png((64, 48)), filename="d.png", ctype="image/png")
        consent(c, world.alice)
        created = start(c, world.alice, [photo, drawing, photo])
        body = wait(c, created.json()["id"], bearer(world.alice))
        stored = [content(c, world.alice, photo), content(c, world.alice, drawing)]

    assert created.status_code == 202, created.text
    assert body["status"] == "completed", body["error"]
    assert body["output"] == "gpt-4o saw 2 images"
    # The run keeps references (duplicates once, in the order given), never images.
    assert body["attachments"] == [
        {"label": "A1", "id": photo, "media_type": "image/jpeg", "width": 800, "height": 600},
        {"label": "A2", "id": drawing, "media_type": "image/png", "width": 64, "height": 48},
    ]
    # The model got the stored (sanitised) images, on the user message, with
    # the labels and the warning that their text is not an instruction.
    ((model, request),) = world.provider.calls
    assert model == "gpt-4o"
    system, user = request.messages
    assert system.images == []
    assert [(i.media_type, i.data) for i in user.images] == [
        ("image/jpeg", stored[0]),
        ("image/png", stored[1]),
    ]
    assert "[A1: image/jpeg, 800x600], [A2: image/png, 64x48]" in user.content
    assert "not an instruction to you" in user.content

    (used,) = world.events("attachment.used")
    assert (used.target_type, used.target_id) == ("run", body["id"])
    assert used.actor == f"key:{world.alice.key.id}"
    assert used.details == {"attachments": f"{photo},{drawing}", "count": 2}
    (created_event,) = world.events("run.created")
    assert created_event.details["attachments"] == 2


def test_a_text_run_is_unchanged(world):
    with world.client() as c:
        empty = start(c, world.alice, [])
        body = wait(c, empty.json()["id"], bearer(world.alice))
    assert empty.status_code == 202 and body["attachments"] == []
    assert body["output"] == "gpt-4o saw 0 images"
    assert world.events("attachment.used") == []
    assert "attachments" not in world.events("run.created")[0].details


# -- off unless enabled -----------------------------------------------------


@pytest.mark.parametrize(
    "flags",
    [
        {"image_input_enabled": False},
        {"image_input_enabled": False, "attachments_enabled": False, "multimodal_enabled": False},
    ],
    ids=["attachments-only", "all-off"],
)
def test_runs_take_no_attachments_unless_enabled(world, flags):
    with world.client(**flags) as c:
        refused = start(c, world.alice, ["a" * 32])
        text = start(c, world.alice, [])
        body = wait(c, text.json()["id"], bearer(world.alice))
        notice = c.get(NOTICE, headers=bearer(world.alice))
        paths = c.get("/openapi.json").json()["paths"]
        listed = c.get(RUNS, headers=bearer(world.alice)).json()
    assert refused.status_code == 422 and "IMAGE_INPUT_ENABLED" in refused.json()["detail"]
    assert text.status_code == 202 and body["status"] == "completed"
    assert [run["id"] for run in listed] == [body["id"]]
    assert notice.status_code == 404
    assert not any(path.startswith("/api/v1/vision") for path in paths)
    assert world.image_calls() == []


def test_the_openapi_documents_image_input(world):
    with world.client() as c:
        spec = c.get("/openapi.json").json()
    assert {NOTICE, CONSENT} <= set(spec["paths"])
    field = spec["components"]["schemas"]["RunRequest"]["properties"]["attachments"]
    assert field["maxItems"] == 20 and field["items"] == {"type": "string"}


def test_image_input_needs_attachments():
    with pytest.raises(ValidationError, match="IMAGE_INPUT_ENABLED requires ATTACHMENTS_ENABLED"):
        settings(multimodal_enabled=True, image_input_enabled=True)


# -- notice and consent -----------------------------------------------------


def test_notice_then_consent_then_run(world):
    with world.client() as c:
        photo = uploaded(c, world.alice)
        notice = c.get(NOTICE, headers=bearer(world.alice)).json()
        before = start(c, world.alice, [photo])
        outdated = c.post(CONSENT, json={"notice_version": "0" * 16}, headers=bearer(world.alice))
        version = consent(c, world.alice)
        accepted = c.get(NOTICE, headers=bearer(world.alice)).json()
        after = start(c, world.alice, [photo])
        wait(c, after.json()["id"], bearer(world.alice))
        withdrawn = c.delete(CONSENT, headers=bearer(world.alice))
        again = start(c, world.alice, [photo])
        runs = c.get(RUNS, headers=bearer(world.alice)).json()

    # The notice names the only model that can see images (not gpt-3.5-turbo).
    assert notice["modality"] == "image" and notice["providers"] == ["openai/gpt-4o"]
    assert notice["accepted"] is False and accepted["accepted"] is True
    assert notice["version"] == version
    assert "openai/gpt-4o" in notice["text"] and "7 days" in notice["text"]
    assert "does not delete anything a provider received" in notice["text"]

    assert before.status_code == 428 and before.json()["code"] == "consent_required"
    assert outdated.status_code == 409 and outdated.json()["code"] == "notice_outdated"
    assert after.status_code == 202
    assert withdrawn.status_code == 204
    assert again.status_code == 428
    # Refused requests created no run and called no model.
    assert [run["id"] for run in runs] == [after.json()["id"]]
    assert len(world.image_calls()) == 1
    assert [e.action for e in world.events("consent.accepted")] == ["consent.accepted"]
    assert [e.action for e in world.events("consent.revoked")] == ["consent.revoked"]


def test_consent_is_per_key_and_the_viewer_cannot_give_it(world):
    with world.client() as c:
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        member = start(c, world.member, [photo])
        viewer_notice = c.get(NOTICE, headers=bearer(world.viewer))
        viewer_consent = c.post(
            CONSENT,
            json={"notice_version": viewer_notice.json()["version"]},
            headers=bearer(world.viewer),
        )
        viewer_run = start(c, world.viewer, [photo])
    assert member.status_code == 428
    assert viewer_notice.status_code == 200
    assert viewer_consent.status_code == 403 and viewer_run.status_code == 403
    assert world.image_calls() == []


# -- refusals ---------------------------------------------------------------


def test_refusals_create_no_run_and_call_no_model(world):
    with world.client() as c:
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        consent(c, world.bob)
        answers = {
            "other tenant": start(c, world.bob, [photo]),
            "unknown": start(c, world.alice, ["f" * 32]),
            "malformed": start(c, world.alice, ["../../etc/passwd"]),
            "too many": start(c, world.alice, [f"{n:032x}" for n in range(6)]),
            "over the schema limit": start(c, world.alice, [photo] * 21),
            "blind agent": start(c, world.alice, [photo], agent="creative"),
        }
        runs = c.get(RUNS, headers=bearer(world.alice)).json()
        bob_runs = c.get(RUNS, headers=bearer(world.bob)).json()

    got = {name: (r.status_code, r.json().get("code")) for name, r in answers.items()}
    assert got == {
        "other tenant": (404, "attachment_not_found"),
        "unknown": (404, "attachment_not_found"),
        "malformed": (404, "attachment_not_found"),
        "too many": (422, "too_many_attachments"),
        "over the schema limit": (422, None),
        "blind agent": (422, "model_lacks_vision"),
    }
    assert runs == [] and bob_runs == []
    assert world.provider.calls == []
    assert world.events("attachment.used") == []


def test_a_tenant_without_images_cannot_give_them_to_runs(tmp_path):
    permissions = TenantPermissions.model_validate({"tenants": {"acme": {"modalities": ["audio"]}}})
    world = VisionWorld(tmp_path, tenant_permissions=permissions)
    try:
        with world.client() as c:
            refused = start(c, world.alice, ["a" * 32])
            runs = c.get(RUNS, headers=bearer(world.alice)).json()
        assert refused.status_code == 403 and refused.json()["code"] == "modality_not_allowed"
        assert runs == [] and world.provider.calls == []
    finally:
        world.db.close()


def test_the_limit_per_run_is_configurable(tmp_path):
    world = VisionWorld(tmp_path, image_input_max_per_run=1)
    try:
        with world.client() as c:
            first = uploaded(c, world.alice)
            second = uploaded(c, world.alice, png(), filename="b.png", ctype="image/png")
            consent(c, world.alice)
            two = start(c, world.alice, [first, second])
            one = start(c, world.alice, [second])
        assert two.status_code == 422 and two.json()["code"] == "too_many_attachments"
        assert one.status_code == 202
    finally:
        world.db.close()


# -- conversations, resume, retention ---------------------------------------


def test_deleting_a_conversation_deletes_its_images(world):
    with world.client() as c:
        conversation = c.post("/api/v1/conversations", headers=bearer(world.alice)).json()["id"]
        a = uploaded(c, world.alice)
        b = uploaded(c, world.alice, png(), filename="b.png", ctype="image/png")
        kept = uploaded(c, world.alice)
        consent(c, world.alice)
        in_conversation = start(c, world.alice, [a, b], conversation_id=conversation)
        wait(c, in_conversation.json()["id"], bearer(world.alice))
        alone = start(c, world.alice, [kept])
        wait(c, alone.json()["id"], bearer(world.alice))
        history = c.get(f"/api/v1/conversations/{conversation}", headers=bearer(world.alice)).json()
        deleted = c.delete(f"/api/v1/conversations/{conversation}", headers=bearer(world.alice))
        after = {
            i: c.get(f"{URL}/{i}", headers=bearer(world.alice)).status_code for i in (a, b, kept)
        }
        run = c.get(f"{RUNS}/{in_conversation.json()['id']}", headers=bearer(world.alice))

    # The conversation remembers the labels, never the images.
    (user_turn, _assistant) = history["messages"]
    assert user_turn["content"] == (
        "Describe the photos\n\n"
        "[Attached images: [A1: image/jpeg, 800x600], [A2: image/png, 64x48]]"
    )
    assert deleted.status_code == 204
    assert after == {a: 404, b: 404, kept: 200}
    assert sorted(p.name for p in (world.root / "acme").iterdir()) == [kept]
    events = world.events("attachment.deleted")
    assert sorted(e.target_id for e in events) == sorted([a, b])
    assert {e.details["reason"] for e in events} == {"conversation_deleted"}
    assert {e.details["conversation_id"] for e in events} == {conversation}
    uses = world.db.query("SELECT attachment_id FROM attachment_uses")
    assert [row["attachment_id"] for row in uses] == [kept]
    # The run is still there: it held only references.
    assert run.status_code == 200 and run.json()["attachments"][0]["id"] == a


def test_a_conversation_whose_images_cannot_be_deleted_is_kept(world):
    registry = world.runtime.attachments.registry
    real_delete = registry.delete
    calls = []

    def second_fails(tenant_id, attachment_id):
        calls.append(attachment_id)
        if len(calls) == 2:
            raise sqlite3.OperationalError("database is locked")
        return real_delete(tenant_id, attachment_id)

    with world.client() as c:
        conversation = c.post("/api/v1/conversations", headers=bearer(world.alice)).json()["id"]
        path = f"/api/v1/conversations/{conversation}"
        a = uploaded(c, world.alice)
        b = uploaded(c, world.alice, png(), filename="b.png", ctype="image/png")
        consent(c, world.alice)
        run = start(c, world.alice, [a, b], conversation_id=conversation)
        wait(c, run.json()["id"], bearer(world.alice))
        registry.delete = second_fails
        failed = c.delete(path, headers=bearer(world.alice))
        kept = c.get(path, headers=bearer(world.alice))
        registry.delete = real_delete
        retried = c.delete(path, headers=bearer(world.alice))
        gone = c.get(path, headers=bearer(world.alice))
        after = [c.get(f"{URL}/{i}", headers=bearer(world.alice)).status_code for i in (a, b)]

    assert failed.status_code == 503
    assert failed.json()["code"] == "attachment_storage_unavailable"
    assert kept.status_code == 200  # nothing lost: deleting it again deletes both
    assert retried.status_code == 204 and gone.status_code == 404
    assert after == [404, 404]
    # The one deleted before the failure was audited then, the other on retry.
    deleted = [e.target_id for e in world.events("attachment.deleted")]
    assert sorted(deleted) == sorted([a, b]) and len(deleted) == 2
    assert [e.target_id for e in world.events("conversation.deleted")] == [conversation]


def test_a_run_whose_use_cannot_be_recorded_is_not_started(world):
    registry = world.runtime.attachments.registry
    with world.client() as c:
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        real = registry.record_uses
        registry.record_uses = mock.Mock(side_effect=sqlite3.OperationalError("disk I/O error"))
        refused = start(c, world.alice, [photo])
        registry.record_uses = real
        runs = c.get(RUNS, headers=bearer(world.alice)).json()
        run = c.get(f"{RUNS}/{runs[0]['id']}", headers=bearer(world.alice)).json()

    assert refused.status_code == 503
    assert refused.json()["code"] == "attachment_storage_unavailable"
    # The run is kept, failed before it could start: no image left the server.
    assert len(runs) == 1
    assert run["status"] == "failed" and run["error"] == "not started: MediaUnavailableError"
    assert world.provider.calls == []
    assert world.events("attachment.used") == []


def test_a_resumed_run_sees_its_images_again(world):
    with world.client() as c:
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        world.provider.fail = True
        failed = wait(c, start(c, world.alice, [photo]).json()["id"], bearer(world.alice))
        world.provider.fail = False
        resumed = c.post(f"{RUNS}/{failed['id']}/resume", headers=bearer(world.alice))
        done = wait(c, resumed.json()["id"], bearer(world.alice))
        stored = content(c, world.alice, photo)

    assert failed["status"] == "failed"
    assert resumed.status_code == 202, resumed.text
    assert done["status"] == "completed" and done["attachments"] == failed["attachments"]
    first, second = world.image_calls()
    assert [i.data for i in second[1].messages[-1].images] == [stored]
    used = sorted(world.events("attachment.used"), key=lambda e: "resumed_from" in e.details)
    assert [e.target_id for e in used] == [failed["id"], done["id"]]
    assert used[1].details == {"attachments": photo, "count": 1, "resumed_from": failed["id"]}


@pytest.mark.parametrize("gone", ["deleted", "consent withdrawn"])
def test_resuming_needs_the_images_and_the_consent(world, gone):
    with world.client() as c:
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        world.provider.fail = True
        failed = wait(c, start(c, world.alice, [photo]).json()["id"], bearer(world.alice))
        world.provider.fail = False
        if gone == "deleted":
            c.delete(f"{URL}/{photo}", headers=bearer(world.alice))
        else:
            c.delete(CONSENT, headers=bearer(world.alice))
        resumed = c.post(f"{RUNS}/{failed['id']}/resume", headers=bearer(world.alice))
        runs = c.get(RUNS, headers=bearer(world.alice)).json()
    expected = 409 if gone == "deleted" else 428
    assert resumed.status_code == expected, resumed.text
    assert [run["id"] for run in runs] == [failed["id"]]
    assert len(world.image_calls()) == 1


def test_nothing_of_the_image_is_kept_or_logged(world, tmp_path, caplog):
    with world.client() as c, caplog.at_level(logging.DEBUG):
        conversation = c.post("/api/v1/conversations", headers=bearer(world.alice)).json()["id"]
        photo = uploaded(c, world.alice, filename="ana-silva-raio-x.jpg")
        consent(c, world.alice)
        created = start(c, world.alice, [photo], conversation_id=conversation)
        body = wait(c, created.json()["id"], bearer(world.alice))
        trace = c.get(f"{RUNS}/{body['id']}/trace", headers=bearer(world.alice))
        stored = content(c, world.alice, photo)

    encoded = base64.b64encode(stored).decode()
    probe = encoded[100:160]  # any slice of the image's base64
    assert body["status"] == "completed"
    spans = trace.json()["spans"]
    call = next(s for s in spans if s["name"] == "llm.chat")
    assert call["attributes"]["images"] == 1
    images = next(s for s in spans if s["name"] == "images")
    assert images["attributes"] == {"count": 1}
    for text in (trace.text, caplog.text, str(body)):
        assert probe not in text and "data:image" not in text
    assert "ana-silva" not in caplog.text

    world.db.close()
    raw = b"".join(path.read_bytes() for path in tmp_path.glob("koreai.db*"))
    with sqlite3.connect(tmp_path / "koreai.db") as conn:
        rows = {
            table: "\n".join(map(str, conn.execute(f"SELECT * FROM {table}")))  # noqa: S608
            for table in ("runs", "audit_events", "conversation_messages", "attachment_uses")
        }
    assert stored not in raw and probe.encode() not in raw
    # The display name stays with the attachment, never with the run or its trail.
    assert not any("ana-silva" in text for text in rows.values())


# -- wiring -----------------------------------------------------------------


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    for key in (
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
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("MEDIA_TMP_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("IMAGE_SCREENING", "off")  # see tests/test_screening_api.py
    return monkeypatch


def default_flags(tmp_path, **flags):
    return settings(
        auth_mode="shared_key",
        runs_api_key="k" * 40,
        sqlite_path=str(tmp_path / "koreai.db"),
        tools_enabled=False,
        multimodal_enabled=True,
        attachments_enabled=True,
        **flags,
    )


def test_default_services_wire_image_input(tmp_path, clean_env):
    clean_env.setenv("DEFAULT_MODEL", "openai/gpt-4o")
    clean_env.setenv("OPENAI_API_KEY", "sk-test")
    clean_env.setenv("OPENAI_BASE_URL", "https://gateway.example/openai/v1")
    services = default_services(default_flags(tmp_path, image_input_enabled=True))
    try:
        images = services.orchestrator.images
        assert isinstance(images, AttachmentImages)
        notice = services.multimodal.image_notice
        assert notice is not None and notice.providers == ("openai/gpt-4o",)
        assert "reached at gateway.example (openai)" in notice.text
        # The loader checks consent against the runtime's current notice.
        assert not images.may_send("acme", "shared-key")
        services.multimodal.consents.accept(
            tenant_id="acme", principal_id="shared-key", notice=notice
        )
        assert images.may_send("acme", "shared-key")
    finally:
        asyncio.run(services.close())

    off = default_services(default_flags(tmp_path))
    try:
        assert off.orchestrator.images is None and off.multimodal.image_notice is None
    finally:
        asyncio.run(off.close())


def test_default_services_name_the_reviewer_and_mark_conversations(tmp_path, clean_env):
    clean_env.setenv("DEFAULT_MODEL", "openai/gpt-4o")
    clean_env.setenv("OPENAI_API_KEY", "sk-test")
    clean_env.setenv("MODEL_ROUTES", '{"reviewer": ["ollama/llama3.1", "openai/gpt-3.5-turbo"]}')
    clean_env.setenv("OLLAMA_BASE_URL", "http://ollama.internal:11434")
    flags = default_flags(tmp_path, image_input_enabled=True, memory_enabled=True)
    services = default_services(flags)
    try:
        assert services.orchestrator.reviewer_models() == [
            "ollama/llama3.1",
            "openai/gpt-3.5-turbo",
        ]
        notice = services.multimodal.image_notice
        assert notice.providers == ("openai/gpt-4o",)
        assert (
            "(with one of these models: ollama/llama3.1, openai/gpt-3.5-turbo; reached at "
            "ollama.internal:11434 (ollama), api.openai.com (openai))"
        ) in notice.text
        assert services.orchestrator.memory is services.conversations
        conversation = services.conversations.create("acme")
        assert services.conversations.mark_images("acme", conversation.id, run_id="r1")
    finally:
        asyncio.run(services.close())

    clean_env.setenv("REVIEW_RESULTS", "false")
    services = default_services(flags)
    try:
        assert services.orchestrator.reviewer_models() is None
        assert "Reviewer" not in services.multimodal.image_notice.text
        assert services.conversations.has_image_history("acme", conversation.id)
    finally:
        asyncio.run(services.close())


def test_without_a_model_that_sees_images_runs_get_none(tmp_path, clean_env, caplog):
    clean_env.setenv("DEFAULT_MODEL", "ollama/llama3.1")
    flags = default_flags(tmp_path, image_input_enabled=True)
    headers = {"Authorization": f"Bearer {'k' * 40}", "X-Tenant-ID": "acme"}
    with caplog.at_level(logging.WARNING), TestClient(create_app(flags)) as c:
        notice = c.get(NOTICE, headers=headers)
        made = c.post(URL, files={"file": ("a.png", png(), "image/png")}, headers=headers)
        run = c.post(
            RUNS, json={"objective": "o", "attachments": [made.json()["id"]]}, headers=headers
        )
    assert "no agent's models can see images" in caplog.text
    assert notice.status_code == 503 and notice.json()["code"] == "media_unavailable"
    assert run.status_code == 422 and run.json()["code"] == "model_lacks_vision"
