"""GET /api/v1/workspace: what a key can see and do. Agents and models are fakes or
never called, so nothing reaches a provider."""

import json

import pytest
from fastapi.testclient import TestClient

from app.agents import AgentRegistry, GuardianAgent, LLMAgent, ReviewerAgent
from app.core.llm import LLMSettings, ModelRef, build_router
from app.main import Services, create_app
from app.orchestration import OrchestrationSettings, Orchestrator, Planner
from app.security.tenants import TenantPermissions
from tests.governance.conftest import governance
from tests.runtime.conftest import FakeAgent, ScriptedClient
from tests.test_auth_api import World, bearer, settings

URL = "/api/v1/workspace"
SECRETS = ("sk-openai-secret-value", "sk-ant-secret-value", "internal-ollama.example")


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    w.viewer = w.keys.create("acme", "vic", role="viewer")
    w.approver = w.keys.create("acme", "april", role="approver")
    w.models = build_router(
        LLMSettings.from_env(
            {
                "DEFAULT_MODEL": "openai/gpt-4o",
                "FALLBACK_MODEL": "ollama/llama3.1",
                "OPENAI_API_KEY": SECRETS[0],
                "ANTHROPIC_API_KEY": SECRETS[1],
                "OLLAMA_BASE_URL": f"http://{SECRETS[2]}:11434",
                "MODEL_ROUTES": json.dumps({"analyst": "anthropic/claude-sonnet-5-6"}),
            }
        )
    )
    w.orchestrator = Orchestrator(
        AgentRegistry([FakeAgent("analyst", description="Analyses."), FakeAgent("creative")]),
        Planner(ScriptedClient()),
        reviewer=ReviewerAgent(ScriptedClient()),
        guardian=GuardianAgent(),
        settings=OrchestrationSettings(max_plan_tasks=6),
        audit=w.audit,
    )
    built = w.factory

    def factory(s) -> Services:
        services = built(s)
        services.models = w.models
        return services

    w.factory = factory
    yield w
    w.db.close()


def get(world, key, **overrides) -> dict:
    with world.client(**overrides) as c:
        response = c.get(URL, headers=bearer(key))
    assert response.status_code == 200, response.text
    return response.json()


def test_it_needs_a_key_and_the_runs_api(world, client):
    assert client.get(URL).status_code == 404  # runs API off
    with world.client() as c:
        assert c.get(URL).status_code == 401
        refused = c.get(URL, headers={**bearer(world.alice), "X-Tenant-ID": "globex"})
        assert refused.status_code == 403


def test_the_principal_has_the_permissions_of_its_role(world):
    viewer = get(world, world.viewer)["principal"]
    approver = get(world, world.approver)["principal"]

    assert viewer["id"] == f"key:{world.viewer.key.id}" and viewer["name"] == "vic"
    assert (viewer["role"], viewer["tenant_id"], viewer["auth_mode"]) == (
        "viewer",
        "acme",
        "api_keys",
    )
    assert "runs:read" in viewer["permissions"] and "runs:write" not in viewer["permissions"]
    assert "approvals:decide" in approver["permissions"]
    assert "audit:read" not in approver["permissions"]


def test_features_and_limits_are_the_server_settings(world):
    body = get(world, world.alice, runs_max_active_per_tenant=3)

    assert body["features"] == {
        "memory": False,
        "knowledge": False,
        "tools": True,
        "attachments": False,
        "image_input": False,
        "voice": False,
        "slack": False,
        "review": True,
    }
    assert body["limits"]["max_plan_tasks"] == 6
    assert body["limits"]["max_active_runs_per_tenant"] == 3
    assert body["limits"]["document_max_bytes"] is None
    assert body["limits"]["objective_max_chars"] == 20_000


def test_agents_come_with_their_model_chain(world):
    agents = {a["name"]: a for a in get(world, world.viewer)["agents"]}

    assert list(agents) == ["planner", "analyst", "creative", "reviewer", "guardian"]
    assert agents["analyst"]["models"] == ["anthropic/claude-sonnet-5-6"]
    assert agents["creative"]["models"] == ["openai/gpt-4o", "ollama/llama3.1"]
    assert agents["guardian"]["models"] == [] and agents["guardian"]["system"] is True
    assert agents["analyst"]["system"] is False and agents["analyst"]["description"] == "Analyses."


def test_descriptions_leave_out_the_tools(world):
    # The full description names every tool granted, those of other tenants too.
    world.orchestrator.agents = AgentRegistry(
        [
            LLMAgent(
                "analyst",
                "Analyses. Tools: rival_crm.read.",
                "prompt",
                ScriptedClient(),
                planner_description="Analyses.",
            )
        ]
    )
    agent = next(a for a in get(world, world.viewer)["agents"] if not a["system"])
    assert agent["description"] == "Analyses."


def test_a_tenant_sees_only_its_agents(world):
    world.orchestrator.tenant_permissions = TenantPermissions.model_validate(
        {"tenants": {"globex": {"agents": ["creative"], "tools": []}}}
    )
    body = get(world, world.bob)

    names = [a["name"] for a in body["agents"]]
    assert names == ["planner", "creative", "reviewer", "guardian"]
    # The other agent's model chain is not shown either.
    assert "claude" not in json.dumps(body["providers"]) and "analyst" not in json.dumps(body)


def test_a_suspended_agent_stays_in_the_list_and_says_it_gets_no_work(world):
    # Left out, nobody could open it in the Control Center to reinstate it.
    policy = governance(None, db=world.db, audit=world.audit)
    world.orchestrator.governance = policy
    policy.suspend("analyst", scope="acme", reason="odd notes", actor="key:a")

    def available(key):
        return {a["name"]: a["available"] for a in get(world, key)["agents"]}

    everyone = ["planner", "analyst", "creative", "reviewer", "guardian"]
    assert available(world.viewer) == {name: name != "analyst" for name in everyone}
    assert all(available(world.bob).values())  # another tenant


def test_providers_say_what_is_configured_and_how_the_last_call_went(world):
    before = {p["name"]: p for p in get(world, world.viewer)["providers"]}
    assert list(before) == ["anthropic", "google", "ollama", "openai"]
    assert before["google"] == {"name": "google", "configured": False, "models": []}
    (gpt,) = before["openai"]["models"]
    assert gpt == {
        "ref": "openai/gpt-4o",
        "used_by": ["default", "planner", "creative", "reviewer"],
        "circuit": "closed",
        "last_call": None,
    }

    breakers = world.models.breakers
    breakers.success(ref := ModelRef.parse("openai/gpt-4o"), breakers.acquire(ref))
    down = ModelRef.parse("ollama/llama3.1")
    for _ in range(breakers.failure_threshold):
        breakers.failure(down, breakers.acquire(down))
    after = {p["name"]: p for p in get(world, world.viewer)["providers"]}

    assert after["openai"]["models"][0]["last_call"] == "ok"
    (llama,) = after["ollama"]["models"]
    assert (llama["circuit"], llama["last_call"]) == ("open", "failed")


def test_a_call_in_flight_says_nothing_yet(world):
    breakers = world.models.breakers
    ref = ModelRef.parse("openai/gpt-4o")
    ticket = breakers.acquire(ref)
    assert breakers.last_call_ok(ref) is None
    breakers.success(ref, ticket)
    assert breakers.last_call_ok(ref) is True


def test_it_holds_no_secret_and_no_address(world):
    text = json.dumps(get(world, world.alice))
    assert not any(secret in text for secret in SECRETS)
    assert "http" not in text


def test_without_a_router_no_provider_is_claimed(world):
    world.models = None
    body = get(world, world.alice)
    assert body["default_models"] == []
    assert not any(p["configured"] for p in body["providers"])


def test_the_shared_key_works_without_a_tenant(world):
    key = "s" * 40
    app = create_app(
        settings(auth_mode="shared_key", runs_api_key=key), services_factory=world.factory
    )
    with TestClient(app) as c:
        body = c.get(URL, headers={"X-API-Key": key}).json()
    assert body["principal"]["tenant_id"] is None
    assert body["principal"]["auth_mode"] == "shared_key"
