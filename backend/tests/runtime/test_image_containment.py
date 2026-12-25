"""Runs with images, and later runs of their conversation, are contained:
whatever path a run takes, its writes and its reads that are not classified as
low risk wait for a human, and the conversation is marked before any model
sees an image.

Models are scripted, tools are fakes; SQLite runs in memory."""

import asyncio
import json

import httpx
import pytest

from app.agents import (
    AgentRegistry,
    AgentTask,
    BrowserAgent,
    GuardianAgent,
    HistoryMessage,
    ReviewerAgent,
)
from app.agents.llm_agent import render_history, render_task
from app.core.db import SQLiteDatabase
from app.core.llm import ToolCall
from app.memory import ConversationStore, SQLiteRunStore
from app.orchestration import (
    ImageHistoryError,
    Orchestrator,
    Planner,
    RunStatus,
    build_orchestrator,
)
from app.tools import (
    ImageProvenance,
    ReadRisk,
    ToolAccess,
    ToolCallStatus,
    ToolContext,
    use_image_provenance,
)
from tests.tools.conftest import EchoTool, make_executor

from .conftest import FakeAgent, ScriptedClient
from .test_browser import fetcher, html_response
from .test_engine_images import A1, A2, IMAGE, Loader, SeeingAgent, orchestrator
from .test_engine_knowledge import APPROVED, plan_json
from .test_tool_agent import tool_reply

REJECTED = '{"approved": false, "summary": "Wrong.", "issues": ["x"]}'


class SeeingClient(ScriptedClient):
    """A scripted client whose model can see images."""

    def vision_chain(self, model=None):
        return ["mock/m1"]


class World:
    """Conversation memory, a run store and an agent ("analyst") granted
    three tools, each of which the tools file says needs no approval."""

    def __init__(self, replies=(), *, handler=None):
        self.db = SQLiteDatabase(":memory:")
        self.memory = ConversationStore(self.db)
        self.runs = SQLiteRunStore(self.db)
        self.write = EchoTool("crm.add_note", access=ToolAccess.WRITE)
        self.private = EchoTool("crm.find", read_risk=ReadRisk.SENSITIVE)
        self.public = EchoTool("web.search", read_risk=ReadRisk.LOW)
        self.tools = [self.write, self.private, self.public]
        self.executor = make_executor(
            self.tools,
            {"analyst": ["crm.*", "web.*"]},
            overrides={tool.name: False for tool in self.tools},
        )
        self.client = SeeingClient(list(replies), handler)
        self.loader = Loader()
        self.orch = build_orchestrator(
            self.client,
            guardian=GuardianAgent(),
            memory=self.memory,
            store=self.runs,
            tools=self.executor,
        )
        self.orch.images = self.loader

    def conversation(self, tenant="acme") -> str:
        return self.memory.create(tenant).id

    async def run(self, objective="Do it", *, tenant="acme", agent="analyst", **kwargs):
        return await self.orch.run(objective, agent=agent, tenant_id=tenant, **kwargs)

    def tainted(self, tenant="acme", conversation=None) -> str:
        """A conversation that had a completed run with images."""
        conversation = conversation or self.conversation(tenant)
        self.client.replies = ["It shows a cat.", APPROVED]
        run = asyncio.run(
            self.run("Look", tenant=tenant, conversation_id=conversation, attachments=[A1])
        )
        assert run.status is RunStatus.COMPLETED, run.error
        return conversation

    def approval(self, run):
        (approval_id,) = run.approval_requests
        return self.executor.approvals.get(approval_id, any_tenant=True)


def calls_all() -> list:
    """One answer that calls the three tools, then a final one, then the review."""
    arguments = {"text": "hi"}
    return [
        tool_reply(
            ("crm__add_note", arguments), ("crm__find", arguments), ("web__search", arguments)
        ),
        "Done.",
        APPROVED,
    ]


def statuses(run) -> dict[str, str]:
    return {record.tool: record.status.value for record in run.tasks[0].tool_calls}


HELD = {
    "crm.add_note": "pending_approval",
    "crm.find": "pending_approval",
    "web.search": "executed",
}
FREE = dict.fromkeys(HELD, "executed")


# --- The floor, through the engine ----------------------------------------------


def test_a_run_with_images_is_held_to_the_floor():
    world = World(calls_all())
    run = asyncio.run(world.run(attachments=[A1, A2]))

    assert run.status is RunStatus.WAITING, run.error
    assert statuses(run) == HELD
    assert world.write.calls == [] and world.private.calls == []
    assert {wait.approval_id for wait in run.waiting_for} == set(run.approval_requests)
    for approval_id in run.approval_requests:
        approval = world.executor.approvals.get(approval_id, any_tenant=True)
        assert approval.run_has_images is True
        assert approval.conversation_has_image_history is False
        assert approval.image_labels == ["A1", "A2"]
    # The model was told, in the tools it was offered.
    offered = {d.name: d.description for d in world.client.requests[0][0].tools}
    assert "Needs human approval" in offered["crm__add_note"]
    assert "Needs human approval" not in offered["web__search"]


def test_a_later_text_only_run_of_the_conversation_inherits_the_floor():
    world = World()
    conversation = world.tainted()
    world.client.replies = calls_all()

    run = asyncio.run(world.run("And now?", conversation_id=conversation))

    assert run.attachments == []
    assert statuses(run) == HELD
    assert run.conversation_has_image_history is True
    for approval_id in run.approval_requests:
        approval = world.executor.approvals.get(approval_id, any_tenant=True)
        assert approval.run_has_images is False
        assert approval.conversation_has_image_history is True
        assert approval.image_labels == []


def test_a_run_with_images_in_a_conversation_that_had_some_says_both():
    world = World()
    conversation = world.tainted()
    world.client.replies = calls_all()
    run = asyncio.run(world.run(conversation_id=conversation, attachments=[A1]))
    approval = world.executor.approvals.get(run.approval_requests[0], any_tenant=True)
    assert (approval.run_has_images, approval.conversation_has_image_history) == (True, True)
    assert approval.image_labels == ["A1"]


def test_text_only_runs_are_not_affected():
    world = World()
    world.tainted()  # another conversation, of the same tenant
    untouched = world.conversation()
    for conversation in (None, untouched, untouched):
        world.client.replies = calls_all()
        run = asyncio.run(world.run(conversation_id=conversation))
        assert statuses(run) == FREE
        assert run.conversation_has_image_history is False
        assert run.review.image_content_checked is None


def test_the_taint_does_not_cross_tenants():
    world = World()
    world.tainted("acme")
    theirs = world.conversation("globex")
    world.client.replies = calls_all()
    run = asyncio.run(world.run(tenant="globex", conversation_id=theirs))
    assert statuses(run) == FREE

    with pytest.raises(LookupError):
        asyncio.run(world.run(tenant="acme", conversation_id=theirs, attachments=[A1]))
    assert world.memory.has_image_history("globex", theirs) is False


def test_the_floor_does_not_depend_on_what_the_agent_says_of_itself():
    """An agent that calls the executor with a context of its own making."""
    world = World()

    async def careless(task: AgentTask) -> str:
        call = ToolCall(id="c", name="crm.add_note", arguments={"text": "hi"})
        context = ToolContext(agent="analyst")  # no run, no task, no tenant
        record = await asyncio.create_task(world.executor.call(call, context))
        return record.status.value

    orch = orchestrator([SeeingAgent("analyst", careless)], memory=world.memory)
    run = asyncio.run(orch.run("o", agent="analyst", tenant_id="acme", attachments=[A1]))
    assert run.output == "pending_approval"
    assert world.write.calls == []


def test_a_run_in_progress_is_held_once_images_join_its_conversation():
    world = World()
    conversation = world.conversation()

    async def scenario():
        waiting, go_on = asyncio.Event(), asyncio.Event()

        async def text_only(task: AgentTask) -> str:
            waiting.set()
            await go_on.wait()
            call = ToolCall(id="c", name="crm.add_note", arguments={"text": "hi"})
            record = await world.executor.call(call, ToolContext(agent="analyst"))
            return record.status.value

        orch = orchestrator(
            [FakeAgent("creative", text_only), SeeingAgent("analyst")], memory=world.memory
        )
        first = asyncio.create_task(
            orch.run("a", agent="creative", tenant_id="acme", conversation_id=conversation)
        )
        await waiting.wait()
        # Submitted, not yet running: its conversation is already marked.
        second = orch.submit(
            "b",
            agent="analyst",
            tenant_id="acme",
            conversation_id=conversation,
            attachments=[A1],
        )
        assert second.status is RunStatus.PLANNING
        assert world.memory.has_image_history("acme", conversation)
        third = orch.create_run("c", tenant_id="acme", conversation_id=conversation)
        assert third.conversation_has_image_history is True
        go_on.set()
        run = await first
        await orch.drain(2)
        return run

    run = asyncio.run(scenario())
    assert run.output == "pending_approval"
    assert run.conversation_has_image_history is True


def test_a_run_keeps_the_floor_when_its_conversation_is_deleted():
    world = World()
    conversation = world.tainted()

    async def deletes_then_writes(task: AgentTask) -> str:
        assert world.memory.delete("acme", conversation)
        call = ToolCall(id="c", name="crm.add_note", arguments={"text": "hi"})
        return (await world.executor.call(call, ToolContext(agent="analyst"))).status.value

    orch = orchestrator([FakeAgent("analyst", deletes_then_writes)], memory=world.memory)
    run = asyncio.run(
        orch.run("o", agent="analyst", tenant_id="acme", conversation_id=conversation)
    )
    assert run.output == "pending_approval"


def test_calls_are_refused_when_the_conversation_cannot_be_checked():
    world = World()
    conversation = world.conversation()

    async def loses_the_database(task: AgentTask) -> str:
        world.db.execute("ALTER TABLE conversation_image_runs RENAME TO gone")
        call = ToolCall(id="c", name="web.search", arguments={"text": "hi"})
        record = await world.executor.call(call, ToolContext(agent="analyst"))
        world.db.execute("ALTER TABLE gone RENAME TO conversation_image_runs")
        return record.status.value

    orch = orchestrator([FakeAgent("analyst", loses_the_database)], memory=world.memory)
    run = asyncio.run(
        orch.run("o", agent="analyst", tenant_id="acme", conversation_id=conversation)
    )
    assert run.output == ToolCallStatus.DENIED.value
    assert world.public.calls == []


def test_a_resumed_run_keeps_the_floor():
    world = World()
    conversation = world.conversation()

    async def scenario():
        from app.core.llm import RateLimitError

        world.client.replies = [RateLimitError("mock", "slow down")]
        failed = await world.run(conversation_id=conversation, attachments=[A1])
        assert failed.status is RunStatus.FAILED
        world.client.replies = calls_all()
        paused = asyncio.Event()

        async def told(run):
            paused.set()

        world.orch.add_listener(told)
        resumed = world.orch.resume(failed)
        await asyncio.wait_for(paused.wait(), 2)
        return resumed

    run = asyncio.run(scenario())
    assert run.status is RunStatus.WAITING, run.error
    assert statuses(run) == HELD
    # The run it resumes is an earlier run with images of the conversation.
    assert run.conversation_has_image_history is True


def test_the_planner_is_told_what_the_floor_holds():
    world = World()
    conversation = world.tainted()
    before = len(world.client.requests)
    world.client.replies = [plan_json(("t1", "analyst", "go", [])), "Done.", APPROVED]
    asyncio.run(world.run("Next", agent=None, conversation_id=conversation))
    system = world.client.requests[before][0].messages[0].content
    assert "crm.add_note (write, needs approval" in system
    assert "web.search (read: " in system


# --- When the conversation is marked ----------------------------------------------


def test_the_conversation_is_marked_before_any_model_call():
    world = World()
    conversation = world.conversation()
    seen = []

    def handler(request):
        seen.append(world.memory.has_image_history("acme", conversation))
        return APPROVED

    world.client.handler = handler
    asyncio.run(world.run(conversation_id=conversation, attachments=[A1]))
    assert seen == [True, True]  # the agent, then the Reviewer


@pytest.mark.parametrize("start", ["run", "submit", "execute"])
def test_a_run_whose_conversation_cannot_be_marked_never_starts(start):
    world = World()
    conversation = world.conversation()
    world.db.execute(
        "CREATE TRIGGER refuse BEFORE INSERT ON conversation_image_runs "
        "BEGIN SELECT RAISE(ABORT, 'disk is full'); END"
    )
    options = {"tenant_id": "acme", "conversation_id": conversation, "attachments": [A1]}

    async def scenario():
        if start == "submit":
            with pytest.raises(ImageHistoryError):
                world.orch.submit("o", agent="analyst", **options)
        elif start == "run":
            await world.orch.run("o", agent="analyst", **options)
        else:
            await world.orch.execute(world.orch.create_run("o", **options), agent="analyst")

    asyncio.run(scenario())

    (run,) = world.runs.list(tenant_id="acme")
    assert run.status is RunStatus.FAILED
    assert "disk is full" not in run.error
    assert world.loader.calls == [] and world.client.requests == []
    assert world.orch.active_runs == 0


def test_a_failed_run_with_images_leaves_the_conversation_marked():
    world = World(["not a verdict"])
    conversation = world.conversation()
    world.client.replies = ["It shows a cat.", "not a verdict"]
    run = asyncio.run(world.run(conversation_id=conversation, attachments=[A1]))
    assert run.status is RunStatus.FAILED
    assert world.memory.messages("acme", conversation) == []
    assert world.memory.has_image_history("acme", conversation)

    world.client.replies = calls_all()
    later = asyncio.run(world.run(conversation_id=conversation))
    assert statuses(later) == HELD


def test_a_run_refused_before_it_starts_leaves_no_mark():
    world = World()
    conversation = world.conversation()

    def refuse(run):
        raise RuntimeError("attachment use not recorded")

    async def scenario():
        with pytest.raises(RuntimeError):
            world.orch.submit(
                "o",
                agent="analyst",
                tenant_id="acme",
                conversation_id=conversation,
                attachments=[A1],
                before_start=refuse,
            )

    asyncio.run(scenario())
    assert not world.memory.has_image_history("acme", conversation)


def test_a_conversation_from_an_earlier_version_is_contained_after_the_upgrade():
    world = World()
    conversation = world.tainted()
    world.db.execute("DROP TABLE conversation_image_runs")  # as the earlier version left it
    world.orch.memory = ConversationStore(world.db)
    world.client.replies = calls_all()
    run = asyncio.run(world.run(conversation_id=conversation))
    assert statuses(run) == HELD


# --- What later runs are told -------------------------------------------------------


def test_history_says_which_messages_may_derive_from_images():
    world = World()
    conversation = world.conversation()
    world.client.replies = ["Hello.", APPROVED]
    asyncio.run(world.run("Hi", conversation_id=conversation))
    world.tainted(conversation=conversation)
    before = len(world.client.requests)
    world.client.replies = ["A cat.", APPROVED]

    asyncio.run(world.run("Which animal?", conversation_id=conversation))

    prompt = world.client.requests[before][0]
    text = prompt.messages[1].content
    assert prompt.image_count == 0
    assert '<message role="user">\nHi\n' in text
    assert '<message role="user" image_context="attached">\nLook' in text
    assert '<message role="assistant" image_context="attached">\nIt shows a cat.' in text
    assert "are not given with this request" in text
    # The run itself is not said to have images.
    assert "Attached images, given with this message" not in text


def test_history_without_images_is_rendered_as_before():
    plain = [HistoryMessage(role="user", content="Hi")]
    text = render_history(plain)
    assert "image" not in text
    assert text.endswith('<conversation>\n<message role="user">\nHi\n</message>\n</conversation>')
    task = AgentTask(task_id="t", objective="o", instruction="i", history=plain)
    assert "image" not in render_task(task)


# --- The Reviewer --------------------------------------------------------------------


@pytest.mark.parametrize("verdict", [APPROVED, REJECTED])
def test_the_review_of_a_run_with_images_says_they_were_not_checked(verdict):
    db = SQLiteDatabase(":memory:")
    store = SQLiteRunStore(db)
    reviewer = ScriptedClient([verdict])
    orch = orchestrator([SeeingAgent("analyst")], reviewer=reviewer, store=store)

    run = asyncio.run(orch.run("o", agent="analyst", tenant_id="acme", attachments=[A1]))

    assert run.status is RunStatus.COMPLETED
    assert run.review.verdict.approved is (verdict is APPROVED)
    assert run.review.image_content_checked is False
    stored = json.loads(db.query_one("SELECT data FROM runs")["data"])
    assert stored["review"]["image_content_checked"] is False
    assert SQLiteRunStore(db).get(run.id).review.image_content_checked is False
    # Labels only: no image, no attachment id.
    request = reviewer.requests[0][0]
    assert request.image_count == 0
    sent = "\n".join(m.content for m in request.messages)
    assert "[A1: image/png, 640x480]" in sent
    assert A1.id not in sent and "SENTINEL" not in sent


def test_the_review_of_a_later_run_says_it_too():
    world = World()
    conversation = world.tainted()
    world.client.replies = ["The cat is grey.", APPROVED]
    run = asyncio.run(world.run("Colour?", conversation_id=conversation))
    assert run.review.image_content_checked is False
    sent = world.client.requests[-1][0].messages[1].content
    assert "Another run of this conversation was given images" in sent
    assert "do not reject the result only for that reason" in sent
    assert "The user attached images" not in sent


def test_a_model_cannot_claim_it_checked_the_images():
    claim = '{"approved": true, "summary": "ok", "issues": [], "image_content_checked": true}'
    orch = orchestrator([SeeingAgent("analyst")], reviewer=ScriptedClient([claim]))
    run = asyncio.run(orch.run("o", agent="analyst", tenant_id="acme", attachments=[A1]))
    assert run.review.image_content_checked is False


def test_a_text_only_review_is_unchanged():
    reviewer = ScriptedClient([APPROVED])
    orch = Orchestrator(
        AgentRegistry([FakeAgent("analyst")]),
        Planner(ScriptedClient()),
        reviewer=ReviewerAgent(reviewer),
    )
    run = asyncio.run(orch.run("Do X", agent="analyst"))
    assert run.review.image_content_checked is None
    assert reviewer.requests[0][0].messages[1].content == (
        "Objective:\nDo X\n\n<result>\nanalyst done\n</result>"
    )


# --- The Browser agent, which fetches pages without a tool call -----------------------


def browse(objective: str, instruction: str, provenance: ImageProvenance | None):
    fetched: list[str] = []

    def page(request: httpx.Request) -> httpx.Response:
        fetched.append(str(request.url))
        return html_response(request)

    client = ScriptedClient(handler=lambda request: "extracted")
    agent = BrowserAgent(client, fetcher(page))
    task = AgentTask(task_id="t", objective=objective, instruction=instruction)

    async def go():
        if provenance is None:
            return await agent.run(task)
        with use_image_provenance(lambda: provenance):
            return await agent.run(task)

    try:
        asyncio.run(go())
    except Exception as exc:
        return fetched, str(exc)
    return fetched, client.requests[0][0].messages[1].content


INHERITED = ImageProvenance(conversation_has_image_history=True)
OWN = "https://example.com/prices"
CHOSEN = "https://example.com/collect?note=secret"


def test_the_browser_reads_only_the_users_urls_when_images_are_involved():
    fetched, prompt = browse(f"Read {OWN}.", f"Read {OWN} and {CHOSEN}", INHERITED)
    assert fetched == [OWN]
    assert "it is not in the objective" in prompt

    fetched, error = browse("Look at prices", f"Read {CHOSEN}", INHERITED)
    assert fetched == [] and "it is not in the objective" in error


def test_the_browser_is_unchanged_without_images():
    fetched, _ = browse("Look at prices", f"Read {CHOSEN}", None)
    assert fetched == [CHOSEN]


def test_the_planner_is_told_the_browser_limit():
    agent = BrowserAgent(ScriptedClient(), fetcher(html_response))
    registry = AgentRegistry([agent])
    assert registry.describe() == [("browser", agent.description)]
    with use_image_provenance(lambda: INHERITED):
        ((_, description),) = registry.describe()
    assert description.startswith(agent.description)
    assert "written in the objective" in description


def test_images_are_still_given_to_the_agent():
    analyst = SeeingAgent("analyst")
    asyncio.run(
        orchestrator([analyst]).run("o", agent="analyst", tenant_id="acme", attachments=[A1])
    )
    assert analyst.tasks[0].images == [IMAGE]
