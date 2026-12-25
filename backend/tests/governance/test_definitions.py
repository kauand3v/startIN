"""The agent registry file: what it accepts, and the mistakes that stop startup."""

import json

import pytest

from app.governance import AgentDefinitions, AgentRegistryError, DataScope
from app.tools import ToolPermissions, ToolRegistry, ToolRisk

from .conftest import NOTE_SCHEMA, crm_tools, definition, grant


def load(tmp_path, data) -> AgentDefinitions:
    path = tmp_path / "agents.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    return AgentDefinitions.load(path)


def check(agents, *, grants=None, tools=None, names=("analyst", "researcher")):
    registry = ToolRegistry((tools or crm_tools()).values())
    permissions = ToolPermissions(grants if grants is not None else {"analyst": ["crm.*"]})
    AgentDefinitions.model_validate({"agents": agents}).validate_against(
        names, registry, permissions
    )


def test_a_file_is_read_and_defaults_to_the_least(tmp_path):
    fields = definition()
    del fields["max_risk"]
    analyst = load(tmp_path, {"agents": {"analyst": fields}}).get("analyst")

    assert (analyst.version, analyst.owner) == ("1.0.0", "Sales operations")
    assert analyst.max_risk is ToolRisk.LOW_RISK_READ
    assert analyst.data_scope == () and analyst.grants == ()


def test_no_file_means_no_registry():
    assert AgentDefinitions.from_env({}) is None
    assert AgentDefinitions.from_env({"AGENT_REGISTRY_PATH": "  "}) is None


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ({"owner": " "}, "owner"),
        ({"version": "1 0"}, "version"),
        ({"environments": []}, "environments"),
        ({"environments": ["staging"]}, "environments"),
        ({"expires_at": "2027-01-01T00:00:00"}, "time zone"),
        ({"data_scope": ["everything"]}, "data_scope"),
        ({"max_risk": "unclassified"}, "max_risk"),
        ({"max_risk": "none"}, "max_risk"),
        ({"grants": [{"tools": []}]}, "tools"),
        ({"grants": [grant("crm.find", arguments={"text": []})]}, "text"),
        ({"grants": [grant("crm.find", arguments={"text": [None]})]}, "text"),
        ({"grants": [grant("crm.find", aproval=True)]}, "aproval"),
        ({"premissions": []}, "premissions"),
    ],
)
def test_an_invalid_definition_stops_startup(tmp_path, fields, problem):
    with pytest.raises(AgentRegistryError, match=problem) as error:
        load(tmp_path, {"agents": {"analyst": definition(**fields)}})
    assert "AGENT_REGISTRY_PATH" in str(error.value)


@pytest.mark.parametrize("missing", ["version", "owner", "organization", "purpose", "environments"])
def test_an_agent_without_an_identity_stops_startup(tmp_path, missing):
    fields = definition()
    del fields[missing]
    with pytest.raises(AgentRegistryError, match=missing):
        load(tmp_path, {"agents": {"analyst": fields}})


def test_a_file_that_cannot_be_used_stops_startup(tmp_path):
    with pytest.raises(AgentRegistryError, match="not found"):
        AgentDefinitions.from_env({"AGENT_REGISTRY_PATH": str(tmp_path / "nope.json")})
    with pytest.raises(AgentRegistryError, match="not readable JSON"):
        load(tmp_path, "{")
    # json would keep the last one: the first definition would silently not count.
    one = json.dumps(definition())
    with pytest.raises(AgentRegistryError, match="repeated key 'analyst'"):
        load(tmp_path, f'{{"agents": {{"analyst": {one}, "analyst": {one}}}}}')


def test_a_credential_in_the_file_stops_startup_and_is_not_shown(tmp_path):
    secret = "ghp_" + "a" * 40
    with pytest.raises(AgentRegistryError, match="must not hold credentials") as error:
        load(tmp_path, {"agents": {"analyst": definition(purpose=f"uses {secret}")}})
    assert secret not in str(error.value)


@pytest.mark.parametrize(
    ("agents", "problem"),
    [
        ({"analist": definition()}, "unknown agent 'analist'"),
        ({"analyst": definition(grants=[grant("crm.fnd")])}, "matches no configured tool"),
        # The registry only narrows the tools file.
        ({"researcher": definition(grants=[grant("crm.find")])}, "not granted to this agent"),
        (
            {"analyst": definition(max_risk="low_risk_read", grants=[grant("crm.note")])},
            "above the agent's max_risk",
        ),
        (
            {"analyst": definition(max_risk="low_risk_read", grants=[grant("crm.peek")])},
            "above the agent's max_risk",
        ),
        (
            {"analyst": definition(grants=[grant("crm.note", arguments={"contact": ["c1"]})])},
            "restricts argument 'contact', which crm.note does not have",
        ),
        (
            {
                "analyst": definition(
                    grants=[grant("crm.note", arguments={"contact_id": ["c1"]}), grant("crm.*")]
                )
            },
            "have no effect",
        ),
    ],
)
def test_a_grant_that_cannot_mean_what_it_says_stops_startup(agents, problem):
    with pytest.raises(AgentRegistryError, match=problem):
        check(agents)


def test_a_limit_on_arguments_needs_a_closed_schema():
    tools = crm_tools()
    tools["crm.note"].input_schema = {
        key: value for key, value in NOTE_SCHEMA.items() if key != "additionalProperties"
    }
    agents = {"analyst": definition(grants=[grant("crm.note", arguments={"contact_id": ["c1"]})])}
    with pytest.raises(AgentRegistryError, match="additionalProperties"):
        check(agents, tools=tools)


def test_a_wider_grant_for_a_while_may_stand_next_to_a_limited_one():
    check(
        {
            "analyst": definition(
                grants=[
                    grant("crm.note", arguments={"contact_id": ["c1"]}),
                    grant("crm.note", expires_at="2027-01-01T00:00:00Z"),
                ]
            )
        }
    )


def test_grants_need_tools_to_be_on():
    definitions = AgentDefinitions.model_validate(
        {"agents": {"analyst": definition(grants=[grant("crm.find")])}}
    )
    with pytest.raises(AgentRegistryError, match="TOOLS_ENABLED is false"):
        definitions.validate_against(["analyst"], None, None)


def test_the_revision_follows_the_content():
    def revision(**fields):
        agents = {"agents": {"analyst": definition(**fields)}}
        return AgentDefinitions.model_validate(agents).get("analyst").revision()

    assert revision() == revision()
    changes = [
        {"owner": "Someone else"},
        {"max_risk": "sensitive_read"},
        {"data_scope": [DataScope.DOCUMENTS]},
        {"expires_at": "2027-01-01T00:00:00Z"},
        {"grants": [grant("crm.find")]},
        {"grants": [grant("crm.find", requires_approval=True)]},
    ]
    assert len({revision(), *(revision(**change) for change in changes)}) == len(changes) + 1
