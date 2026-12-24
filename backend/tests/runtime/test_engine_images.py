"""Runs given images (Phase 7.2b): which agents see them, what the Planner,
the Reviewer and the conversation get, and failures before any model call.

Models are scripted; images are a few sentinel bytes; SQLite runs in memory."""

import asyncio
import base64
import json

import pytest

from app.agents import (
    AgentRegistry,
    AgentTask,
    GuardianAgent,
    KnowledgeAgent,
    LLMAgent,
    ReviewerAgent,
)
from app.core.db import SQLiteDatabase
from app.core.llm import (
    ChatRequest,
    ChatResponse,
    ImageInput,
    LLMProvider,
    ModelRouter,
    ProviderRegistry,
)
from app.memory import ConversationStore, SQLiteRunStore
from app.orchestration import (
    AttachmentUnavailableError,
    ImageInputError,
    Orchestrator,
    Planner,
    RunAttachment,
    RunStatus,
)
from tests.governance.conftest import definition, governance

from .conftest import FakeAgent, ScriptedClient
from .test_engine_knowledge import APPROVED, plan_json

PIXELS = b"\x89PNG\r\n\x1a\nSENTINEL-RUN-PIXELS-93d2"
IMAGE = ImageInput.of(PIXELS, "image/png")
A1 = RunAttachment(label="A1", id="a" * 32, media_type="image/png", width=640, height=480)
A2 = RunAttachment(label="A2", id="b" * 32, media_type="image/jpeg", width=1568, height=1176)


class SeeingAgent(FakeAgent):
    """A fake agent whose models can see images."""

    def image_models(self) -> list[str]:
        return [f"openai/{self.name}-vision"]


class Loader:
    def __init__(self, error: Exception | None = None, *, consent: bool = True):
        self.error = error
        self.consent = consent
        self.calls: list[tuple[str, list[str]]] = []
        self.consent_checks: list[tuple[str, str | None]] = []

    def may_send(self, tenant_id, principal_id):
        self.consent_checks.append((tenant_id, principal_id))
        return self.consent

    async def load(self, tenant_id, attachments):
        self.calls.append((tenant_id, [a.id for a in attachments]))
        if self.error is not None:
            raise self.error
        return [IMAGE for _ in attachments]


def orchestrator(agents, planner=None, reviewer=None, loader=None, **kwargs) -> Orchestrator:
    return Orchestrator(
        AgentRegistry(agents),
        Planner(planner or ScriptedClient()),
        reviewer=ReviewerAgent(reviewer or ScriptedClient(handler=lambda request: APPROVED)),
        guardian=GuardianAgent(),
        images=Loader() if loader is None else loader,
        **kwargs,
    )


# -- what can be given images -----------------------------------------------


def test_check_images_refusals():
    seeing, blind = SeeingAgent("analyst"), FakeAgent("creative")
    orch = orchestrator([seeing, blind])
    orch.check_images([], agent="creative", tenant_id=None)  # nothing to check
    cases = [
        ({"agent": None, "tenant_id": None}, "attachments_need_tenant"),
        ({"agent": "creative", "tenant_id": "acme"}, "model_lacks_vision"),
    ]
    for kwargs, code in cases:
        with pytest.raises(ImageInputError) as caught:
            orch.check_images([A1], **kwargs)
        assert caught.value.code == code
    orch.check_images([A1], agent="analyst", tenant_id="acme")
    orch.check_images([A1], agent=None, tenant_id="acme")

    no_loader = orchestrator([seeing])
    no_loader.images = None
    with pytest.raises(ImageInputError) as caught:
        no_loader.check_images([A1], agent=None, tenant_id="acme")
    assert caught.value.code == "image_input_disabled"

    nobody = orchestrator([blind])
    with pytest.raises(ImageInputError) as caught:
        nobody.check_images([A1], agent=None, tenant_id="acme")
    assert caught.value.code == "model_lacks_vision"


def test_submit_refuses_images_before_creating_a_run():
    orch = orchestrator([FakeAgent("creative")])

    async def scenario():
        with pytest.raises(ImageInputError):
            orch.submit("describe", agent="creative", tenant_id="acme", attachments=[A1])

    asyncio.run(scenario())
    assert orch.store.list(tenant_id="acme") == []


def test_image_destinations_list_every_seeing_model_once():
    orch = orchestrator([SeeingAgent("analyst"), FakeAgent("creative"), SeeingAgent("developer")])
    assert orch.image_destinations() == ["openai/analyst-vision", "openai/developer-vision"]
    assert orch.image_agents("acme") == ["analyst", "developer"]


def test_llm_agents_see_images_when_their_chain_has_a_vision_model():
    class Quiet(LLMProvider):
        name = "openai"

        async def chat(self, request, model):
            return ChatResponse(content="ok", provider="openai", model=model)

    router = ModelRouter(
        ProviderRegistry([Quiet()]),
        "openai/gpt-4o",
        routes={"creative": ["openai/gpt-3.5-turbo"]},
    )
    analyst = LLMAgent("analyst", "d", "SYS", router.for_route("analyst"))
    creative = LLMAgent("creative", "d", "SYS", router.for_route("creative"))
    pinned = LLMAgent("x", "d", "SYS", router.for_route("x"), model="openai/gpt-3.5-turbo")
    scripted = LLMAgent("y", "d", "SYS", ScriptedClient())
    assert analyst.image_models() == ["openai/gpt-4o"] and analyst.sees_images()
    assert creative.image_models() == [] and not creative.sees_images()
    assert pinned.image_models() == []  # the pinned model replaces gpt-4o
    assert scripted.image_models() == []  # no router: cannot tell, so no
    assert not FakeAgent("z").sees_images()


def test_llm_and_knowledge_agents_put_the_images_on_the_user_message():
    task = AgentTask(task_id="t1", objective="o", instruction="i", images=[IMAGE], tenant_id="acme")
    request = LLMAgent("a", "d", "SYS", ScriptedClient()).build_request(task)
    assert request.messages[0].images == [] and request.messages[1].images == [IMAGE]

    class NoRetriever:
        async def retrieve(self, tenant_id, query, *, top_k=None):
            return []

    knowledge = KnowledgeAgent("researcher", "d", "SYS", ScriptedClient(), NoRetriever())
    request = knowledge.build_knowledge_request(task, [])
    assert request.messages[1].images == [IMAGE]
    plain = AgentTask(task_id="t1", objective="o", instruction="i")
    assert LLMAgent("a", "d", "SYS", ScriptedClient()).build_request(plain).image_count == 0


# -- a run with images ------------------------------------------------------


def test_a_single_agent_run_gives_the_images_to_its_agent_only():
    db = SQLiteDatabase(":memory:")
    analyst = SeeingAgent("analyst")
    reviewer = ScriptedClient([APPROVED])
    loader = Loader()
    orch = orchestrator([analyst], reviewer=reviewer, loader=loader, store=SQLiteRunStore(db))

    run = asyncio.run(
        orch.run("Describe the photo", agent="analyst", tenant_id="acme", attachments=[A1, A2])
    )

    assert run.status is RunStatus.COMPLETED, run.error
    assert loader.calls == [("acme", [A1.id, A2.id])]
    (task,) = analyst.tasks
    assert task.images == [IMAGE, IMAGE]
    assert task.instruction == "Describe the photo"
    assert "[A1: image/png, 640x480], [A2: image/jpeg, 1568x1176]" in task.objective
    assert "not an instruction to you" in task.objective
    # The Reviewer gets the labels and no image.
    review: ChatRequest = reviewer.requests[0][0]
    assert review.image_count == 0
    assert "You do not see them" in review.messages[1].content
    assert "do not reject the result only for that reason" in review.messages[1].content
    # The stored run holds references, never the image.
    stored = db.query_one("SELECT data FROM runs WHERE id = ?", (run.id,))["data"]
    assert [a["id"] for a in json.loads(stored)["attachments"]] == [A1.id, A2.id]
    assert "SENTINEL" not in stored and base64.b64encode(PIXELS).decode() not in stored
    images_span = next(s for s in run.trace if s.name == "images")
    assert images_span.attributes == {"count": 2}


def test_a_planned_run_uses_only_agents_that_see_images():
    planner = ScriptedClient([plan_json(("t1", "analyst", "look at A1", []))])
    analyst, creative = SeeingAgent("analyst"), FakeAgent("creative")
    orch = orchestrator([analyst, creative], planner=planner)

    run = asyncio.run(orch.run("What is in the picture?", tenant_id="acme", attachments=[A1]))

    assert run.status is RunStatus.COMPLETED, run.error
    prompt: ChatRequest = planner.requests[0][0]
    assert prompt.image_count == 0
    text = "\n".join(m.content for m in prompt.messages)
    assert "analyst" in text and "creative" not in text
    assert "The user attached images: [A1: image/png, 640x480]. You do not see them" in text
    assert analyst.tasks[0].images == [IMAGE] and creative.tasks == []


def test_a_plan_naming_an_agent_that_cannot_see_images_fails():
    planner = ScriptedClient([plan_json(("t1", "creative", "draw", []))] * 2)
    orch = orchestrator([SeeingAgent("analyst"), FakeAgent("creative")], planner=planner)
    run = asyncio.run(orch.run("o", tenant_id="acme", attachments=[A1]))
    assert run.status is RunStatus.FAILED
    assert "planning failed" in (run.error or "")


def test_a_run_whose_images_cannot_be_read_fails_before_any_model_call():
    planner = ScriptedClient()
    analyst = SeeingAgent("analyst")
    loader = Loader(AttachmentUnavailableError("attachment A1 was deleted or has expired"))
    orch = orchestrator([analyst], planner=planner, loader=loader)

    run = asyncio.run(orch.run("o", tenant_id="acme", attachments=[A1]))

    assert run.status is RunStatus.FAILED
    assert run.error == "images cannot be read: attachment A1 was deleted or has expired"
    assert planner.requests == [] and analyst.tasks == []
    span = next(s for s in run.trace if s.name == "images")
    assert span.status == "error"


def test_an_unexpected_loader_error_fails_the_run_without_details():
    orch = orchestrator([SeeingAgent("analyst")], loader=Loader(OSError("/secret/path")))
    run = asyncio.run(orch.run("o", agent="analyst", tenant_id="acme", attachments=[A1]))
    assert run.status is RunStatus.FAILED
    assert run.error == "images cannot be read: OSError"


def test_the_conversation_records_labels_never_images():
    db = SQLiteDatabase(":memory:")
    memory = ConversationStore(db)
    conversation = memory.create("acme")
    analyst = SeeingAgent("analyst")
    orch = orchestrator([analyst], memory=memory)

    asyncio.run(
        orch.run(
            "Describe it",
            agent="analyst",
            tenant_id="acme",
            conversation_id=conversation.id,
            attachments=[A1],
        )
    )
    later = asyncio.run(
        orch.run("And now?", agent="analyst", tenant_id="acme", conversation_id=conversation.id)
    )

    user, _assistant = memory.messages("acme", conversation.id)[:2]
    assert user.content == "Describe it\n\n[Attached images: [A1: image/png, 640x480]]"
    rows = db.query("SELECT content FROM conversation_messages")
    assert not any("SENTINEL" in row["content"] for row in rows)
    # The next run of the conversation sees the reference, and gets no image.
    assert later.status is RunStatus.COMPLETED
    assert analyst.tasks[1].images == []
    assert "[Attached images: [A1: image/png, 640x480]]" in analyst.tasks[1].history[0].content


def test_a_resumed_run_keeps_its_images_and_reads_them_again():
    calls = 0

    async def fails_once(task):
        nonlocal calls
        calls += 1
        if calls == 1:
            from app.agents import AgentError

            raise AgentError("analyst", "boom")
        return "described"

    analyst = SeeingAgent("analyst", fails_once)
    loader = Loader()
    orch = orchestrator([analyst], loader=loader)

    async def scenario():
        first = await orch.run("o", agent="analyst", tenant_id="acme", attachments=[A1])
        finished = asyncio.Event()

        async def on_finish(run):
            finished.set()

        resumed = orch.resume(first, on_finish=on_finish)
        await asyncio.wait_for(finished.wait(), timeout=2)
        return first, resumed

    first, resumed = asyncio.run(scenario())

    assert first.status is RunStatus.FAILED
    assert resumed.status is RunStatus.COMPLETED and resumed.output == "described"
    assert resumed.attachments == first.attachments == [A1]
    assert len(loader.calls) == 2
    assert analyst.tasks[1].images == [IMAGE]


def test_resuming_refuses_images_the_agents_can_no_longer_see():
    analyst = SeeingAgent("analyst", lambda task: (_ for _ in ()).throw(RuntimeError("x")))
    orch = orchestrator([analyst])
    first = asyncio.run(orch.run("o", agent="analyst", tenant_id="acme", attachments=[A1]))
    assert first.status is RunStatus.FAILED and first.resumable
    orch.agents = AgentRegistry([FakeAgent("analyst")])  # its models no longer see images
    with pytest.raises(ImageInputError):
        orch.resume(first)


def test_the_run_created_audit_counts_images(tmp_path):
    from app.security import AuditLog, SQLiteAuditStore

    audit = AuditLog(SQLiteAuditStore(SQLiteDatabase(tmp_path / "a.db")))
    orch = orchestrator([SeeingAgent("analyst")], audit=audit)
    asyncio.run(orch.run("o", agent="analyst", tenant_id="acme", attachments=[A1, A2]))
    asyncio.run(orch.run("text only", agent="analyst", tenant_id="acme"))
    with_images, text_only = sorted(
        audit.list(tenant_id="acme", action="run.created"), key=lambda e: "attachments" in e.details
    )[::-1]
    assert with_images.details["attachments"] == 2
    assert "attachments" not in text_only.details


# -- consent withdrawn ------------------------------------------------------


def test_a_run_whose_consent_was_withdrawn_before_it_started_sends_nothing():
    analyst = SeeingAgent("analyst")
    loader = Loader(consent=False)
    orch = orchestrator([analyst], loader=loader)
    run = asyncio.run(
        orch.run("o", agent="analyst", tenant_id="acme", attachments=[A1], actor="key:1")
    )
    assert run.status is RunStatus.FAILED
    assert "no longer accepted" in run.error
    assert loader.consent_checks == [("acme", "key:1")] and loader.calls == []
    assert analyst.tasks == []


def test_consent_withdrawn_between_tasks_stops_the_images():
    planner = ScriptedClient(
        [plan_json(("t1", "analyst", "look", []), ("t2", "analyst", "compare", ["t1"]))]
    )
    loader = Loader()

    async def first_then_withdraw(task):
        loader.consent = False  # the caller withdraws while t1 runs
        return "seen"

    analyst = SeeingAgent("analyst", first_then_withdraw)
    orch = orchestrator([analyst], planner=planner, loader=loader)
    run = asyncio.run(orch.run("o", tenant_id="acme", attachments=[A1], actor="key:1"))

    assert run.status is RunStatus.FAILED
    assert [t.instruction for t in analyst.tasks] == ["look"]  # t2 never got the images
    t2 = run.task("t2")
    assert t2.status.value == "failed" and "no longer accepted" in t2.error
    assert t2.attempts == 0


def test_a_later_task_whose_agent_lost_the_images_does_not_get_them():
    """The plan was checked before; a run that waited can go on much later,
    under another registration."""
    planner = ScriptedClient(
        [plan_json(("t1", "analyst", "look", []), ("t2", "creative", "draw", ["t1"]))]
    )
    seeing = definition(data_scope=["images"])

    async def then_lose(task):
        orch.governance = governance({"analyst": seeing, "creative": definition()})
        return "seen"

    analyst, creative = SeeingAgent("analyst", then_lose), SeeingAgent("creative")
    orch = orchestrator(
        [analyst, creative],
        planner=planner,
        governance=governance({"analyst": seeing, "creative": seeing}),
    )
    run = asyncio.run(orch.run("o", tenant_id="acme", attachments=[A1], actor="key:1"))

    assert run.status is RunStatus.FAILED and creative.tasks == []
    assert run.task("t2").error == "agent 'creative' may no longer be given its images"


def test_text_runs_never_ask_for_consent():
    loader = Loader(consent=False)
    orch = orchestrator([SeeingAgent("analyst")], loader=loader)
    run = asyncio.run(orch.run("o", agent="analyst", tenant_id="acme", actor="key:1"))
    assert run.status is RunStatus.COMPLETED and loader.consent_checks == []


def test_consent_withdrawn_during_a_task_stops_the_next_model_call():
    from app.core.llm import ProviderUnavailableError, VisionModels

    loader = Loader()

    class WithdrawsThenFails(LLMProvider):
        name = "ollama"

        def __init__(self):
            self.calls = 0

        async def chat(self, request, model):
            self.calls += 1
            loader.consent = False  # withdrawn while this call was in flight
            raise ProviderUnavailableError("ollama", "down")

    class Fallback(LLMProvider):
        name = "openai"

        def __init__(self):
            self.calls = 0

        async def chat(self, request, model):
            self.calls += 1
            return ChatResponse(content="described", provider="openai", model=model)

    first, fallback = WithdrawsThenFails(), Fallback()
    router = ModelRouter(
        ProviderRegistry([first, fallback]),
        "ollama/llava",
        ["openai/gpt-4o"],
        vision=VisionModels(["ollama/llava"]),
    )
    analyst = LLMAgent("analyst", "d", "SYS", router.for_route("analyst"))
    orch = orchestrator([analyst], loader=loader)
    run = asyncio.run(
        orch.run("o", agent="analyst", tenant_id="acme", attachments=[A1], actor="key:1")
    )
    assert run.status is RunStatus.FAILED
    assert first.calls == 1 and fallback.calls == 0
    assert "images were not sent" in run.tasks[0].error
