"""The decisions of the agent policy, and suspending agents."""

import sqlite3

import pytest

from app.core.db import SQLiteDatabase
from app.governance import (
    ALL_TENANTS,
    DENIAL_CODES,
    AlreadySuspendedError,
    DataScope,
    NotSuspendedError,
)
from app.tools import ToolPermissions, ToolRegistry
from tests.tools.conftest import Clock

from .conftest import at, crm_tools, definition, governance, grant

TOOLS = crm_tools()


def code(decision):
    assert decision.allowed == (decision.code is None)
    assert decision.code is None or decision.code in DENIAL_CODES
    return decision.code


def test_without_a_registry_only_a_suspension_stops_an_agent():
    policy = governance()

    assert not policy.enforced and policy.identity("analyst") is None
    assert code(policy.check_agent("analyst", "acme")) is None
    assert code(policy.check_call("analyst", TOOLS["crm.note"], {}, "acme")) is None
    assert policy.allows_data("analyst", DataScope.DOCUMENTS)

    policy.suspend("analyst", scope="acme", reason="odd notes", actor="key:a")
    assert code(policy.check_agent("analyst", "acme")) == "agent_suspended"
    assert code(policy.check_call("analyst", TOOLS["crm.note"], {}, "acme")) == "agent_suspended"


def test_with_a_registry_what_it_does_not_say_is_refused():
    policy = governance({"analyst": definition(grants=[grant("crm.find")])})

    assert code(policy.check_agent("analyst", "acme")) is None
    assert code(policy.check_agent("creative", "acme")) == "agent_not_registered"
    assert code(policy.check_tool("analyst", TOOLS["crm.find"], "acme")) is None
    assert code(policy.check_tool("analyst", TOOLS["crm.note"], "acme")) == "tool_not_granted"
    assert code(policy.check_tool("creative", TOOLS["crm.find"], None)) == "agent_not_registered"
    assert code(policy.check_grants("creative", TOOLS["crm.find"])) == "agent_not_registered"


def test_an_agent_runs_only_in_its_environments():
    agents = {"analyst": definition(environments=["development", "test"])}
    assert code(governance(agents).check_agent("analyst", None)) is None
    production = governance(agents, environment="production")
    assert code(production.check_agent("analyst", None)) == "agent_environment"


def test_an_agent_and_a_grant_stop_at_their_expiry():
    clock = Clock()
    policy = governance(
        {
            "analyst": definition(
                expires_at=at(days=2),
                grants=[grant("crm.find", expires_at=at(days=1)), grant("crm.export")],
            )
        },
        clock=clock,
    )
    find, export = TOOLS["crm.find"], TOOLS["crm.export"]

    assert code(policy.check_tool("analyst", find, "acme")) is None
    clock.advance(86_400)  # exactly at expires_at: over
    assert code(policy.check_tool("analyst", find, "acme")) == "grant_expired"
    assert policy.grants_for("analyst", find) == []
    assert code(policy.check_tool("analyst", export, "acme")) is None
    clock.advance(86_400)
    assert code(policy.check_agent("analyst", "acme")) == "agent_expired"
    assert code(policy.check_tool("analyst", export, "acme")) == "agent_expired"


@pytest.mark.parametrize(
    ("max_risk", "allowed"),
    [
        ("low_risk_read", {"crm.find"}),
        # A read nobody classified counts as sensitive.
        ("sensitive_read", {"crm.find", "crm.export", "crm.peek"}),
        ("write", {"crm.find", "crm.export", "crm.peek", "crm.note"}),
    ],
)
def test_a_wildcard_grants_nothing_above_the_risk_of_the_agent(max_risk, allowed):
    policy = governance({"analyst": definition(max_risk=max_risk, grants=[grant("crm.*")])})

    decisions = {name: policy.check_tool("analyst", tool, "acme") for name, tool in TOOLS.items()}
    assert {name for name, decision in decisions.items() if decision.allowed} == allowed
    refused = {code(d) for d in decisions.values() if not d.allowed}
    assert refused <= {"tool_risk"}


@pytest.mark.parametrize(
    ("contact_id", "allowed"),
    [
        ("c42", True),
        (7, True),
        (["c42"], True),
        (["c42", 7], True),
        ("c99", False),
        ("C42", False),
        (" c42", False),
        ("c42\u200b", False),  # looks the same
        ("с42", False),  # noqa: RUF001 - a Cyrillic letter
        ("7", False),
        (True, False),
        (None, False),
        ([], False),  # to many APIs, no filter means everything
        (["c42", "c99"], False),
        ([["c42"]], False),
        ({"id": "c42"}, False),
    ],
)
def test_a_limited_argument_has_exactly_a_listed_value(contact_id, allowed):
    policy = governance(
        {"analyst": definition(grants=[grant("crm.note", arguments={"contact_id": ["c42", 7]})])}
    )
    decision = policy.check_call("analyst", TOOLS["crm.note"], {"contact_id": contact_id}, "acme")
    assert code(decision) == (None if allowed else "argument_not_allowed")


def test_one_is_not_true_and_true_is_not_one():
    policy = governance(
        {
            "analyst": definition(grants=[grant("crm.note", arguments={"contact_id": [True]})]),
            "creative": definition(grants=[grant("crm.note", arguments={"contact_id": [1]})]),
        }
    )
    note = TOOLS["crm.note"]
    assert code(policy.check_call("analyst", note, {"contact_id": True}, None)) is None
    assert not policy.check_call("analyst", note, {"contact_id": 1}, None).allowed
    assert code(policy.check_call("creative", note, {"contact_id": 1}, None)) is None
    assert not policy.check_call("creative", note, {"contact_id": True}, None).allowed


def test_a_limited_argument_cannot_be_left_out_and_the_refusal_names_no_value():
    policy = governance(
        {"analyst": definition(grants=[grant("crm.note", arguments={"contact_id": ["c42"]})])}
    )
    decision = policy.check_call("analyst", TOOLS["crm.note"], {"text": "hi"}, "acme")
    assert code(decision) == "argument_not_allowed"
    assert "contact_id" in decision.reason and "c42" not in decision.reason


def test_a_call_needs_approval_when_any_grant_that_allows_it_says_so():
    policy = governance(
        {
            "analyst": definition(
                grants=[
                    grant("crm.note", arguments={"contact_id": ["c1", "c2"]}),
                    grant(
                        "crm.note", arguments={"contact_id": ["c2", "c3"]}, requires_approval=True
                    ),
                ]
            )
        }
    )

    def held(contact):
        decision = policy.check_call("analyst", TOOLS["crm.note"], {"contact_id": contact}, "acme")
        assert decision.allowed
        return decision.requires_approval

    assert [held("c1"), held("c2"), held("c3")] == [False, True, True]


def test_data_is_only_what_the_registration_includes():
    policy = governance({"researcher": definition(data_scope=["documents"])})
    assert policy.allows_data("researcher", DataScope.DOCUMENTS)
    assert not policy.allows_data("researcher", DataScope.CONVERSATION)
    assert not policy.allows_data("researcher", DataScope.IMAGES)
    assert not policy.allows_data("creative", DataScope.DOCUMENTS)


# --- suspension -----------------------------------------------------------------


def test_a_tenant_suspends_for_itself_and_the_operator_for_everyone():
    policy = governance()

    policy.suspend("analyst", scope="acme", reason="odd notes", actor="key:a")
    assert not policy.check_agent("analyst", "acme").allowed
    assert policy.check_agent("analyst", "globex").allowed
    assert policy.check_agent("analyst", None).allowed
    assert policy.check_agent("creative", "acme").allowed

    policy.suspend("analyst", scope=ALL_TENANTS, reason="incident", actor="cli")
    for tenant in ("acme", "globex", None):
        assert not policy.check_agent("analyst", tenant).allowed

    # Each lifts its own only.
    policy.reinstate("analyst", scope="acme", actor="key:a")
    assert not policy.check_agent("analyst", "acme").allowed
    with pytest.raises(NotSuspendedError):
        policy.reinstate("analyst", scope="acme", actor="key:a")
    policy.reinstate("analyst", scope=ALL_TENANTS, actor="cli")
    assert policy.check_agent("analyst", "acme").allowed


def test_a_suspension_is_kept_as_it_was_and_audited():
    policy = governance()
    secret = "ghp_" + "a" * 40
    first = policy.suspend("analyst", scope="acme", reason=f"leaked\n{secret}", actor="key:a")
    with pytest.raises(AlreadySuspendedError):
        policy.suspend("analyst", scope="acme", reason="again", actor="key:b")

    assert policy.suspensions("analyst", "acme") == [first]
    assert first.reason == "leaked [REDACTED]"
    policy.reinstate("analyst", scope="acme", actor="key:b")
    events = policy.audit.list(tenant_id="acme", action="agent.")
    assert [(e.action, e.actor, e.target_id) for e in events] == [
        ("agent.reinstated", "key:b", "analyst"),
        ("agent.suspended", "key:a", "analyst"),
    ]
    assert events[1].details == {"reason": "leaked [REDACTED]"}


def test_a_suspension_needs_a_reason_and_a_valid_tenant():
    policy = governance()
    with pytest.raises(ValueError, match="reason"):
        policy.suspend("analyst", scope="acme", reason="  ", actor="cli")
    with pytest.raises(ValueError, match="tenant id"):
        policy.suspend("analyst", scope="**", reason="x", actor="cli")


def test_a_suspension_by_another_process_counts_at_once_and_survives_a_restart(tmp_path):
    path = tmp_path / "koreai.db"
    server = governance(db=SQLiteDatabase(path))
    assert server.check_agent("analyst", "acme").allowed

    operator = governance(db=SQLiteDatabase(path))
    operator.suspend("analyst", scope=ALL_TENANTS, reason="incident", actor="cli")
    assert code(server.check_agent("analyst", "acme")) == "agent_suspended"
    assert code(governance(db=SQLiteDatabase(path)).check_agent("analyst", None)) == (
        "agent_suspended"
    )


def test_nothing_works_when_the_suspensions_cannot_be_read(monkeypatch):
    policy = governance({"analyst": definition(grants=[grant("crm.*")])})

    def broken(scopes=None):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(policy.store, "suspensions", broken)
    assert code(policy.check_agent("analyst", "acme")) == "policy_unavailable"
    assert code(policy.check_call("analyst", TOOLS["crm.find"], {}, "acme")) == "policy_unavailable"


# --- registration ---------------------------------------------------------------


def test_every_definition_the_backend_ran_with_is_kept(tmp_path, caplog):
    db = SQLiteDatabase(tmp_path / "koreai.db")
    registry, permissions = ToolRegistry(TOOLS.values()), ToolPermissions({"analyst": ["crm.*"]})

    def start(**fields):
        policy = governance({"analyst": definition(**fields)}, db=db)
        policy.register(["analyst", "creative"], registry, permissions)
        return policy

    first = start()
    again = start()
    assert [r.revision for r in again.store.revisions("analyst")] == [
        first.identity("analyst").revision
    ]
    assert len(first.audit.list(tenant_id=None, action="agent.registered")) == 1
    assert again.audit.list(tenant_id=None, action="agent.registered") == []

    # Changed without a new version: recorded, and said out loud.
    changed = start(max_risk="sensitive_read")
    (event,) = changed.audit.list(tenant_id=None, action="agent.registered")
    assert event.details["version_reused"] is True
    assert "without a new version" in caplog.text
    kept = changed.store.revisions()
    assert len(kept) == 2 and '"max_risk":"write"' in kept[0].definition


def test_an_expired_agent_does_not_stop_the_backend(caplog):
    policy = governance({"analyst": definition(expires_at=at(days=-1))})
    policy.register(["analyst"])
    assert "agent will not run agent=analyst reason=agent_expired" in caplog.text
