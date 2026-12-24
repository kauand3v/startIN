"""The agent policy at the tool boundary: it narrows what the tools file
allows, is asked at every call and again at the approval, and lifts nothing."""

import asyncio

import pytest

from app.core.llm import ToolCall
from app.governance import ALL_TENANTS
from app.security import AuditLog, InMemoryAuditStore
from app.tools import (
    ApprovalStatus,
    ImageProvenance,
    ToolCallStatus,
    use_image_provenance,
)
from tests.tools.conftest import Clock, call, context, make_executor

from .conftest import at, crm_tools, definition, governance, grant

ACME = {"tenant_id": "acme"}


class Boundary:
    """An executor with the CRM tools and an agent policy."""

    def __init__(self, analyst=None, *, tool_grants=("crm.*",), overrides=None):
        self.tools = crm_tools()
        self.clock = Clock()
        self.audit = AuditLog(InMemoryAuditStore())
        self.policy = governance(
            {"analyst": definition(**analyst)} if analyst is not None else None,
            clock=self.clock,
            audit=self.audit,
        )
        self.executor = make_executor(
            list(self.tools.values()),
            {"analyst": list(tool_grants)},
            overrides=overrides,
            clock=self.clock,
        )
        self.executor.audit = self.audit
        self.executor.approvals.audit = self.audit
        self.executor.agent_policy = self.policy

    def call(self, tool, agent="analyst", **arguments):
        name = tool.replace(".", "__")
        return asyncio.run(
            self.executor.call(call(name, **arguments), context(agent=agent, **ACME))
        )

    def approve(self, record):
        approvals = self.executor.approvals
        return asyncio.run(
            approvals.approve(record.approval_id, decided_by="key:b", tenant_id="acme")
        )

    def offered(self):
        return [tool.name for tool in self.executor.toolbox("analyst").tools_for("acme")]


def test_a_call_needs_a_grant_in_the_registry_as_well():
    b = Boundary({"grants": [grant("crm.find")]})

    allowed = b.call("crm.find", text="x")
    refused = b.call("crm.export", text="x")

    assert allowed.status is ToolCallStatus.EXECUTED and allowed.denied_by is None
    assert refused.status is ToolCallStatus.DENIED and refused.denied_by == "tool_not_granted"
    assert refused.error.startswith("refused by the agent policy: ")
    assert b.tools["crm.export"].calls == []
    assert b.offered() == ["crm.find"]  # the model is not shown the others

    refused_event, allowed_event = b.audit.list(tenant_id="acme", action="tool.called")
    revision = b.policy.identity("analyst").revision
    assert allowed_event.details["agent_revision"] == revision
    assert "denied_by" not in allowed_event.details
    assert refused_event.details["denied_by"] == "tool_not_granted"


def test_the_registry_does_not_widen_the_tools_file():
    b = Boundary({"grants": [grant("crm.*")]}, tool_grants=["crm.find"])
    refused = b.call("crm.note", contact_id="c1", text="x")
    assert refused.status is ToolCallStatus.DENIED
    assert "not available to this agent" in refused.error
    assert b.tools["crm.note"].calls == [] and b.offered() == ["crm.find"]


def test_a_refusal_says_nothing_about_the_arguments_of_a_tool_that_is_not_granted():
    b = Boundary({"grants": [grant("crm.find")]})
    record = b.call("crm.note", wrong="x")
    assert record.denied_by == "tool_not_granted" and record.arguments == {}
    assert "wrong" not in record.for_model() and "invalid" not in record.for_model()


def test_a_tool_can_be_called_by_either_name_and_is_the_same_tool():
    b = Boundary({"grants": [grant("crm.find")]})
    for name in ("crm.note", "crm__note"):
        record = asyncio.run(
            b.executor.call(
                ToolCall(id="1", name=name, arguments={"contact_id": "c1"}), context(**ACME)
            )
        )
        assert record.denied_by == "tool_not_granted"


def test_the_registry_adds_an_approval_and_removes_none():
    # The tools file lets notes run without approval; the registry asks for it.
    b = Boundary(
        {"grants": [grant("crm.*", requires_approval=True)]}, overrides={"crm.note": False}
    )
    assert b.call("crm.note", contact_id="c1", text="x").status is ToolCallStatus.PENDING_APPROVAL
    assert b.call("crm.find", text="x").status is ToolCallStatus.PENDING_APPROVAL
    definitions = b.executor.toolbox("analyst").definitions("acme")
    assert all("Needs human approval" in d.description for d in definitions)

    # And the other way round: a grant without approval does not lift the default.
    b = Boundary({"grants": [grant("crm.*", requires_approval=False)]})
    assert b.call("crm.note", contact_id="c1", text="x").status is ToolCallStatus.PENDING_APPROVAL
    assert b.call("crm.find", text="x").status is ToolCallStatus.EXECUTED


def test_the_registry_does_not_lift_the_floor_of_runs_with_images():
    b = Boundary({"grants": [grant("crm.*")]}, overrides={"crm.note": False, "crm.peek": False})
    with use_image_provenance(lambda: ImageProvenance(run_has_images=True)):
        held = [
            b.call("crm.note", contact_id="c1", text="x"),
            b.call("crm.export", text="x"),
            b.call("crm.peek", text="x"),
        ]
        read = b.call("crm.find", text="x")
    assert {r.status for r in held} == {ToolCallStatus.PENDING_APPROVAL}
    assert read.status is ToolCallStatus.EXECUTED


def test_the_guardian_still_checks_what_the_registry_allows():
    b = Boundary({"grants": [grant("crm.*")]})
    record = b.call("crm.find", text="forbidden")
    assert record.status is ToolCallStatus.DENIED and record.arguments_withheld
    assert record.denied_by is None and b.tools["crm.find"].calls == []


def test_a_call_with_other_arguments_is_neither_run_nor_held():
    b = Boundary(
        {"grants": [grant("crm.note", arguments={"contact_id": ["c42"]})]},
        overrides={"crm.note": False},
    )
    for arguments in (
        {"contact_id": "c99", "text": "x"},
        {"contact_id": ["c42", "c99"], "text": "x"},
        {"text": "x"},
    ):
        record = b.call("crm.note", **arguments)
        assert record.status is ToolCallStatus.DENIED
        assert record.denied_by == "argument_not_allowed"
        assert record.arguments == arguments  # what was tried is kept with the run
        assert "c42" not in record.for_model()  # and the model is not told what would work
    assert b.executor.approvals.list(tenant_id="acme") == []
    assert b.tools["crm.note"].calls == []

    assert b.call("crm.note", contact_id="c42", text="x").status is ToolCallStatus.EXECUTED


def test_an_approval_records_which_definition_asked():
    b = Boundary({"version": "2.1.0", "grants": [grant("crm.note")]})
    held = b.call("crm.note", contact_id="c1", text="x")
    approval = b.executor.approvals.get(held.approval_id, tenant_id="acme")
    assert approval.agent_version == "2.1.0"
    assert approval.agent_revision == b.policy.identity("analyst").revision

    done = b.approve(held)
    assert done.status is ApprovalStatus.EXECUTED
    assert b.tools["crm.note"].calls == [{"contact_id": "c1", "text": "x"}]


@pytest.mark.parametrize("scope", ["acme", ALL_TENANTS])
def test_an_approved_call_does_not_run_for_an_agent_suspended_meanwhile(scope):
    b = Boundary()  # no registry: the kill switch works without one
    held = b.call("crm.note", contact_id="c1", text="x")
    b.policy.suspend("analyst", scope=scope, reason="odd notes", actor="cli")

    done = b.approve(held)

    assert done.status is ApprovalStatus.FAILED and "is suspended" in done.error
    assert b.tools["crm.note"].calls == []
    event = b.audit.list(tenant_id="acme", action="tool.called")[0]
    assert (event.actor, event.outcome.value) == ("key:b", "denied")
    assert event.details["denied_by"] == "agent_suspended"


def test_an_approved_call_does_not_run_once_the_grant_expired():
    b = Boundary({"grants": [grant("crm.note", expires_at=at(minutes=30))]})
    held = b.call("crm.note", contact_id="c1", text="x")
    b.clock.advance(1800)  # the approval itself is open for an hour

    done = b.approve(held)
    assert done.status is ApprovalStatus.FAILED and "expired" in done.error
    assert b.tools["crm.note"].calls == []


def test_an_approved_call_does_not_run_when_the_definition_no_longer_allows_it():
    b = Boundary({"grants": [grant("crm.note", arguments={"contact_id": ["c1"]})]})
    held = b.call("crm.note", contact_id="c1", text="x")
    # The backend restarts with a narrower file; the pending approval is kept.
    b.executor.agent_policy = governance(
        {"analyst": definition(grants=[grant("crm.note", arguments={"contact_id": ["c2"]})])},
        clock=b.clock,
    )
    done = b.approve(held)
    assert done.status is ApprovalStatus.FAILED
    assert "contact_id" in done.error and "c2" not in done.error
    assert b.tools["crm.note"].calls == []


def test_a_suspension_counts_for_the_next_call_of_a_task_in_progress():
    b = Boundary({"grants": [grant("crm.find")]})
    assert b.call("crm.find", text="1").status is ToolCallStatus.EXECUTED
    b.policy.suspend("analyst", scope="acme", reason="x", actor="key:a")
    assert b.call("crm.find", text="2").denied_by == "agent_suspended"
    assert b.offered() == []
    b.policy.reinstate("analyst", scope="acme", actor="key:a")
    assert b.call("crm.find", text="3").status is ToolCallStatus.EXECUTED
    assert [c["text"] for c in b.tools["crm.find"].calls] == ["1", "3"]
