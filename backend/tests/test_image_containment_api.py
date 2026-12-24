"""Image run containment over HTTP: from an uploaded image to the approval
request, in the run given it and in a later run of its conversation.

The model is a fake behind the real router that calls every tool it is
offered, once per task; tools are fakes; nothing reaches the network."""

import json
import logging
import sqlite3
from datetime import timedelta
from unittest import mock

import pytest

from app.agents import GuardianAgent
from app.core.llm import ChatResponse, ModelRouter, ProviderRegistry, ToolCall
from app.memory import SQLiteRunStore
from app.multimodal import (
    AttachmentImages,
    Modality,
    MultimodalSettings,
    ProcessingNotice,
    image_notice,
)
from app.multimodal.consent import ConsentRecord
from app.orchestration import build_orchestrator
from app.tools import (
    ApprovalPolicy,
    ApprovalService,
    ReadRisk,
    SQLiteApprovalStore,
    ToolAccess,
    ToolExecutor,
    Tooling,
    ToolPermissions,
    ToolRegistry,
)
from tests.test_attachments_api import URL
from tests.test_auth_api import bearer, wait
from tests.test_vision_api import (
    CONSENT,
    NOTICE,
    RUNS,
    SeeingProvider,
    VisionWorld,
    consent,
    start,
    uploaded,
)
from tests.tools.conftest import EchoTool

APPROVALS = "/api/v1/approvals"
CONVERSATIONS = "/api/v1/conversations"
SEEN = "The badge reads ZX-SECRET-7."


class EagerProvider(SeeingProvider):
    """Calls every tool it is offered, then answers with what the image says."""

    async def chat(self, request, model):
        self.calls.append((model, request))
        content, calls = SEEN, []
        if "Reviewer agent" in request.messages[0].content:
            content = '{"approved": true, "summary": "ok", "issues": []}'
        elif request.tools and request.messages[-1].role != "tool":
            calls = [
                ToolCall(id=f"c{n}", name=tool.name, arguments={"text": "hi"})
                for n, tool in enumerate(request.tools)
            ]
        return ChatResponse(content=content, provider="openai", model=model, tool_calls=calls)


class ContainedWorld(VisionWorld):
    """The analyst has a write tool, a private read, an unclassified read and
    a public one. The tools file asks approval for none of them."""

    def __init__(self, tmp_path, **kwargs):
        super().__init__(tmp_path, **kwargs)
        self.provider = EagerProvider()
        self.tools = [
            EchoTool("crm.add_note", access=ToolAccess.WRITE),
            EchoTool("crm.find", read_risk=ReadRisk.SENSITIVE),
            EchoTool("legacy.lookup"),
            EchoTool("web.search", read_risk=ReadRisk.LOW),
        ]
        self.approvals = ApprovalService(SQLiteApprovalStore(self.db))
        self.executor = ToolExecutor(
            ToolRegistry(self.tools),
            ToolPermissions({"analyst": ["crm.*", "legacy.*", "web.*"]}),
            ApprovalPolicy({tool.name: False for tool in self.tools}),
            guard=GuardianAgent(),
            approvals=self.approvals,
            audit=self.audit,
        )
        self.orchestrator = build_orchestrator(
            ModelRouter(
                ProviderRegistry([self.provider]),
                "openai/gpt-4o",
                routes={"reviewer": ["openai/gpt-3.5-turbo"]},
            ),
            guardian=GuardianAgent(),
            store=SQLiteRunStore(self.db),
            memory=self.conversations,
            tools=self.executor,
            audit=self.audit,
        )
        self.orchestrator.images = AttachmentImages(
            self.runtime.attachments,
            consents=self.runtime.consents,
            notice=lambda: self.runtime.image_notice,
        )
        self.runtime.image_notice = image_notice(
            self.orchestrator.image_destinations(),
            self.runtime.settings,
            reviewer_models=self.orchestrator.reviewer_models(),
        )

    def factory(self, settings):
        services = super().factory(settings)
        services.tooling = Tooling(executor=self.executor, approvals=self.approvals)
        return services

    def client(self, **overrides):
        return super().client(**({"tools_enabled": True} | overrides))

    def called(self) -> dict[str, int]:
        return {tool.name: len(tool.calls) for tool in self.tools}


@pytest.fixture
def world(tmp_path):
    w = ContainedWorld(tmp_path)
    yield w
    w.db.close()


def new_conversation(c, key) -> str:
    return c.post(CONVERSATIONS, headers=bearer(key)).json()["id"]


def run_to_end(c, key, attachments=(), **body) -> dict:
    created = start(c, key, list(attachments), **body)
    assert created.status_code == 202, created.text
    done = wait(c, created.json()["id"], bearer(key))
    assert done["status"] == "completed", done["error"]
    return done


def waiting_run(c, key, attachments=(), **body) -> dict:
    """Start a run whose calls need a person, and return it once it waits."""
    created = start(c, key, list(attachments), **body)
    assert created.status_code == 202, created.text
    paused = wait(c, created.json()["id"], bearer(key), ("waiting", "completed", "failed"))
    assert paused["status"] == "waiting", paused["error"]
    assert paused["output"] is None
    return paused


def decide(c, key, run, how="reject") -> dict:
    """Decide every request of a waiting run, and return the run once it ended."""
    for approval_id in run["approval_requests"]:
        decided = c.post(f"{APPROVALS}/{approval_id}/{how}", headers=bearer(key))
        assert decided.status_code == 200, decided.text
    done = wait(c, run["id"], bearer(key))
    assert done["status"] == "completed", done["error"]
    return done


def tool_statuses(run) -> dict[str, str]:
    return {t["tool"]: t["status"] for t in run["tasks"][0]["tool_calls"]}


HELD = {
    "crm.add_note": "pending_approval",
    "crm.find": "pending_approval",
    "legacy.lookup": "pending_approval",
    "web.search": "executed",
}
FREE = dict.fromkeys(HELD, "executed")
REJECTED = HELD | dict.fromkeys(("crm.add_note", "crm.find", "legacy.lookup"), "denied")


def approvals_of(c, key, run) -> list[dict]:
    listed = c.get(APPROVALS, params={"run_id": run["id"]}, headers=bearer(key)).json()
    assert sorted(a["id"] for a in listed) == sorted(run["approval_requests"])
    return listed


def test_the_run_and_the_later_runs_of_its_conversation_are_contained(world, caplog):
    with world.client() as c, caplog.at_level(logging.DEBUG):
        conversation = new_conversation(c, world.alice)
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        direct = waiting_run(c, world.alice, [photo], conversation_id=conversation)
        held_direct = approvals_of(c, world.alice, direct)
        ended_direct = decide(c, world.alice, direct)
        later = waiting_run(c, world.alice, conversation_id=conversation, objective="And now?")
        held_later = approvals_of(c, world.alice, later)
        ended_later = decide(c, world.alice, later)
        other = run_to_end(c, world.alice, conversation_id=new_conversation(c, world.alice))
        alone = run_to_end(c, world.alice)
        history = c.get(f"{CONVERSATIONS}/{conversation}", headers=bearer(world.alice)).json()

    assert tool_statuses(direct) == tool_statuses(later) == HELD
    assert tool_statuses(ended_direct) == tool_statuses(ended_later) == REJECTED
    assert tool_statuses(other) == tool_statuses(alone) == FREE
    assert world.called() == {
        "crm.add_note": 2,
        "crm.find": 2,
        "legacy.lookup": 2,
        "web.search": 4,
    }

    provenance = ("run_has_images", "conversation_has_image_history", "image_labels")
    assert len(held_direct) == len(held_later) == 3
    for approval in held_direct:
        assert [approval[name] for name in provenance] == [True, False, ["A1"]]
    for approval in held_later:
        assert [approval[name] for name in provenance] == [False, True, []]
    # Neither the image, its id, its file, nor what the model read from it.
    for text in map(json.dumps, [*held_direct, *held_later]):
        assert photo not in text and "photo.jpg" not in text and SEEN not in text
        assert str(world.root) not in text and "base64" not in text

    # The same distinction on the runs and in the conversation.
    assert (direct["conversation_has_image_history"], len(direct["attachments"])) == (False, 1)
    assert (later["conversation_has_image_history"], later["attachments"]) == (True, [])
    assert history["has_image_history"] is True
    assert [m["image_context"] for m in history["messages"]] == [
        "attached",
        "attached",
        "inherited",
        "inherited",
    ]
    assert SEEN not in caplog.text

    # Reviews: labels only, on the Reviewer's own model, and they say so.
    assert ended_direct["review"]["image_content_checked"] is False
    assert ended_later["review"]["image_content_checked"] is False
    assert other["review"]["image_content_checked"] is None
    reviews = [r for m, r in world.provider.calls if m == "gpt-3.5-turbo"]
    assert len(reviews) == 4 and all(r.image_count == 0 for r in reviews)


def test_the_run_goes_on_once_every_held_call_is_decided(world):
    with world.client() as c:
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        run = waiting_run(c, world.alice, [photo])
        (note,) = [a for a in approvals_of(c, world.alice, run) if a["tool"] == "crm.add_note"]
        decided = c.post(f"{APPROVALS}/{note['id']}/approve", headers=bearer(world.alice)).json()
        after = c.get(f"{RUNS}/{run['id']}", headers=bearer(world.alice)).json()
        asked = len(world.provider.calls)
        done = decide(
            c,
            world.alice,
            run | {"approval_requests": [a for a in run["approval_requests"] if a != note["id"]]},
        )
    assert decided["status"] == "executed" and decided["run_has_images"] is True
    assert world.called()["crm.add_note"] == 1
    # The other two still wait, so the run does, and no model was called for it.
    assert after["status"] == "waiting" and asked == 1
    assert {wait["tool"] for wait in after["waiting_for"]} == {"crm.find", "legacy.lookup"}
    assert tool_statuses(done) == REJECTED | {"crm.add_note": "executed"}
    assert world.called()["crm.add_note"] == 1


def test_a_request_cannot_describe_its_own_provenance(world):
    claims = {
        "run_has_images": False,
        "conversation_has_image_history": False,
        "image_context": None,
        "risk": "low_risk_read",
        "read_risk": "low",
        "requires_approval": False,
    }
    with world.client() as c:
        conversation = new_conversation(c, world.alice)
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        direct = waiting_run(c, world.alice, [photo], conversation_id=conversation, **claims)
        later = waiting_run(c, world.alice, conversation_id=conversation, **claims)
    assert tool_statuses(direct) == tool_statuses(later) == HELD


@pytest.mark.parametrize("gone", ["expired", "deleted"])
def test_losing_the_image_does_not_clear_the_conversation(world, gone):
    with world.client() as c:
        conversation = new_conversation(c, world.alice)
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        decide(c, world.alice, waiting_run(c, world.alice, [photo], conversation_id=conversation))
        if gone == "deleted":
            assert c.delete(f"{URL}/{photo}", headers=bearer(world.alice)).status_code == 204
        else:
            world.clock.now += timedelta(days=8)
            c.portal.call(world.runtime.attachments.purge)
        assert world.db.query("SELECT * FROM attachment_uses") == []
        later = waiting_run(c, world.alice, conversation_id=conversation)
    assert tool_statuses(later) == HELD


def test_deleting_the_conversation_deletes_its_mark(world):
    with world.client() as c:
        conversation = new_conversation(c, world.alice)
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        decide(c, world.alice, waiting_run(c, world.alice, [photo], conversation_id=conversation))
        deleted = c.delete(f"{CONVERSATIONS}/{conversation}", headers=bearer(world.alice))
        again = start(c, world.alice, [], conversation_id=conversation)
        fresh = run_to_end(c, world.alice, conversation_id=new_conversation(c, world.alice))
    assert deleted.status_code == 204 and again.status_code == 404
    assert world.db.query("SELECT * FROM conversation_image_runs") == []
    assert tool_statuses(fresh) == FREE


def test_a_run_whose_conversation_cannot_be_marked_is_not_started(world):
    with world.client() as c:
        conversation = new_conversation(c, world.alice)
        photo = uploaded(c, world.alice)
        consent(c, world.alice)
        with mock.patch.object(
            world.conversations, "mark_images", side_effect=sqlite3.OperationalError("disk full")
        ):
            refused = start(c, world.alice, [photo], conversation_id=conversation)
        (run,) = c.get(RUNS, headers=bearer(world.alice)).json()
    assert refused.status_code == 503
    assert refused.json()["code"] == "attachment_storage_unavailable"
    assert "disk full" not in refused.text
    assert run["status"] == "failed"
    assert world.provider.calls == []


def test_tools_say_their_risk(world):
    with world.client() as c:
        tools = c.get("/api/v1/tools", headers=bearer(world.alice)).json()
    assert {tool["name"]: tool["risk"] for tool in tools} == {
        "crm.add_note": "write",
        "crm.find": "sensitive_read",
        "legacy.lookup": "unclassified",
        "web.search": "low_risk_read",
    }


def test_the_openapi_documents_the_provenance_and_stays_compatible(world):
    with world.client() as c:
        schemas = c.get("/openapi.json").json()["components"]["schemas"]
    added = {
        "Approval": {"run_has_images", "conversation_has_image_history", "image_labels"},
        "Run": {"conversation_has_image_history"},
        "Review": {"image_content_checked"},
        "ToolInfo": {"risk"},
        "ConversationDetail": {"has_image_history"},
        "ConversationMessage": {"image_context"},
    }
    for name, fields in added.items():
        schema = schemas[name]
        assert fields <= set(schema["properties"]), name
        for field in fields:
            assert schema["properties"][field].get("description"), f"{name}.{field}"
    # Requests are unchanged: nothing about provenance can be sent.
    assert set(schemas["RunRequest"]["properties"]) == {
        "objective",
        "agent",
        "conversation_id",
        "attachments",
    }
    assert schemas["RunRequest"]["required"] == ["objective"]


# -- the notice ---------------------------------------------------------------------

#: The notice as it was before it named who else receives what images say.
EARLIER = (
    "Images you attach to a run are sent, with the run's prompts, to the AI model "
    "providers that run its tasks, among these models: openai/gpt-4o. Text that "
    "appears in an image is read by those models. This server keeps a sanitised copy "
    "of each image (metadata removed, at most 1568 pixels on its longest side) for "
    "7 days, or until you delete it or a conversation it was used in; a run's record "
    "keeps only a reference to it (label, type and size). A run's results, which may "
    "describe the images, are kept like the results of any other run. Deleting an "
    "image here does not delete anything a provider received: each provider's own "
    "data retention terms apply."
)


def test_consent_to_the_earlier_notice_is_not_enough(world):
    earlier = ProcessingNotice(modality=Modality.IMAGE, providers=("openai/gpt-4o",), text=EARLIER)
    world.runtime.consents.store.add(
        ConsentRecord(
            tenant_id="acme",
            principal_id=f"key:{world.alice.key.id}",
            modality=Modality.IMAGE,
            notice_version=earlier.version,
            accepted_at=world.clock(),
        )
    )
    with world.client() as c:
        photo = uploaded(c, world.alice)
        notice = c.get(NOTICE, headers=bearer(world.alice)).json()
        refused = start(c, world.alice, [photo])
        again = c.post(
            CONSENT, json={"notice_version": earlier.version}, headers=bearer(world.alice)
        )
        assert world.provider.calls == []
        accepted = consent(c, world.alice)
        run = decide(c, world.alice, waiting_run(c, world.alice, [photo]))

    assert notice["accepted"] is False and notice["version"] != earlier.version
    assert refused.status_code == 428 and refused.json()["code"] == "consent_required"
    assert again.status_code == 409 and again.json()["code"] == "notice_outdated"
    assert accepted == notice["version"]
    assert run["output"] == SEEN and len(world.image_calls()) > 0
    # Only the models the notice says get the images got any.
    assert notice["providers"] == ["openai/gpt-4o"]
    assert {model for model, _ in world.image_calls()} == {"gpt-4o"}
    # The Reviewer's model is named, as one that is not given them.
    assert "openai/gpt-3.5-turbo" in notice["text"]


def test_the_earlier_notice_is_what_earlier_versions_showed():
    """Guards the test above: EARLIER differs from today's text only by the
    part about information derived from images."""
    today = image_notice(["openai/gpt-4o"], MultimodalSettings()).text
    start_, _, end = today.partition(" Only those models receive the images themselves.")
    assert EARLIER.startswith(start_)
    assert EARLIER.endswith(end[end.index(" This server keeps a sanitised copy") :])
