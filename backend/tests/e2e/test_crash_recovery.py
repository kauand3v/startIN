"""End to end: the real server process, killed at the worst moments and started
again on the same database. The model provider and the CRM are local fakes that
live through it (see test_server.py); the CRM counts what it was asked to do.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import httpx
import pytest

from .test_server import (
    BACKEND,
    CRM_TOKEN,
    FakeOllama,
    Stack,
    _reply,
    _serve,
    create_key,
    free_port,
    tools_file,
)

OBJECTIVE = "Record a follow-up for contact c42 [note]"


class SlowModel(FakeOllama):
    """Can be told to hang on the answer that follows a tool call."""

    def __init__(self) -> None:
        super().__init__()
        self.hang_after_tool = False
        self.thinking = threading.Event()

    def answer(self, body: dict) -> tuple[int, dict]:
        if self.hang_after_tool and body["messages"][-1]["role"] == "tool":
            self.thinking.set()
            self.release.wait(30)
        return super().answer(body)


class SlowCRM:
    """Does what it is asked at once and, when told to hang, never answers.
    ``requests``: every request, by its idempotency key; ``notes``: what it
    did, once per key when it recognises keys."""

    def __init__(self) -> None:
        self.hang = False
        self.received, self.release = threading.Event(), threading.Event()
        self.requests: list[str | None] = []
        self.notes: list[dict] = []
        self.known: dict[str, int] = {}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                key = self.headers.get("Idempotency-Key")
                fake.requests.append(key)
                if key is None or key not in fake.known:
                    fake.notes.append(body)
                    if key is not None:
                        fake.known[key] = len(fake.notes)
                fake.received.set()
                if fake.hang:
                    fake.release.wait(30)
                try:
                    _reply(self, 201, {"id": f"note-{len(fake.notes)}"})
                except OSError:
                    pass  # whoever asked was killed

        self.server, self.url = _serve(Handler)


class Server:
    """The server as an operator runs it, in its own process."""

    def __init__(self, tmp: Path, *, keyed: bool = False):
        self.db = tmp / "koreai.db"
        self.model, self.crm = SlowModel(), SlowCRM()
        path = tools_file(tmp / "tools.json", self.crm.url)
        if keyed:
            config = json.loads(path.read_text())
            operation = config["connectors"][0]["operations"][0]
            operation["idempotency"] = {"valid_for_seconds": 3600}
            path.write_text(json.dumps(config))
        self.keys = {
            role: create_key(self.db, "acme", f"{role}-user", role)
            for role in ("admin", "approver", "member", "viewer")
        }
        kept = {
            name: value
            for name, value in os.environ.items()
            if not re.match(r"^(SLACK_|QDRANT_|BROWSER_|SANDBOX_|TENANT_|AGENT_|RUNS?_)", name)
        }
        self.env = kept | {
            "ENVIRONMENT": "test",
            "DEFAULT_MODEL": "ollama/fake-llm",
            "OLLAMA_BASE_URL": self.model.url,
            "TOOLS_CONFIG_PATH": str(path),
            "CRM_API_TOKEN": CRM_TOKEN,
            "RUNS_API_ENABLED": "true",
            "AUTH_MODE": "api_keys",
            "SQLITE_PATH": str(self.db),
            "MEMORY_ENABLED": "true",
            "TOOLS_ENABLED": "true",
            "NO_PROXY": "127.0.0.1",
        }
        self.log = tmp / "server.log"
        self.process: subprocess.Popen | None = None
        self.start()

    def start(self) -> None:
        port = free_port()
        with self.log.open("ab") as log:
            self.process = subprocess.Popen(  # noqa: S603 - fixed arguments, our own server
                [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
                cwd=BACKEND,
                env=self.env,
                stdout=log,
                stderr=log,
            )
        self.stack = Stack(f"http://127.0.0.1:{port}", self.keys, self.model, self.crm)  # type: ignore[arg-type]
        deadline = time.monotonic() + 20
        while True:
            try:
                if self.stack.http.get("/health").status_code == 200:
                    return
            except httpx.TransportError:
                pass
            assert self.process.poll() is None and time.monotonic() < deadline, (
                self.log.read_text()[-2000:]
            )
            time.sleep(0.05)

    def stop(self, how: signal.Signals = signal.SIGKILL) -> None:
        assert self.process is not None
        self.process.send_signal(how)
        self.process.wait(20)
        self.stack.http.close()

    def restart(self, how: signal.Signals = signal.SIGKILL) -> None:
        self.stop(how)
        # What hung for the process that is gone answers the next one.
        self.crm.hang = self.model.hang_after_tool = False
        self.crm.release.set()
        self.model.release.set()
        self.start()

    def waiting(self, run_id: str | None = None) -> dict:
        run_id = run_id or self.stack.start(OBJECTIVE, "member", agent="analyst")["id"]
        run = self.stack.wait(run_id, ("waiting", "completed", "failed"))
        assert run["status"] == "waiting", run["error"]
        return run

    def approve(self, run: dict) -> httpx.Response:
        (approval_id,) = run["approval_requests"]
        return self.stack.call("POST", f"/api/v1/approvals/{approval_id}/approve", "approver")

    def approve_and_lose(self, run: dict) -> None:
        """Approve from another thread: the answer never comes."""

        def ask() -> None:
            try:
                self.approve(run)
            except httpx.HTTPError:
                pass

        threading.Thread(target=ask, daemon=True).start()

    def close(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.stop()
        self.crm.release.set()
        self.model.release.set()
        self.crm.server.shutdown()
        self.model.server.shutdown()


@pytest.fixture
def make(tmp_path):
    servers = []

    def factory(**kwargs):
        servers.append(Server(tmp_path, **kwargs))
        return servers[-1]

    yield factory
    for server in servers:
        server.close()


@pytest.mark.parametrize("how", [signal.SIGKILL, signal.SIGTERM])
def test_a_run_that_waits_for_an_approval_goes_on_after_a_restart(make, how):
    server = make()
    run = server.waiting()
    server.restart(how)

    still = server.waiting(run["id"])
    assert still["waiting_for"] == run["waiting_for"] and server.crm.notes == []
    assert server.approve(still).json()["status"] == "executed"
    done = server.stack.wait(run["id"])
    assert done["status"] == "completed", done["error"]
    assert done["output"] == "The note for contact c42 was added."
    assert len(server.crm.notes) == 1


def test_killed_after_the_action_the_run_is_resumed_without_repeating_it(make):
    server = make()
    server.model.hang_after_tool = True
    run = server.waiting()
    assert server.approve(run).json()["status"] == "executed"
    assert server.model.thinking.wait(10)  # the action is done, the model is thinking
    server.restart()

    failed = server.stack.wait(run["id"])
    assert failed["status"] == "failed" and "the server stopped" in failed["error"]
    resumed = server.stack.call("POST", f"/api/v1/runs/{run['id']}/resume", "member")
    assert resumed.status_code == 202, resumed.text
    done = server.stack.wait(resumed.json()["id"])
    assert done["status"] == "completed", done["error"]
    assert done["output"] == "The note for contact c42 was added."
    assert len(server.crm.requests) == 1
    again = server.stack.call("POST", f"/api/v1/runs/{run['id']}/resume", "member")
    assert again.status_code == 409 and "already resumed" in again.json()["detail"]


def test_killed_during_the_action_nothing_is_sent_until_a_person_checks(make):
    server = make()
    server.crm.hang = True
    run = server.waiting()
    server.approve_and_lose(run)
    assert server.crm.received.wait(10)  # the CRM did it, and did not answer yet
    server.restart()

    (approval_id,) = run["approval_requests"]
    path = f"/api/v1/approvals/{approval_id}"
    approval = server.stack.call("GET", path, "viewer").json()
    assert (approval["status"], approval["outcome_unknown"]) == ("failed", True)
    waiting = server.waiting(run["id"])
    assert [wait["reason"] for wait in waiting["waiting_for"]] == ["review"]
    assert waiting["tasks"][0]["tool_calls"][0]["status"] == "unknown"
    operation_id = waiting["waiting_for"][0]["operation_id"]
    operation = server.stack.call("GET", f"/api/v1/operations/{operation_id}", "viewer").json()
    assert operation["status"] == "needs_review" and operation["attempts"] == 1

    time.sleep(0.5)  # housekeeping ran at startup: it must not have sent anything
    assert len(server.crm.requests) == 1
    resolved = server.stack.call(
        "POST",
        f"/api/v1/operations/{operation_id}/resolve",
        "approver",
        json={"outcome": "done", "note": "the note is in the CRM"},
    )
    assert resolved.status_code == 200, resolved.text
    done = server.stack.wait(run["id"])
    assert done["status"] == "completed", done["error"]
    assert len(server.crm.requests) == 1
    assert server.stack.call("GET", path, "viewer").json()["status"] == "executed"


def test_killed_during_an_action_with_a_key_it_is_sent_again_and_happens_once(make):
    """The CRM says it recognises keys, so the server may ask again by itself."""
    server = make(keyed=True)
    server.crm.hang = True
    run = server.waiting()
    server.approve_and_lose(run)
    assert server.crm.received.wait(10)
    server.restart()

    done = server.stack.wait(run["id"])
    assert done["status"] == "completed", done["error"]
    operation_id = done["tasks"][0]["tool_calls"][0]["operation_id"]
    assert server.crm.requests == [operation_id] * 2
    assert len(server.crm.notes) == 1
