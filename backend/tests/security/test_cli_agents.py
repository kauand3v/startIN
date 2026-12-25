"""Stopping agents from the command line (``python -m app.security agents ...``)."""

import io

import pytest

from app.core.db import SQLiteDatabase
from app.governance import ALL_TENANTS, SQLiteGovernanceStore
from app.security import SQLiteAuditStore
from app.security.cli import run
from tests.governance.conftest import definition, governance


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "koreai.db")


def cli(db_path, *args):
    out = io.StringIO()
    return run(["--db", db_path, "agents", *args], out=out), out.getvalue()


def suspensions(db_path):
    db = SQLiteDatabase(db_path)
    try:
        return [(s.agent, s.scope) for s in SQLiteGovernanceStore(db).suspensions()]
    finally:
        db.close()


def test_the_operator_stops_an_agent_for_one_tenant_or_for_all(db_path):
    code, out = cli(db_path, "suspend", "analyst", "--tenant", "acme", "--reason", "odd notes")
    assert code == 0 and out == "Suspended agent analyst for tenant acme.\n"
    code, out = cli(db_path, "suspend", "analyst", "--all-tenants", "--reason", "incident")
    assert code == 0 and out == "Suspended agent analyst for every tenant.\n"
    assert suspensions(db_path) == [("analyst", ALL_TENANTS), ("analyst", "acme")]

    code, out = cli(db_path, "suspend", "analyst", "--all-tenants", "--reason", "again")
    assert code == 0 and "already suspended" in out
    _, listing = cli(db_path, "list")
    assert "(all tenants)" in listing and "incident" in listing and "odd notes" in listing

    code, out = cli(db_path, "reinstate", "analyst", "--tenant", "acme")
    assert code == 0 and "still suspended for every tenant" in out
    assert cli(db_path, "reinstate", "analyst", "--all-tenants")[0] == 0
    assert suspensions(db_path) == []

    db = SQLiteDatabase(db_path)
    acme = SQLiteAuditStore(db).list(tenant_id="acme")
    everyone = SQLiteAuditStore(db).list(tenant_id=None)
    db.close()
    assert [(e.action, e.actor) for e in acme] == [
        ("agent.reinstated", "cli"),
        ("agent.suspended", "cli"),
    ]
    assert [e.details for e in everyone] == [
        {"all_tenants": True},
        {"reason": "incident", "all_tenants": True},
    ]


def test_a_typo_does_not_look_like_a_stopped_agent(db_path, capsys):
    assert cli(db_path, "suspend", "analist", "--all-tenants", "--reason", "x")[0] == 2
    assert "no agent 'analist' (agents: analyst, browser, creative," in capsys.readouterr().err
    assert cli(db_path, "suspend", "analyst", "--tenant", "not a tenant", "--reason", "x")[0] == 2
    assert cli(db_path, "suspend", "analyst", "--tenant", "acme", "--reason", " ")[0] == 2
    assert cli(db_path, "reinstate", "analyst", "--tenant", "acme")[0] == 1
    assert "is not suspended for tenant acme" in capsys.readouterr().err
    assert suspensions(db_path) == []


@pytest.mark.parametrize(
    "args",
    [
        ("suspend", "analyst", "--reason", "x"),  # for whom?
        ("suspend", "analyst", "--tenant", "acme", "--all-tenants", "--reason", "x"),
        ("suspend", "analyst", "--all-tenants"),  # why?
    ],
)
def test_the_scope_and_the_reason_must_be_said(db_path, args, capsys):
    with pytest.raises(SystemExit):
        cli(db_path, *args)


def test_the_definitions_agents_ran_with_can_be_looked_up(db_path):
    db = SQLiteDatabase(db_path)
    policy = governance({"analyst": definition(version="1.4.0")}, db=db)
    policy.register(["analyst"])
    db.close()

    _, out = cli(db_path, "revisions", "analyst")
    assert f"analyst {policy.identity('analyst').revision} version 1.4.0, first seen" in out
    assert '"owner":"Sales operations"' in out
    assert cli(db_path, "revisions", "creative")[1] == ""
