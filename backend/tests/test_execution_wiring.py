"""How the server puts the operations journal, the approvals and the runs
together, and databases written by earlier versions."""

import asyncio
import json
import sqlite3

import pytest

from app.core.config import Settings
from app.core.db import SQLiteDatabase
from app.main import create_app, default_services
from app.memory import SQLiteRunStore
from app.orchestration import RunStatus
from app.tools import (
    ApprovalService,
    ApprovalStatus,
    OperationJournal,
    OperationStatus,
    SQLiteApprovalStore,
    ToolAccess,
)
from tests.test_services import clean_env  # noqa: F401 - fixture used below
from tests.tools.conftest import EchoTool, context, make_executor

pytestmark = pytest.mark.usefixtures("clean_env")

TOOLS = {
    "connectors": [
        {
            "name": "crm",
            "base_url": "https://crm.example.com",
            "operations": [
                {"name": "send", "description": "Send.", "method": "POST", "path": "/send"}
            ],
        }
    ],
    "permissions": {"analyst": ["crm.*"]},
}


def settings(tmp_path, monkeypatch, **flags) -> Settings:
    path = tmp_path / "tools.json"
    path.write_text(json.dumps(TOOLS))
    monkeypatch.setenv("TOOLS_CONFIG_PATH", str(path))
    values = {
        "environment": "test",
        "runs_api_enabled": True,
        "auth_mode": "api_keys",
        "memory_enabled": True,
        "tools_enabled": True,
        "sqlite_path": str(tmp_path / "app.db"),
    }
    return Settings(_env_file=None, **(values | flags))


def test_everything_shares_one_database_and_one_journal(tmp_path, monkeypatch):
    services = default_services(settings(tmp_path, monkeypatch))
    executor, approvals = services.tooling.executor, services.tooling.approvals
    assert approvals.operations is executor.operations
    assert services.orchestrator.tools is executor
    # An approval and its action are written in the same transaction.
    assert executor.operations._db is approvals.store._db is services.orchestrator.store._db
    assert executor.agent_policy is services.governance
    assert services.housekeeping.orchestrator is services.orchestrator

    issued = services.api_keys.create("acme", "a", role="member")
    actor = f"key:{issued.key.id}"
    assert executor.requester_check(actor) is None
    services.api_keys.revoke(issued.key.id)
    assert "is revoked" in executor.requester_check(actor)
    asyncio.run(services.close())


def test_a_second_person_needs_to_know_who_is_who(tmp_path, monkeypatch):
    monkeypatch.setenv("TOOL_APPROVAL_SECOND_PERSON", "true")
    with pytest.raises(ValueError, match="requires AUTH_MODE=api_keys"):
        default_services(
            settings(tmp_path, monkeypatch, auth_mode="shared_key", runs_api_key="k" * 40)
        )
    services = default_services(settings(tmp_path, monkeypatch))
    assert services.tooling.approvals.second_person is True
    asyncio.run(services.close())


def test_the_app_starts_and_stops_the_housekeeping(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    services = default_services(settings(tmp_path, monkeypatch))
    app = create_app(
        settings(tmp_path, monkeypatch), services_factory=lambda s, metrics=None: services
    )
    with TestClient(app):
        assert services.housekeeping._task is not None
        assert not services.housekeeping._task.done()
    assert services.housekeeping._task is None


def test_at_startup_what_was_left_half_done_is_settled(tmp_path, monkeypatch):
    """An approved action whose server stopped while it ran."""
    config = settings(tmp_path, monkeypatch)
    asyncio.run(default_services(config).close())  # makes the database
    db = SQLiteDatabase(str(tmp_path / "app.db"))
    tool = EchoTool("crm.send", access=ToolAccess.WRITE)
    approvals, journal = ApprovalService(SQLiteApprovalStore(db)), OperationJournal(db)
    executor = make_executor([tool], {"analyst": ["crm.*"]}, approvals=approvals)
    executor.operations = approvals.operations = journal

    async def ask():
        return await approvals.request(tool, {}, context(sequence=0, tenant_id="acme"))

    approval = asyncio.run(ask())
    approvals.store.replace_if(
        approval.model_copy(update={"status": ApprovalStatus.APPROVED}), ApprovalStatus.PENDING
    )
    journal.start(approval.operation_id, actor="agent:analyst")
    db.close()

    services = default_services(config)
    operation = services.tooling.executor.operations.get(approval.operation_id)
    stored = services.tooling.approvals.store.get(approval.id)
    assert operation.status is OperationStatus.NEEDS_REVIEW
    assert (stored.status, stored.outcome_unknown) == (ApprovalStatus.FAILED, True)
    events = services.audit.list(tenant_id="acme", action="operation.needs_review")
    assert [e.target_id for e in events] == [operation.id]
    asyncio.run(services.close())


# --- Databases of earlier versions -------------------------------------------------

#: The tables as main created them before this change (2a883b8).
OLD_SCHEMA = """
CREATE TABLE runs (
    id TEXT PRIMARY KEY, tenant_id TEXT, conversation_id TEXT, status TEXT NOT NULL,
    created_at TEXT NOT NULL, finished_at TEXT, data TEXT NOT NULL
);
CREATE INDEX ix_runs_tenant ON runs (tenant_id, created_at);
CREATE TABLE tool_approvals (
    id TEXT PRIMARY KEY, tenant_id TEXT, run_id TEXT, status TEXT NOT NULL,
    created_at TEXT NOT NULL, expires_at TEXT NOT NULL, data TEXT NOT NULL, notification TEXT
);
"""
WHEN = "2026-12-01T00:00:00+00:00"


def old_run(run_id, status, **values):
    task = {
        "id": "task-1",
        "agent": "analyst",
        "instruction": "o",
        "status": "succeeded",
        "output": "It awaits approval.",
        "tool_calls": [
            {
                "id": "c1",
                "tool": "crm.send",
                "arguments": {},
                "status": "pending_approval",
                "approval_id": "a1",
                "started_at": WHEN,
            }
        ],
    }
    plan = {"tasks": [{"id": "task-1", "agent": "analyst", "instruction": "o", "depends_on": []}]}
    return {
        "id": run_id,
        "objective": "o",
        "tenant_id": "acme",
        "status": status,
        "plan": plan,
        "tasks": [task],
        "created_at": WHEN,
        "trace_id": "0" * 32,
    } | values


@pytest.fixture
def old_database(tmp_path):
    db = sqlite3.connect(tmp_path / "app.db")
    db.executescript(OLD_SCHEMA)
    for run in (
        old_run("done", "completed", output="It awaits approval.", finished_at=WHEN),
        old_run("active", "running"),
    ):
        db.execute(
            "INSERT INTO runs VALUES (?, 'acme', NULL, ?, ?, ?, ?)",
            (run["id"], run["status"], WHEN, run.get("finished_at"), json.dumps(run)),
        )
    for approval_id, status in (("a1", "pending"), ("a2", "approved")):
        approval = {
            "id": approval_id,
            "tool": "crm.send",
            "access": "write",
            "arguments": {},
            "agent": "analyst",
            "tenant_id": "acme",
            "run_id": "done",
            "task_id": "task-1",
            "status": status,
            "created_at": WHEN,
            "expires_at": "2099-01-01T00:00:00+00:00",
        }
        db.execute(
            "INSERT INTO tool_approvals VALUES (?, 'acme', 'done', ?, ?, ?, ?, NULL)",
            (approval_id, status, WHEN, approval["expires_at"], json.dumps(approval)),
        )
    db.commit()
    db.close()


def test_a_database_of_the_previous_version_is_upgraded_and_nothing_is_lost(
    tmp_path, monkeypatch, old_database
):
    services = default_services(settings(tmp_path, monkeypatch))
    store, approvals = services.orchestrator.store, services.tooling.approvals

    done = store.get("done")
    assert done.status is RunStatus.COMPLETED and done.output == "It awaits approval."
    assert done.approval_requests == ["a1"] and done.waiting_for == []
    assert store.get("active").status is RunStatus.FAILED  # as before: interrupted
    # A request that still stood stands, with the run that asked long finished.
    assert approvals.get("a1", tenant_id="acme").status is ApprovalStatus.PENDING
    # One being run when the server stopped may have happened: as before, failed.
    assert approvals.get("a2", tenant_id="acme").status is ApprovalStatus.FAILED

    sent = []

    async def invoke(arguments, *, idempotency_key):
        sent.append(idempotency_key)
        return "sent"

    monkeypatch.setattr(services.tooling.registry.get("crm.send"), "perform", invoke)

    async def decide():
        first = await approvals.approve("a1", decided_by="key:b", tenant_id="acme")
        await services.close()
        return first

    assert asyncio.run(decide()).status is ApprovalStatus.EXECUTED and len(sent) == 1

    # Starting again changes nothing more.
    again = default_services(settings(tmp_path, monkeypatch))
    assert again.tooling.approvals.get("a1", tenant_id="acme").status is ApprovalStatus.EXECUTED
    assert len(again.tooling.executor.operations.list(tenant_id="acme")) == 1
    asyncio.run(again.close())


def test_an_interrupted_run_that_had_acted_is_not_resumed_after_the_upgrade(
    tmp_path, monkeypatch, old_database
):
    """Nothing recorded how far it got, so resuming it could act twice."""
    services = default_services(settings(tmp_path, monkeypatch))
    raw = services.orchestrator.store.get("active")
    raw.tasks[0].status = "failed"
    raw.tasks[0].tool_calls[0].status = "executed"
    with pytest.raises(ValueError, match="could repeat that"):
        services.orchestrator.check_resumable(raw)
    asyncio.run(services.close())


def test_the_earlier_version_can_still_open_the_database(tmp_path, monkeypatch):
    """Columns and tables are only added, so going back works for what it knows."""
    asyncio.run(default_services(settings(tmp_path, monkeypatch)).close())
    db = sqlite3.connect(tmp_path / "app.db")
    db.execute(
        "INSERT INTO runs (id, tenant_id, conversation_id, status, created_at, finished_at, data)"
        " VALUES ('r', 'acme', NULL, 'completed', ?, NULL, ?)",
        (WHEN, json.dumps(old_run("r", "completed"))),
    )
    db.commit()
    db.close()
    database = SQLiteDatabase(str(tmp_path / "app.db"))
    assert SQLiteRunStore(database).get("r").status is RunStatus.COMPLETED
    database.close()
