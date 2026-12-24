"""End to end: the real server with an agent registry (see test_server.py for
the setup). The operator uses the real command line in its own process, on the
same database, while the server runs."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from .test_server import BACKEND, Stack, running_stack

EVERYWHERE = ["development", "test", "production"]


def registry_file(path: Path) -> Path:
    identity = {
        "version": "1.0.0",
        "owner": "Sales operations",
        "organization": "Example Ltd",
        "environments": EVERYWHERE,
    }
    note = {"tools": ["crm.add_note"], "arguments": {"contact_id": ["c42"]}}
    agents = {
        "analyst": identity
        | {"purpose": "Keeps CRM notes.", "max_risk": "write", "grants": [note]},
        "creative": identity | {"purpose": "Drafts texts.", "expires_at": "2026-01-01T00:00:00Z"},
    }
    path.write_text(json.dumps({"agents": agents}))
    return path


class Governed:
    def __init__(self, stack: Stack, db: Path):
        self.stack, self.db = stack, db

    def cli(self, *args: str) -> str:
        result = subprocess.run(  # noqa: S603 - fixed arguments, our own CLI
            [sys.executable, "-m", "app.security", "--db", str(self.db), "agents", *args],
            cwd=BACKEND,
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        return result.stdout


@pytest.fixture(scope="module")
def governed(tmp_path_factory) -> Iterator[Governed]:
    tmp = tmp_path_factory.mktemp("e2e-governance")
    env = {"AGENT_REGISTRY_PATH": str(registry_file(tmp / "agents.json"))}
    with running_stack(tmp, env) as stack:
        yield Governed(stack, tmp / "koreai.db")


def test_the_agents_say_who_they_are_and_whether_they_work(governed):
    agents = governed.stack.call("GET", "/api/v1/agents", "viewer").json()
    status = {a["name"]: a["status"] for a in agents}
    assert status == {
        "analyst": "active",
        "creative": "agent_expired",
        "developer": "agent_not_registered",
        "researcher": "agent_not_registered",
    }
    analyst = agents[0]
    assert analyst["owner"] == "Sales operations"
    assert [(t["name"], t["limited_arguments"]) for t in analyst["tools"]] == [
        ("crm.add_note", ["contact_id"])
    ]
    assert analyst["revision"] in governed.cli("revisions", "analyst")

    refused = governed.stack.call(
        "POST", "/api/v1/runs", "member", json={"objective": "o", "agent": "creative"}
    )
    assert refused.status_code == 403
    assert refused.json()["detail"] == "agent 'creative' has an expired registration"


def test_what_the_registry_allows_still_waits_for_a_human(governed):
    stack = governed.stack
    run_id = stack.start("Record a follow-up for contact c42 [note]")["id"]
    run = stack.wait(run_id, ("waiting", "completed", "failed"))

    assert run["status"] == "waiting", run["error"]
    (task,) = run["tasks"]
    analyst = stack.call("GET", "/api/v1/agents/analyst", "viewer").json()
    assert (task["agent_version"], task["agent_revision"]) == ("1.0.0", analyst["revision"])
    (call,) = task["tool_calls"]
    assert call["status"] == "pending_approval"
    before = len(stack.crm.notes)
    done = stack.call("POST", f"/api/v1/approvals/{call['approval_id']}/approve", "approver").json()
    assert done["status"] == "executed" and done["agent_revision"] == analyst["revision"]
    ended = stack.wait(run_id)
    assert ended["status"] == "completed", ended["error"]
    assert len(stack.crm.notes) == before + 1


def test_the_operator_stops_an_agent_while_it_works(governed):
    """The kill switch, from another process: the run in progress ends without
    its result, a held call does not run when approved, and no run starts."""
    stack = governed.stack
    held = stack.start("Record a follow-up [note]", agent="analyst")
    held = stack.wait(held["id"], ("waiting", "completed", "failed"))
    assert held["status"] == "waiting", held["error"]
    (approval_id,) = held["approval_requests"]
    working = stack.start("Draft the report [hang-once]", agent="analyst")
    assert stack.ollama.hanging.wait(10)  # its model call is in flight

    governed.cli("suspend", "analyst", "--all-tenants", "--reason", "incident 7")
    stack.ollama.release.set()

    stopped = stack.wait(working["id"])
    assert stopped["status"] == "failed" and stopped["output"] is None
    assert "stopped by the agent policy: agent 'analyst' is suspended" in stopped["error"]

    before = len(stack.crm.notes)
    done = stack.call("POST", f"/api/v1/approvals/{approval_id}/approve", "approver").json()
    assert done["status"] == "failed" and "is suspended" in done["error"]
    assert len(stack.crm.notes) == before
    # The run that waited for it goes on only to find that its agent may not work.
    ended = stack.wait(held["id"])
    assert ended["status"] == "failed" and ended["output"] is None
    assert "stopped by the agent policy: agent 'analyst' is suspended" in ended["error"]

    refused = stack.call(
        "POST", "/api/v1/runs", "member", json={"objective": "o", "agent": "analyst"}
    )
    assert refused.status_code == 403
    planned = stack.wait(stack.start("Anything at all")["id"])
    assert planned["status"] == "failed"
    assert "no agents are available" in planned["error"]

    # An administrator of the tenant cannot undo it, nor see why.
    undo = stack.call("POST", "/api/v1/agents/analyst/reinstate", "admin")
    seen = stack.call("GET", "/api/v1/agents/analyst", "admin")
    assert undo.status_code == 409 and "incident 7" not in seen.text
    codes = {
        e["details"].get("denied_by") or e["details"].get("code")
        for e in stack.call("GET", "/api/v1/audit", "admin").json()
        if e["outcome"] == "denied"
    }
    assert "agent_suspended" in codes

    governed.cli("reinstate", "analyst", "--all-tenants")
    again = stack.wait(stack.start("Summarise the pipeline", agent="analyst")["id"])
    assert again["status"] == "completed", again["error"]


def test_a_call_with_an_argument_the_registry_does_not_list_is_refused(governed, monkeypatch):
    stack = governed.stack
    answer = stack.ollama.answer

    def other_contact(body):
        status, reply = answer(body)
        for tool_call in reply.get("message", {}).get("tool_calls", []):
            tool_call["function"]["arguments"]["contact_id"] = "c99"
        return status, reply

    monkeypatch.setattr(stack.ollama, "answer", other_contact)
    before = len(stack.crm.notes)
    run = stack.wait(stack.start("Record a follow-up [note]", agent="analyst")["id"])
    (call,) = run["tasks"][0]["tool_calls"]
    assert (call["status"], call["denied_by"]) == ("denied", "argument_not_allowed")
    assert run["approval_requests"] == [] and len(stack.crm.notes) == before
