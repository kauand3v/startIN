"""The real backend for the browser tests, with every outside system scripted.

    python3 e2e/stack.py [--backend ../backend] [--port 8100] [--state e2e/.stack.json]

Starts the backend as its own process, with its production wiring: SQLite, API
keys created with the operator CLI, a tools file, documents, memory and images.
The model (Ollama's API), the CRM and the vector database (Qdrant's API) are
small servers in this file, so nothing leaves the machine.

It writes the address, the keys and a control address to the state file. The
control address lets a test break things on purpose:

    POST /model/down   the model answers 503        POST /model/up
    POST /outage/over  the outage of the developer's model ends    POST /outage/on
    POST /crm/lost     the CRM acts, and its answer never arrives   POST /crm/ok
    POST /backend/stop the backend process ends     POST /backend/start
    POST /backend/kill the backend process ends at once, as in a crash
    POST /approvals/expire   every open request is past its time
    GET  /crm          the notes the CRM received

Only for tests and for working on the interface. It is not part of the product.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CRM_TOKEN = "crm-e2e-token-0123456789"
#: Shaped like a credential, and made up here. The Guardian must not let it be kept.
LEAKED = "AKIA" + "E2E0MADEUP0KEY00"
PASSAGE = re.compile(r"\[(S\d+)\]")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args: object) -> None:
        pass

    def body(self) -> dict:
        size = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(size) or b"{}")

    def reply(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def serve(handler: type[Handler], port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def task(id: str, agent: str, instruction: str, *after: str) -> dict:
    return {"id": id, "agent": agent, "instruction": instruction, "depends_on": list(after)}


class Model:
    """Ollama's chat and embedding API. Words in the objective choose what happens.

    ``slow``: the last task takes 30 seconds. ``follow-up``: a researcher who
    takes two seconds, then a tool that needs approval. ``outage``: the
    developer's model fails. ``unplannable``: no plan. ``weak``: the Reviewer
    raises issues. ``documents``: cites a passage. ``leaked``: the agent puts a
    credential in a tool call, next to a call without one.
    """

    def __init__(self, delay: float):
        self.delay = delay
        self.down = False
        self.outage = True
        model = self

        class Ollama(Handler):
            def do_POST(self) -> None:
                body = self.body()
                if model.down:
                    self.reply(503, {"error": "the model is not loaded"})
                elif self.path == "/api/embed":
                    vectors = [embed(text) for text in body["input"]]
                    self.reply(200, {"embeddings": vectors, "model": body["model"], "prompt_eval_count": 12})
                else:
                    status, answer = model.chat(body)
                    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                        self.reply(status, answer)

        self.server, self.url = serve(Ollama)

    def chat(self, body: dict) -> tuple[int, dict]:
        messages = body["messages"]
        system = messages[0]["content"] if messages[0]["role"] == "system" else ""
        last = messages[-1]
        text = "\n".join(m["content"] for m in messages)
        lower = text.lower()
        calls: list[dict] = []
        time.sleep(self.delay)

        if "You are the Planner agent" in system:
            content = "I cannot plan this." if "unplannable" in lower else json.dumps({"tasks": plan(last["content"])})
        elif "You are the Reviewer agent" in system:
            weak = "weak" in lower
            content = json.dumps(
                {
                    "approved": not weak,
                    "summary": "The conclusion is not supported by a figure." if weak else "Complete, and it answers the objective.",
                    "issues": ["The growth rate has no source.", "The second option is not compared."] if weak else [],
                }
            )
        elif "simulate the outage" in lower and self.outage:
            return 500, {"error": "the model crashed"}
        else:
            time.sleep(self.delay * 1.5)
            if "take your time" in lower:
                time.sleep(30)
            if "Your role: researcher" in system and "follow-up" in lower:
                time.sleep(2)  # Longer than the interface waits between two looks, so it has to be seen working.
            if body.get("tools") and last["role"] != "tool" and "crm" in lower:
                content = f"I will use {LEAKED}." if "leaked" in lower else ""
                texts = ["Call back on Monday about the renewal", *([f"The key is {LEAKED}"] if "leaked" in lower else [])]
                calls = [
                    {"function": {"name": "crm__add_note", "arguments": {"contact_id": "c42", "text": text}}}
                    for text in texts
                ]
            elif last["role"] == "tool":
                done = any(json.loads(m["content"]).get("status") == "executed" for m in messages if m["role"] == "tool")
                content = "The note for contact c42 " + ("was added." if done else "was not added.")
            else:
                content = answer(system, text)
        return 200, {
            "model": body["model"],
            "message": {"role": "assistant", "content": content, "tool_calls": calls},
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 60 + len(text) // 4,
            "eval_count": 8 + len(content) // 4,
        }


def plan(objective: str) -> list[dict]:
    lower = objective.lower()
    if "follow-up" in lower and "outage" in lower:
        return [
            task("note", "analyst", "Record the follow-up for contact c42 in the CRM"),
            task("fix", "developer", "Simulate the outage and write a fix", "note"),
        ]
    if "follow-up" in lower:
        return [
            task("history", "researcher", "Summarise what was agreed with contact c42"),
            task("note", "analyst", "Record the follow-up for contact c42 in the CRM", "history"),
        ]
    if "outage" in lower:
        return [
            task("facts", "researcher", "Collect the facts about the service"),
            task("fix", "developer", "Simulate the outage and write a fix", "facts"),
            task("text", "creative", "Write the announcement of the fix", "fix"),
        ]
    if "slow" in lower:
        return [
            task("facts", "researcher", "Collect the facts"),
            task("deep", "analyst", "Take your time and compare every option", "facts"),
        ]
    if "documents" in lower:
        return [task("find", "researcher", "Find what the documents say about notice periods")]
    if "one step" in lower or "weak" in lower:
        return [task("answer", "analyst", "Answer the objective in a few sentences")]
    return [
        task("market", "researcher", "Map the market: who sells to small clinics today, and for how much"),
        task("numbers", "analyst", "Estimate the size of the segment and the price it can bear", "market"),
        task("prototype", "developer", "Outline the smallest version that can be tested in four weeks", "market"),
        task("message", "creative", "Write the message for the first landing page", "numbers"),
        task("plan", "analyst", "Join everything into a launch plan with dates and owners", "numbers", "prototype", "message"),
    ]


def answer(system: str, text: str) -> str:
    cited = PASSAGE.findall(text)
    if cited and "documents say" in text.lower():
        return f"The contract asks for a notice of 60 days before it ends [{cited[0]}]."
    if "launch plan" in text[-900:]:
        return (
            "## Launch plan\n\n"
            "Start with **clinics of up to five professionals**. They decide alone and feel the problem every day.\n\n"
            "| Week | What happens | Owner |\n|---|---|---|\n"
            "| 1 | Interviews with ten clinics | Research |\n"
            "| 2 | Prototype of the booking page | Development |\n"
            "| 3 | Pilot with three clinics | Operations |\n"
            "| 4 | Decision to continue | Direction |\n\n"
            "**What could go wrong:** the clinics may not leave the tool they have. The pilot measures it."
        )
    if "Your role: researcher" in system:
        return "Three vendors serve small clinics. Prices go from 39 to 120 a month, and none covers bookings and follow-up together."
    if "Your role: developer" in system:
        return "A booking page, reminders by message and a list of the day. Everything else can wait."
    if "Your role: creative" in system:
        return "**Fewer empty chairs.** Bookings and reminders that run by themselves."
    return "The segment has about 18,000 clinics. A price near 59 a month is within what they pay today."


def embed(text: str) -> list[float]:
    """Words hashed into 96 numbers: texts that share words are close."""
    vector = [0.0] * 96
    for word in re.findall(r"[a-z]{3,}", text.lower()):
        vector[int(hashlib.sha256(word.encode()).hexdigest(), 16) % 96] += 1.0
    size = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / size for v in vector]


class Qdrant:
    """The few calls of Qdrant's API that the backend makes."""

    def __init__(self) -> None:
        self.size: int | None = None
        self.points: dict[str, dict] = {}
        store = self

        def matches(point: dict, query: dict) -> bool:
            return all(
                point["payload"].get(c["key"]) == c["match"]["value"] for c in query.get("must", [])
            )

        class Api(Handler):
            def do_GET(self) -> None:
                if self.path == "/collections":
                    self.reply(200, {"result": {"collections": []}})
                elif store.size is None:
                    self.reply(404, {"status": {"error": "not found"}})
                else:
                    vectors = {"size": store.size, "distance": "Cosine"}
                    self.reply(200, {"result": {"config": {"params": {"vectors": vectors}}}})

            def do_PUT(self) -> None:
                body, path = self.body(), self.path.split("?")[0]
                if path.endswith("/points"):
                    store.points.update({str(p["id"]): p for p in body["points"]})
                elif not path.endswith("/index"):
                    store.size = body["vectors"]["size"]
                self.reply(200, {"result": True})

            def do_POST(self) -> None:
                body, path = self.body(), self.path.split("?")[0]
                if path.endswith("/points/delete"):
                    store.points = {k: p for k, p in store.points.items() if not matches(p, body["filter"])}
                    self.reply(200, {"result": True})
                    return
                found = [
                    {
                        "id": key,
                        "score": sum(a * b for a, b in zip(body["query"], p["vector"], strict=True)),
                        "payload": p["payload"],
                    }
                    for key, p in store.points.items()
                    if matches(p, body["filter"])
                ]
                found.sort(key=lambda p: -p["score"])
                self.reply(200, {"result": {"points": found[: body["limit"]]}})

        self.server, self.url = serve(Api)


class Crm:
    def __init__(self) -> None:
        self.notes: list[dict] = []
        self.lost = False
        crm = self

        class Api(Handler):
            def do_POST(self) -> None:
                crm.notes.append({"path": self.path, "body": self.body()})
                if crm.lost:
                    self.close_connection = True
                else:
                    self.reply(201, {"id": f"note-{len(crm.notes)}"})

            def do_GET(self) -> None:
                self.reply(200, {"contact": self.path.rsplit("/", 1)[-1], "name": "Clínica Horizonte", "plan": "Annual"})

        self.server, self.url = serve(Api)


def tools(crm: str) -> dict:
    contact = {"contact_id": {"type": "string"}}
    return {
        "connectors": [
            {
                "name": "crm",
                "description": "Company CRM",
                "base_url": crm,
                "auth": {"type": "bearer", "secret_env": "CRM_API_TOKEN"},
                "allow_private_network": True,
                "allow_insecure_http": True,
                "operations": [
                    {
                        "name": "get_contact",
                        "description": "Read a contact.",
                        "method": "GET",
                        "path": "/contacts/{contact_id}",
                        "input_schema": {
                            "type": "object",
                            "properties": contact,
                            "required": ["contact_id"],
                            "additionalProperties": False,
                        },
                    },
                    {
                        "name": "add_note",
                        "description": "Add a note to a contact.",
                        "method": "POST",
                        "path": "/contacts/{contact_id}/notes",
                        "input_schema": {
                            "type": "object",
                            "properties": {**contact, "text": {"type": "string"}},
                            "required": ["contact_id", "text"],
                            "additionalProperties": False,
                        },
                    },
                ],
            }
        ],
        "permissions": {"analyst": ["crm.*"]},
    }


def registry() -> dict:
    """Who the agents are (see backend/agents.example.json). The browser agent is off."""

    def agent(owner: str, purpose: str, risk: str = "low_risk_read", tools: tuple[str, ...] = ()) -> dict:
        return {
            "version": "1.0.0",
            "owner": owner,
            "organization": "Acme",
            "purpose": purpose,
            "environments": ["test"],
            "data_scope": ["documents", "conversation", "images"],
            "max_risk": risk,
            "grants": [{"tools": list(tools)}] if tools else [],
        }

    return {
        "agents": {
            "researcher": agent("Knowledge team", "Finds facts, in the documents of the company first."),
            "analyst": agent("Sales operations", "Compares options and keeps notes on contacts.", "write", ("crm.*",)),
            "developer": agent("Platform team", "Outlines and corrects software."),
            "creative": agent("Marketing", "Drafts texts from the results of other agents."),
        }
    }


class Backend:
    def __init__(self, root: Path, port: int, env: dict[str, str], log: Path):
        self.root, self.port, self.env, self.log = root, port, env, log
        self.process: subprocess.Popen | None = None
        self.url = f"http://127.0.0.1:{port}"

    def start(self) -> None:
        if self.process and self.process.poll() is None:
            return
        command = [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(self.port)]
        self.process = subprocess.Popen(
            [*command, "--log-level", "warning"],
            cwd=self.root,
            env=self.env,
            stdout=self.log.open("ab"),
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                break
            with contextlib.suppress(OSError):
                urllib.request.urlopen(f"{self.url}/health", timeout=1).close()
                return
            time.sleep(0.1)
        raise SystemExit(f"the backend did not start:\n{self.log.read_text()[-3000:]}")

    def kill(self) -> None:
        if self.process:
            self.process.kill()
            self.process.wait()

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()


def create_key(root: Path, env: dict[str, str], db: Path, tenant: str, name: str, role: str) -> str:
    options = ["--tenant", tenant, "--name", name, "--role", role]
    result = subprocess.run(
        [sys.executable, "-m", "app.security", "--db", str(db), "keys", "create", *options],
        cwd=root, env=env, capture_output=True, text=True, check=True,
    )
    return result.stdout.strip().splitlines()[-1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", type=Path, default=Path(__file__).resolve().parents[2] / "backend")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--control-port", type=int, default=8101)
    parser.add_argument("--delay", type=float, default=0.25, help="seconds a model call takes")
    parser.add_argument("--state", type=Path, default=Path(__file__).resolve().parent / ".stack.json")
    parser.add_argument("--data", type=Path, help="keep the data here instead of a temporary folder")
    args = parser.parse_args()

    for port in (args.port, args.control_port):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise SystemExit(f"port {port} is in use")

    data = args.data or Path(tempfile.mkdtemp(prefix="startin-e2e-"))
    data.mkdir(parents=True, exist_ok=True)
    db = data / "startin.db"
    model, qdrant, crm = Model(args.delay), Qdrant(), Crm()
    (data / "tools.json").write_text(json.dumps(tools(crm.url)))
    (data / "agents.json").write_text(json.dumps(registry()))

    keep = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG", "VIRTUAL_ENV", "PYTHONPATH"}}
    env = {
        **keep,
        "ENVIRONMENT": "test",
        "AUTH_MODE": "api_keys",
        "SQLITE_PATH": str(db),
        "RUNS_API_ENABLED": "true",
        "MEMORY_ENABLED": "true",
        "TOOLS_ENABLED": "true",
        "TOOLS_CONFIG_PATH": str(data / "tools.json"),
        "CRM_API_TOKEN": CRM_TOKEN,
        "AGENT_REGISTRY_PATH": str(data / "agents.json"),
        "KNOWLEDGE_ENABLED": "true",
        "QDRANT_URL": qdrant.url,
        "EMBEDDING_MODEL": "ollama/scripted-embed",
        "MULTIMODAL_ENABLED": "true",
        "ATTACHMENTS_ENABLED": "true",
        "ATTACHMENTS_DIR": str(data / "attachments"),
        "MULTIMODAL_TMP_DIR": str(data / "media"),
        "IMAGE_INPUT_ENABLED": "true",
        "IMAGE_SCREENING": "off",
        "VISION_MODELS": "ollama/scripted",
        "DEFAULT_MODEL": "ollama/scripted",
        "OLLAMA_BASE_URL": model.url,
        "LLM_PRICES": json.dumps({"ollama/*": {"input": 1.0, "output": 2.0}}),
        "AGENT_TASK_RETRY_BACKOFF_SECONDS": "0.1",
    }
    keys = {
        role: create_key(args.backend, env, db, "acme", f"{role}-user", role)
        for role in ("admin", "approver", "member", "viewer")
    }
    keys["empty"] = create_key(args.backend, env, db, "new-company", "Ana Lima", "admin")

    backend = Backend(args.backend, args.port, env, data / "backend.log")
    backend.start()

    class Control(Handler):
        def do_GET(self) -> None:
            self.reply(200, {"crm": crm.notes} if self.path == "/crm" else {"ok": True})

        def do_POST(self) -> None:
            if self.path == "/model/down":
                model.down = True
            elif self.path == "/model/up":
                model.down = False
            elif self.path in ("/outage/over", "/outage/on"):
                model.outage = self.path == "/outage/on"
            elif self.path in ("/crm/lost", "/crm/ok"):
                crm.lost = self.path == "/crm/lost"
            elif self.path == "/backend/kill":
                backend.kill()
            elif self.path == "/backend/stop":
                backend.stop()
            elif self.path == "/backend/start":
                backend.start()
            elif self.path == "/approvals/expire":
                with contextlib.closing(sqlite3.connect(db)) as connection, connection:
                    past = "2020-01-01T00:00:00+00:00"
                    connection.execute(
                        "UPDATE tool_approvals SET expires_at = ?1, data = json_set(data, '$.expires_at', ?1) WHERE status = 'pending'",
                        (past,),
                    )
            else:
                self.reply(404, {})
                return
            self.reply(200, {"ok": True})

    _, control = serve(Control, args.control_port)
    state = {"backend": backend.url, "control": control, "keys": keys, "data": str(data), "leaked": LEAKED}
    args.state.write_text(json.dumps(state, indent=2))
    print(f"ready: {backend.url} (state in {args.state})", flush=True)

    def leave(*_: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, leave)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        backend.stop()
        args.state.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
