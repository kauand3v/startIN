"""The approval floor of runs with images, and of later runs of their conversation."""

import asyncio
from pathlib import Path

import pytest

from app.integrations.slack import slack_tools
from app.security import SandboxSettings
from app.security.tenants import TenantPermissions
from app.tools import (
    TEXT_ONLY,
    ImageProvenance,
    ReadRisk,
    RestConnector,
    RestConnectorConfig,
    ToolAccess,
    ToolCallStatus,
    ToolRegistry,
    ToolRisk,
    ToolsConfig,
    current_image_provenance,
    use_image_provenance,
)
from app.tools.sandbox import sandbox_tools
from tests.integrations.conftest import FakeSlack, slack_settings

from .conftest import EchoTool, call, context, make_executor

DIRECT = ImageProvenance(run_has_images=True, image_labels=("A1", "A2"))
INHERITED = ImageProvenance(conversation_has_image_history=True)

LOW = {"access": ToolAccess.READ, "read_risk": ReadRisk.LOW}
SENSITIVE = {"access": ToolAccess.READ, "read_risk": ReadRisk.SENSITIVE}
UNCLASSIFIED = {"access": ToolAccess.READ}
WRITE = {"access": ToolAccess.WRITE}


def run_call(executor, provenance=None, tool_call=None, ctx=None):
    async def go():
        if provenance is None:
            return await executor.call(tool_call or call(text="hi"), ctx or context())
        with use_image_provenance(lambda: provenance):
            return await executor.call(tool_call or call(text="hi"), ctx or context())

    return asyncio.run(go())


def executor_for(tool, **options):
    return make_executor([tool], {"analyst": ["demo.*"]}, **options)


# --- Classification -----------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "risk"),
    [
        (LOW, ToolRisk.LOW_RISK_READ),
        (SENSITIVE, ToolRisk.SENSITIVE_READ),
        (UNCLASSIFIED, ToolRisk.UNCLASSIFIED),
        (WRITE, ToolRisk.WRITE),
    ],
)
def test_a_tool_is_one_of_four_risks(kind, risk):
    assert EchoTool(**kind).risk is risk


def test_the_registry_refuses_a_write_tool_that_claims_a_read_risk():
    with pytest.raises(ValueError, match="read_risk"):
        ToolRegistry([EchoTool(access=ToolAccess.WRITE, read_risk=ReadRisk.LOW)])


def test_the_registry_refuses_an_unknown_read_risk():
    with pytest.raises(ValueError, match="read_risk"):
        ToolRegistry([EchoTool(read_risk="harmless")])


def connector(**operation) -> dict:
    return {
        "name": "crm",
        "base_url": "https://crm.example.com",
        "operations": [{"name": "op", "description": "An operation.", "path": "/x", **operation}],
    }


def rest_tool(**operation):
    return RestConnector(RestConnectorConfig.model_validate(connector(**operation))).tools()[0]


@pytest.mark.parametrize(
    ("operation", "risk"),
    [
        ({"method": "GET"}, ToolRisk.UNCLASSIFIED),
        ({"method": "GET", "read_risk": "low"}, ToolRisk.LOW_RISK_READ),
        ({"method": "GET", "read_risk": "sensitive"}, ToolRisk.SENSITIVE_READ),
        ({"method": "GET", "access": "write"}, ToolRisk.WRITE),
        ({"method": "POST"}, ToolRisk.WRITE),
        # Declared a read, but the method can change data: a write for the floor.
        ({"method": "POST", "access": "read"}, ToolRisk.WRITE),
        ({"method": "DELETE", "access": "read"}, ToolRisk.WRITE),
    ],
)
def test_a_connector_operation_is_classified_by_the_tools_file(operation, risk):
    assert rest_tool(**operation).risk is risk


@pytest.mark.parametrize(
    "operation",
    [
        {"method": "POST", "read_risk": "low"},
        {"method": "POST", "access": "read", "read_risk": "low"},
        {"method": "GET", "access": "write", "read_risk": "low"},
        {"method": "GET", "read_risk": "harmless"},
    ],
)
def test_the_tools_file_cannot_declare_a_read_risk_for_what_may_write(operation):
    with pytest.raises(ValueError, match="read_risk"):
        RestConnectorConfig.model_validate(connector(**operation))


# --- The floor ----------------------------------------------------------------


@pytest.mark.parametrize("provenance", [DIRECT, INHERITED])
@pytest.mark.parametrize("kind", [SENSITIVE, UNCLASSIFIED, WRITE])
def test_all_but_low_risk_reads_are_held_even_when_the_configuration_says_no(kind, provenance):
    tool = EchoTool(**kind)
    executor = executor_for(tool, overrides={"demo.echo": False})

    record = run_call(executor, provenance)

    assert record.status is ToolCallStatus.PENDING_APPROVAL
    assert tool.calls == []
    approval = executor.approvals.get(record.approval_id)
    assert approval.arguments == {"text": "hi"}


@pytest.mark.parametrize("provenance", [DIRECT, INHERITED])
def test_a_low_risk_read_stays_automatic(provenance):
    tool = EchoTool(**LOW)
    record = run_call(executor_for(tool), provenance)
    assert record.status is ToolCallStatus.EXECUTED
    assert tool.calls == [{"text": "hi"}]


def test_the_policy_can_still_ask_for_more_than_the_floor():
    tool = EchoTool(**LOW)
    record = run_call(executor_for(tool, overrides={"demo.echo": True}), DIRECT)
    assert record.status is ToolCallStatus.PENDING_APPROVAL


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_a_write_method_declared_a_read_is_held(method):
    tool = rest_tool(method=method, access="read")
    executor = make_executor([tool], {"analyst": ["crm.*"]}, overrides={"crm.op": False})
    record = run_call(executor, DIRECT, call("crm__op"))
    assert record.status is ToolCallStatus.PENDING_APPROVAL


@pytest.mark.parametrize(
    ("kind", "overrides", "status"),
    [
        (LOW, None, ToolCallStatus.EXECUTED),
        (SENSITIVE, None, ToolCallStatus.EXECUTED),
        (UNCLASSIFIED, None, ToolCallStatus.EXECUTED),
        (UNCLASSIFIED, {"demo.echo": True}, ToolCallStatus.PENDING_APPROVAL),
        (WRITE, None, ToolCallStatus.PENDING_APPROVAL),
        (WRITE, {"demo.echo": False}, ToolCallStatus.EXECUTED),
    ],
)
@pytest.mark.parametrize("provenance", [None, TEXT_ONLY])
def test_text_only_runs_follow_the_policy_alone(kind, overrides, status, provenance):
    record = run_call(executor_for(EchoTool(**kind), overrides=overrides), provenance)
    assert record.status is status


def test_the_floor_denies_when_approvals_are_not_configured():
    tool = EchoTool(**WRITE)
    executor = executor_for(tool, overrides={"demo.echo": False}, with_approvals=False)
    record = run_call(executor, DIRECT)
    assert record.status is ToolCallStatus.DENIED
    assert tool.calls == []


def test_a_call_is_refused_when_its_provenance_cannot_be_read():
    tool = EchoTool(**LOW)
    executor = executor_for(tool)

    def unreadable():
        raise RuntimeError("database is locked")

    async def go():
        with use_image_provenance(unreadable):
            return await executor.call(call(text="hi"), context())

    record = asyncio.run(go())

    assert record.status is ToolCallStatus.DENIED
    assert "database" not in record.error
    assert tool.calls == []


def test_a_model_cannot_downgrade_a_tool_with_its_arguments():
    schema = {"type": "object", "properties": {"text": {"type": "string"}}}
    tool = EchoTool(schema=schema, **SENSITIVE)
    executor = executor_for(tool)
    downgrade = call(text="hi", read_risk="low", risk="low_risk_read", requires_approval=False)
    record = run_call(executor, DIRECT, downgrade)
    assert record.status is ToolCallStatus.PENDING_APPROVAL
    assert executor.registry.get("demo.echo").risk is ToolRisk.SENSITIVE_READ


def test_permissions_and_tenants_are_checked_before_the_floor():
    ungranted, owned, refused = EchoTool("demo.a"), EchoTool("demo.b"), EchoTool("demo.c")
    owned.tenant_id = "globex"
    executor = make_executor([ungranted, owned, refused], {"analyst": ["demo.b", "demo.c"]})
    executor.tenant_permissions = TenantPermissions.model_validate(
        {"tenants": {"acme": {"tools": ["demo.b"]}}}
    )
    for name in ("demo__a", "demo__b", "demo__c"):
        record = run_call(executor, DIRECT, call(name, text="hi"), context(tenant_id="acme"))
        assert record.status is ToolCallStatus.DENIED, name
    assert executor.approvals.list(any_tenant=True) == []


def test_the_guardian_still_blocks_before_anything_is_held():
    executor = executor_for(EchoTool(**WRITE))
    record = run_call(executor, DIRECT, call(text="a forbidden word"))
    assert record.status is ToolCallStatus.DENIED
    assert record.arguments_withheld
    assert executor.approvals.list(any_tenant=True) == []


def test_an_approved_call_runs_once_with_the_stored_arguments():
    tool = EchoTool(**WRITE)
    executor = executor_for(tool, overrides={"demo.echo": False})

    async def go():
        with use_image_provenance(lambda: DIRECT):
            record = await executor.call(call(text="hi"), context())
        return await executor.approvals.approve(record.approval_id, decided_by="key:1")

    approval = asyncio.run(go())
    assert approval.status == "executed"
    assert tool.calls == [{"text": "hi"}]


# --- What the model and the planner are told ----------------------------------


def test_definitions_and_summary_say_which_tools_the_floor_holds():
    tools = [EchoTool("demo.low", **LOW), EchoTool("demo.open"), EchoTool("demo.write", **WRITE)]
    executor = make_executor(tools, {"analyst": ["demo.*"]}, overrides={"demo.write": False})
    toolbox = executor.toolbox("analyst")

    def noted():
        return [d.name for d in toolbox.definitions() if "Needs human approval" in d.description]

    assert noted() == []
    assert "needs approval" not in toolbox.summary()
    with use_image_provenance(lambda: INHERITED):
        assert noted() == ["demo__open", "demo__write"]
        assert toolbox.summary().count("needs approval") == 2

    def unreadable():
        raise RuntimeError("down")

    with use_image_provenance(unreadable):
        assert noted() == ["demo__open", "demo__write"]


# --- Provenance of the request ------------------------------------------------


@pytest.mark.parametrize(
    ("provenance", "expected"),
    [
        (DIRECT, (True, False, ["A1", "A2"])),
        (INHERITED, (False, True, [])),
        (
            ImageProvenance(
                run_has_images=True, conversation_has_image_history=True, image_labels=("A1",)
            ),
            (True, True, ["A1"]),
        ),
        (None, (False, False, [])),
    ],
)
def test_an_approval_records_the_provenance_of_the_call(provenance, expected):
    executor = executor_for(EchoTool(**WRITE))
    record = run_call(executor, provenance)
    approval = executor.approvals.get(record.approval_id)
    assert (
        approval.run_has_images,
        approval.conversation_has_image_history,
        approval.image_labels,
    ) == expected


def test_provenance_ends_with_its_block():
    with use_image_provenance(lambda: DIRECT):
        assert current_image_provenance() is DIRECT
        assert current_image_provenance().restricted
    assert current_image_provenance() is TEXT_ONLY
    assert not TEXT_ONLY.restricted


def test_provenance_reaches_the_tasks_a_run_starts():
    tool = EchoTool(**WRITE)
    executor = executor_for(tool, overrides={"demo.echo": False})

    async def go():
        with use_image_provenance(lambda: DIRECT):
            return await asyncio.create_task(executor.call(call(text="hi"), context()))

    assert asyncio.run(go()).status is ToolCallStatus.PENDING_APPROVAL


# --- Built-in tools -----------------------------------------------------------


def test_built_in_tools_are_classified_in_code():
    slack = slack_tools(slack_settings(), FakeSlack().client())
    built_in = {tool.name: tool.risk for tool in [*slack, *sandbox_tools(SandboxSettings())]}
    assert built_in == {
        "slack.post_message": ToolRisk.WRITE,
        "slack.read_messages": ToolRisk.SENSITIVE_READ,
        # Computes in a container without network or host files.
        "sandbox.run_python": ToolRisk.LOW_RISK_READ,
    }


def test_the_example_tools_file_classifies_its_reads():
    config = ToolsConfig.load(Path(__file__).parents[2] / "tools.example.json")
    (crm,) = config.connectors
    tools = RestConnector.from_env(crm, {"CRM_API_TOKEN": "t"}).tools()
    assert {tool.name: tool.risk for tool in tools} == {
        "crm.find_contacts": ToolRisk.SENSITIVE_READ,
        "crm.add_note": ToolRisk.WRITE,
    }
