# startIN — Backend

> FastAPI application and Python core for **startIN** (formerly KoreAI).
> Pre-alpha, version 0.1.0. Phases 1–6 implemented and covered by tests.
> Phase 7 (multimodal) stages 7.0 to 7.2b are merged, each off by default;
> 7.3 (documents) has not started.

**Naming note:** the product name is **startIN** (lowercase `start`, uppercase `IN`).
The codebase keeps its original `koreai` identifiers — package `koreai-backend`,
service name `koreai-backend`, SQLite file `koreai.db`, Qdrant collection
`koreai_chunks`, API key prefix `kai_`, Prometheus prefix `koreai_`, Slack app
manifest `KoreAI`. None of these are renamed by this document. The GitHub
repository itself is now `kauand3v/startIN` (renamed from `kauand3v/KoreAI`;
GitHub redirects the old URL).

## At a glance

| | |
|---|---|
| **What it is** | A self-hostable orchestration and governance layer between an organisation's people, AI models, knowledge and business systems. Plans work, routes it to specialised agents, grounds answers in tenant documents, holds risky actions for human approval, records every step. |
| **Maturity** | Pre-alpha, version 0.1.0. Phases 1–6 implemented and covered by CI; Phase 7.0–7.2b merged and off by default. No release tag yet. See the [roadmap](../docs/roadmap.md). |
| **Stack** | Python 3.11+ / FastAPI / Pydantic; SQLite (system of record), Qdrant (vectors), Redis (cache); Ollama, OpenAI, Anthropic, Gemini adapters; Slack; generic REST connectors; gVisor sandbox. |
| **Interfaces** | REST API (`/docs`), Slack (mentions + approval buttons), Control Center (`frontend/`, backend health only). |
| **Quality gates** | `pytest`, `ruff`, `eslint`, `tsc`, `vitest` on every PR (`mypy` is not run in CI); Compose stack smoke tests; SBOM + provenance on release images. |

## Table of contents

- [Run locally](#run-locally)
- [Test and lint](#test-and-lint)
- [Project layout](#project-layout)
- [Configuration](#configuration)
- [Model provider abstraction](#model-provider-abstraction-appcorellm)
- [Agent runtime](#agent-runtime-appagents-apporchestration)
- [Knowledge and memory](#knowledge-and-memory-appknowledge-appmemory)
- [Tools and integrations](#tools-and-integrations-apptools-appintegrations)
- [Security and observability](#security-and-observability-appsecurity-appobservability)
- [Enterprise infrastructure (Phase 6)](#enterprise-infrastructure-phase-6)
- [Multimodal foundation (Phase 7, off by default)](#multimodal-foundation-phase-7-off-by-default)
- [Health and readiness](#health-and-readiness)
- [Known limits](#known-limits)

## Run locally

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000 --env-file .env
```

Put the settings in `backend/.env` first (see
[Getting started](../docs/getting-started.md#without-docker)), or leave out
`--env-file .env` to start with the defaults, which serve only `/health`,
`/ready` and the API page.

Then open <http://localhost:8000/health> or the interactive docs at
<http://localhost:8000/docs>.

For the full stack (backend + Control Center + Qdrant + Redis + optional Ollama)
use Docker Compose from `infrastructure/compose/` — see the top-level README.

## Test and lint

```bash
pytest
ruff check .
ruff format --check .
```

Integration tests that need live services (Qdrant, Redis) run when their URLs
are set — the CI runs them. No test calls a model provider, Slack, or a real
connector: providers and HTTP are mocked, DNS is faked, Docker is replaced by
a fake process, LLMs are scripted, and clocks are controllable.

## Project layout

| Path | Status | Responsibility |
|---|---|---|
| `app/main.py` | Functional | FastAPI app factory (`create_app`) and `app` instance. |
| `app/api/` | Functional | Routers (`/health`, `/api/v1/runs`, `/audit`, `/usage`, `/conversations`, `/knowledge`, `/tools`, `/approvals`, `/integrations/slack`, `/metrics`, `/audio/*`, `/attachments/*`, `/vision/*` — the last three off by default). Auth, tenant and permission dependencies in `deps.py`. |
| `app/core/` | Functional | Settings (see [Configuration](#configuration)), logging, SQLite helper (`db.py`), tenant ids (`tenancy.py`), outbound address checks (`net.py`), cache (`cache.py`), readiness and shutdown (`lifecycle.py`), SQLite backups (`backup.py`). |
| `app/core/llm/` | Functional | Model provider abstraction: base interface, Ollama / OpenAI / Anthropic / Google adapters with tool calling, model routes, fallback, circuit breakers (`circuit.py`), embeddings, pricing. |
| `app/observability/` | Functional | Request middleware (request id, timing, log line), run traces, Prometheus metrics, token and cost ledger (`usage.py`). |
| `app/agents/` | Functional | Agent interface, LLM specialists, Reviewer, Guardian (rule-based), Browser, registry. |
| `app/orchestration/` | Functional | Planner, plan validation, orchestration engine, run and task state. |
| `app/knowledge/` | Functional | PDF extraction (text layer only), chunking, Qdrant vector store, ingestion service, retrieval, citations. |
| `app/memory/` | Functional | Conversation memory and task memory (runs) in SQLite. |
| `app/tools/` | Functional | Tool registry, permissions, approval policy, executor, approvals, REST connectors, tools file, sandbox tool. |
| `app/integrations/slack/` | Partial | Slack client, tools, mentions, approval buttons, request signature verification. |
| `app/security/` | Functional | API keys, RBAC (4 fixed roles), tenant permissions, audit log, secret handling, code sandbox, operator CLI (`python -m app.security`). |
| `app/multimodal/` | Partial (7.0–7.2b, off by default) | Media format validation, temporary storage, speech-to-text interface, consent records, media usage, runtime; image sanitisation and attachments; image input for runs; image screening (`screening.py`, OCR in the separate process of `ocr_worker.py`); startup reconciliation of attachments of deleted conversations. Off by default. No route for Phase 7.0 itself; Phase 7.1–7.2b add `/audio`, `/attachments`, `/vision` behind flags. |
| `benchmarks/ocr/` | Not shipped | Comparison of OCR engines for the image screening. Not part of the package or the Docker image. |

`tests/test_package_layout.py` keeps that layout in place.

## Configuration

Environment variables. Every secret can also come from a file
(`<NAME>_FILE`), which suits Docker/Kubernetes secrets; setting both is an
error. The complete list is in [docs/configuration.md](../docs/configuration.md).

**Pass a `.env` file with `--env-file`.** Without it, the backend finds a `.env`
in its working directory but takes only the settings of `app/core/config.py`
from it: the Core table below, the feature switches except `SANDBOX_ENABLED`,
`AUTH_MODE`, `RUNS_API_KEY`, `METRICS_TOKEN` and the two run limits. Everything
else in the file, such as `DEFAULT_MODEL` and provider keys, is ignored without
a message.

### Core

| Variable | Purpose | Default |
|---|---|---|
| `ENVIRONMENT` | `development`, `test`, `production` | `development` |
| `LOG_LEVEL` | Python log level | `INFO` |
| `APP_NAME` | Title in OpenAPI docs | `KoreAI` |
| `SERVICE_NAME` | `service` field of `/health` | `koreai-backend` |
| `SHUTDOWN_GRACE_SECONDS` | Time given to in-flight runs and ingestion on shutdown | `20` |
| `SQLITE_PATH` | SQLite file (documents, conversations, runs, keys, audit, approvals, usage, agent suspensions and definitions) | `data/koreai.db` |

### Feature switches (all off by default)

| Variable | Mounts |
|---|---|
| `RUNS_API_ENABLED=true` | `/api/v1/runs`, `/api/v1/workspace`, `/api/v1/agents`, `/api/v1/audit`, `/api/v1/usage`, `/api/v1/integrations/slack/*` |
| `MEMORY_ENABLED=true` | `/api/v1/conversations` (needs runs API) |
| `KNOWLEDGE_ENABLED=true` | `/api/v1/knowledge/*` (needs runs API, Qdrant, an embedding model) |
| `TOOLS_ENABLED=true` | `/api/v1/tools`, `/api/v1/approvals`, `/api/v1/operations` (needs runs API, tools file) |
| `METRICS_ENABLED=true` / `METRICS_TOKEN` | `GET /metrics` + bearer token |
| `MULTIMODAL_ENABLED=true` | Phase 7.0 foundation (no route) |
| `VOICE_ENABLED=true` | `/api/v1/audio/*` (needs `MULTIMODAL_ENABLED` + `STT_MODEL`) |
| `ATTACHMENTS_ENABLED=true` | `/api/v1/attachments/*` (needs `MULTIMODAL_ENABLED`) |
| `IMAGE_INPUT_ENABLED=true` | `attachments` on `POST /runs`, `/api/v1/vision/*` (needs `ATTACHMENTS_ENABLED`) |
| `SANDBOX_ENABLED` (default `true`) | Offer `sandbox.run_python` (still needs a grant) |

### Authentication

| Variable | Purpose | Default |
|---|---|---|
| `AUTH_MODE` | `shared_key` (dev; refused in production) or `api_keys` (per-tenant keys with roles) | `shared_key` |
| `RUNS_API_KEY` | Shared `X-API-Key`, ≥32 chars (only `shared_key`) | none |
| `TENANT_PERMISSIONS_PATH` | JSON file: per-tenant agent/tool/modality narrowing | none (all allowed) |
| `AGENT_REGISTRY_PATH` | JSON file: identity, permissions and expiry of each agent (see [Agent governance](#agent-governance-appgovernance)) | none (no registry) |
| `SLACK_TENANT_ID` | Tenant the Slack workspace belongs to | none |

### Models

| Variable | Purpose | Default |
|---|---|---|
| `DEFAULT_MODEL` | Primary model, `<provider>/<model>` | `ollama/llama3.1` |
| `FALLBACK_MODEL` | Comma-separated fallbacks | none |
| `MODEL_ROUTES` | Per-route chains (JSON) — `planner`, `reviewer`, `researcher`, `analyst`, `developer`, `creative`, `browser` | none |
| `OLLAMA_BASE_URL` | Ollama server | `http://localhost:11434` |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `GOOGLE_API_KEY` | Enable each hosted provider | none |
| `LLM_TIMEOUT_SECONDS` | Per-request timeout | `60` |
| `LLM_CIRCUIT_FAILURES` / `LLM_CIRCUIT_COOLDOWN_SECONDS` | Breaker threshold / cooldown | `5` / `30` |
| `LLM_PRICES` / `LLM_PRICE_CURRENCY` | Cost table per M tokens + currency | none / `USD` |
| `EMBEDDING_MODEL` | `<provider>/<model>` | `ollama/nomic-embed-text` |

### Cache

| Variable | Purpose | Default |
|---|---|---|
| `CACHE_BACKEND` | `none`, `memory`, `redis` | `none` |
| `REDIS_URL` | Required with `redis` | none |
| `CACHE_KEY_PREFIX` / `CACHE_TIMEOUT_SECONDS` / `CACHE_MEMORY_MAX_ENTRIES` | Prefix / max time per op / memory size | `koreai` / `0.5` / `10000` |
| `LLM_CACHE_TTL_SECONDS` / `EMBEDDING_CACHE_TTL_SECONDS` | Chat cache TTL (0 = off) / embedding TTL | `0` / `604800` |

### Agent runtime & orchestration

`MAX_PARALLEL_AGENTS=5`, `MAX_PLAN_TASKS=8`, `AGENT_TASK_TIMEOUT_SECONDS=120`,
`AGENT_TASK_RETRIES=1`, `AGENT_TASK_RETRY_BACKOFF_SECONDS=2`,
`REVIEW_RESULTS=true`, `RUN_TIMEOUT_SECONDS=600`, `RUN_MAX_TOKENS=none`,
`RUNS_API_MAX_ACTIVE=10`, `RUNS_MAX_ACTIVE_PER_TENANT=none`,
`TRACE_MAX_SPANS=500`.

### Guardian

`GUARDIAN_MAX_OBJECTIVE_CHARS=20000`, `GUARDIAN_BLOCKED_PATTERNS=none`,
`GUARDIAN_DETECT_SECRETS=true`.

### Browser agent

`BROWSER_ALLOWED_DOMAINS` (empty = off), `BROWSER_MAX_PAGES=3`,
`BROWSER_MAX_BYTES=1000000`, `BROWSER_MAX_CHARS_PER_PAGE=20000`,
`BROWSER_TIMEOUT_SECONDS=15`.

### Knowledge

`QDRANT_URL=http://localhost:6333`, `QDRANT_API_KEY=none`,
`QDRANT_COLLECTION=koreai_chunks`, `QDRANT_TIMEOUT_SECONDS=10`,
`EMBEDDING_BATCH_SIZE=32`, `KNOWLEDGE_CHUNK_SIZE=1000`,
`KNOWLEDGE_CHUNK_OVERLAP=150`, `KNOWLEDGE_MAX_UPLOAD_BYTES=20971520`,
`KNOWLEDGE_MAX_PAGES=500`, `KNOWLEDGE_MAX_CHUNKS=5000`,
`KNOWLEDGE_MAX_ACTIVE_INGESTIONS=2`, `KNOWLEDGE_TOP_K=5`,
`KNOWLEDGE_MIN_SCORE=none`.

### Memory

`MEMORY_HISTORY_MESSAGES=10`, `MEMORY_HISTORY_MAX_CHARS=12000`.

### Tools, sandbox, approvals

`TOOLS_CONFIG_PATH=tools.json`, `TOOL_TIMEOUT_SECONDS=30`,
`TOOL_MAX_CALLS_PER_TASK=5`, `TOOL_MAX_RESULT_CHARS=8000`,
`TOOL_APPROVAL_TTL_SECONDS=86400`, `TOOL_APPROVAL_SECOND_PERSON=false`,
`TOOL_IDEMPOTENT_ATTEMPTS=3`, `SANDBOX_RUNTIME=runsc`,
`SANDBOX_IMAGE=python:3.12-slim`, `SANDBOX_TIMEOUT_SECONDS=10`,
`SANDBOX_MEMORY_MB=256`, `SANDBOX_CPUS=1`, `SANDBOX_PIDS_LIMIT=64`,
`SANDBOX_MAX_CODE_CHARS=20000`, `SANDBOX_MAX_OUTPUT_CHARS=8000`,
`SANDBOX_MAX_CONCURRENT=2`.

### Slack

`SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET`, `SLACK_ALLOWED_CHANNELS`,
`SLACK_EVENTS_ENABLED=false`, `SLACK_TENANT_ID`, `SLACK_APPROVALS_CHANNEL`,
`SLACK_APPROVER_IDS`, `SLACK_TIMEOUT_SECONDS=10`.

### Multimodal (Phase 7)

See the `Multimodal foundation` section below and `docs/multimodal.md`.
Everything here is off by default.

## Model provider abstraction (`app/core/llm/`)

- `LLMProvider` interface (`chat(request, model)`). Adapters translate the
  neutral `ChatRequest` / `ChatResponse` types and raise `ProviderError`
  subclasses, never raw HTTP errors.
- Adapters: `OllamaProvider` (always registered), `OpenAIProvider` (with
  `OPENAI_API_KEY`), `AnthropicProvider` (with `ANTHROPIC_API_KEY`),
  `GoogleProvider` (with `GOOGLE_API_KEY`).
- `ModelRouter` picks the requested model, or the route's chain, or
  `DEFAULT_MODEL`, then tries fallbacks in order. Outages, timeouts, 5xx,
  429, auth errors and empty answers move to the next model; invalid
  requests and refusals are raised without fallback. Tokens of empty or
  refused answers are still counted.
- Every call logs provider/model/latency/tokens. `RUN_MAX_TOKENS` caps the
  run. Cost is tracked in `llm_usage` when `LLM_PRICES` is set. No
  built-in prices.
- Tool calling: `ChatRequest.tools` (JSON-Schema `ToolDefinition`s) and
  `ChatResponse.tool_calls`. Each adapter translates to its API. Arguments
  that are not a JSON object are kept as `invalid_arguments`.
- Embeddings: `OllamaProvider` (`/api/embed`) and `OpenAIProvider`
  (`/embeddings`). **No fallback between embedding models** on purpose:
  vectors from two models are not comparable.

## Agent runtime (`app/agents/`, `app/orchestration/`)

What a run does:

1. **Plan** — with `agent=`, one-task plan; otherwise Planner returns a JSON
   plan (`id`, `agent`, `instruction`, `depends_on`), validated (known
   agents, unique ids, no circular deps, ≤ `MAX_PLAN_TASKS`). Invalid plans
   are retried once with the error.
2. **Dispatch** — a task starts when its deps succeed and receives their
   outputs as data. Concurrent up to `MAX_PARALLEL_AGENTS` in the whole
   process, across all runs, bounded by `AGENT_TASK_TIMEOUT_SECONDS`.
3. **Aggregate** — leaf task outputs form the result.
4. **Review** — Reviewer checks the result against the objective
   (`{approved, summary, issues}`). A rejected result still completes.

Runs are kept in memory (lost on restart) unless `MEMORY_ENABLED=true`, in
which case they are persisted to SQLite (task memory).

### Guardian

Rule-based (no LLM call). Refuses objectives over the char limit or matching
`GUARDIAN_BLOCKED_PATTERNS`, before any model call. Drops task outputs, tool
arguments, tool results and cited passages containing credentials (private
keys, AWS, GitHub, OpenAI, Anthropic, Slack, Google) or blocked patterns.
Findings name the rule, never the text.

### Browser agent

Registered only with `BROWSER_ALLOWED_DOMAINS`. Every request checked: HTTP/S
on default ports, host allowlist, all resolved addresses public (no loopback
/ private / link-local / metadata), ≤ 3 redirects each re-checked,
`text/html` or `text/plain`, body capped. No JS rendering. Known gap: DNS
rebinding not prevented; the allowlist is the control.

### HTTP access (`/api/v1/runs`)

Off by default. Every run spends tokens. With `RUNS_API_ENABLED=true` and a
key (`X-API-Key`), `POST /api/v1/runs` returns `202` with the run; clients
poll until `completed`/`failed`/`cancelled`. A run that needs a person is
`waiting` (`waiting_for` says for what) and goes on by itself. Cancel and
resume available. An `Idempotency-Key` header makes a repeated `POST` answer
with the first run.
`GET /api/v1/runs/{id}/trace` returns the trace. With `X-Tenant-ID` in
`shared_key` mode the run acts for that tenant; in `api_keys` mode the
tenant comes from the key.

Known limits: specialists never execute code (only through granted tools);
Researcher is the only agent that searches documents; no streaming; tasks
are retried only after provider outages/rate limits, from the last tool call
they made.

## Knowledge and memory (`app/knowledge/`, `app/memory/`)

Off by default. Requires Qdrant + an embedding model.
In `shared_key` mode every request names a tenant in `X-Tenant-ID` (1–64 chars:
letters, digits, `_`, `.`, `-`); in `api_keys` mode the tenant comes from the
key. Another tenant's data answers `404`.

- **`POST /api/v1/knowledge/documents?filename=...`** — PDF, background
  ingestion (extract → chunk → embed → Qdrant → `ready`). Password-protected
  PDFs and scans (no text layer) fail with a reason. OCR not implemented.
- **Chunking** never spans two pages, so every citation has one page.
- **`POST /api/v1/knowledge/search`** — returns `{chunk_id, document_id,
  filename, page, text, score}`.
- **RAG and citations** — the Researcher (`KnowledgeAgent`) must cite
  passages as `[S1]`, `[S2]`… The tenant comes from the run, never from
  the plan. Labels are moved to run-wide numbering when a task finishes.
  The Reviewer receives cited passages and checks cited claims against them.
- **Conversation memory** — with `MEMORY_ENABLED=true` and a
  `conversation_id`, last `MEMORY_HISTORY_MESSAGES` messages are given to
  Planner and agents (within `MEMORY_HISTORY_MAX_CHARS`, labels removed).
- **Task memory** — every run persisted to SQLite on start and on every change
  of a task; survives restarts. A waiting run still waits; a run that was
  working when the process stopped is marked failed and can be resumed, also
  after a crash (unless it had no plan yet).

Known limits: PDF only (no OCR); PDF parsing runs in-process (not in the
sandbox); no retention policy; Graph RAG and episodic memory not implemented;
PostgreSQL persistence planned for larger deployments.

## Tools and integrations (`app/tools/`, `app/integrations/`)

Off by default. `TOOLS_ENABLED=true` enables `/api/v1/tools` and
`/api/v1/approvals` and lets agents act on external systems — grant only
what each agent needs.

### How a tool call runs

Agent granted tools runs a bounded loop: model requests calls, each goes
through `ToolExecutor`, results go back to the model, bounded by
`TOOL_MAX_CALLS_PER_TASK`. Executor:
1. Resolves tool among those **granted to that agent** (deny by default),
   and asks the agent policy: agent suspended or expired, tool not in its
   registration, above its risk, or grant expired.
2. Validates arguments against the tool's JSON Schema.
3. Guardian checks arguments (credential/pattern), then the agent policy
   checks their values against the ones the agent registry allows.
4. If the call needs approval, stores an approval request and tells the
   model `pending_approval` without running it. When images are involved,
   that is every call but a low-risk read (see "Tool risk" below).
5. Otherwise runs within `TOOL_TIMEOUT_SECONDS`. A write, or a call a person
   had to approve, is recorded in the journal first and claimed by one
   caller, so a retry, a resume or a restart does not send it again.
6. Guardian checks result/error; result capped at `TOOL_MAX_RESULT_CHARS`.

Each task records `tasks[].tool_calls` — tool, args, status
(`executed`/`failed`/`denied`/`pending_approval`/`unknown`), result or error,
approval id, operation id. `run.approval_requests` lists approvals the run
asked for.

Full reference of the journal, retries, approvals and recovery:
[docs/execution-recovery.md](../docs/execution-recovery.md).

### Tools file (`TOOLS_CONFIG_PATH`)

JSON with `connectors`, `permissions` (agent → `<connector>.<op>` or
`<connector>.*`), `requires_approval` overrides (which cannot lift the
approval of runs that involve images). No secrets in the file;
connectors name an env var (`secret_env`). Backend refuses to start on
invalid file, missing credential, or grant naming nothing that exists.

### REST connectors

`base_url`, optional `auth` (`bearer` or `header`), static `headers`,
`timeout_seconds`, `max_response_bytes`, `operations`. Each operation is one
tool with a fixed method/path; path params percent-encoded, `.`/`..`
refused; host must resolve to public addresses unless
`allow_private_network`; credentials only over HTTPS unless
`allow_insecure_http`; no redirects. No vendor-specific connectors. An
operation whose service documents idempotency keys can declare `idempotency`
(`valid_for_seconds`, `header`, `quoted`): only then can an action whose
outcome is unknown be sent again, with the same key.

### Tool risk

Each tool has a `risk`, set by the code or the tools file only and shown by
`GET /api/v1/tools`: `write`, `sensitive_read`, `low_risk_read` or
`unclassified`. A `GET` operation declares `"read_risk": "low"` (public
information) or `"sensitive"` (private data); without it, it is
unclassified. Any other method is a write for this purpose, and declaring
`read_risk` on one stops the backend at startup. `slack.read_messages` is
sensitive, `sandbox.run_python` low risk.

In a run given images, and in every other run of its conversation, calls of
every tool but a `low_risk_read` wait for approval, whatever
`requires_approval` says. Runs without images are unchanged. See
[docs/multimodal.md](../docs/multimodal.md#approval-in-runs-that-involve-images).

### Approvals (`/api/v1/approvals`)

Held calls become approval requests (SQLite `tool_approvals`). **The run
waits** (`waiting`) without holding agent slots, also across restarts with
`MEMORY_ENABLED`, and goes on by itself with the outcome. `POST
/approvals/{id}/approve` checks every permission again and runs the stored
call once (compare-and-set on status); `reject` closes it; `revoke` withdraws
it. Requests expire after `TOOL_APPROVAL_TTL_SECONDS`. `decided_by` records
`key:<id>` (api_keys mode), `shared-key` (shared mode), or `slack:<user id>`.
With `TOOL_APPROVAL_SECOND_PERSON=true` (needs `AUTH_MODE=api_keys`) whoever
started or resumed the run cannot approve what it asks for (`403`).

`/api/v1/operations` lists the external actions and how they ended. One whose
outcome nobody can tell is `needs_review`: a person checks and answers with
`POST /operations/{id}/resolve` (`done` or `not_done`), which sends nothing.

Each request says whether images are involved: `run_has_images` (the run was
given some, `image_labels`), `conversation_has_image_history` (another run of
its conversation was). Both are null on requests made before they were
recorded. Slack messages say the same.

### Slack

Setup + manifest: `integrations/slack/`. Tools: `slack.post_message`
(write, approval by default), `slack.read_messages` (read). Mentions
(`SLACK_EVENTS_ENABLED`) start runs for `SLACK_TENANT_ID` and post the result
in the thread. Approval buttons in `SLACK_APPROVALS_CHANNEL` — only
`SLACK_APPROVER_IDS` may press. Every inbound request verified by signature
(≤ 5 min old). The thread hears that a run paused and, once it is decided,
its result, also after a restart. Known limits: the whole workspace acts for
one tenant (`SLACK_TENANT_ID`); threads are not mapped to conversations.

## Security and observability (`app/security/`, `app/observability/`)

Everything below is on whenever the runs API is on, except API keys
(opt-in) and metrics (opt-in).

### Authentication and tenants

- `shared_key` (default): one key; caller names tenant in `X-Tenant-ID`.
  **Refused at startup with `ENVIRONMENT=production`.**
- `api_keys`: per-tenant keys, `kai_<id>_<secret>`; only SHA-256 stored.
  Can expire and be revoked. Tenant comes from the key; `X-Tenant-ID`
  naming another tenant returns `403`.

Keys are managed with `python -m app.security keys create|list|revoke`, and
agent suspensions with `python -m app.security agents
suspend|reinstate|list|revisions`.

### Roles (fixed four)

`viewer` → `member` (default) → `approver` → `admin`. Every route declares
its permission; `tests/test_rbac_api.py` enforces that.

### Tenant permissions

Optional `TENANT_PERMISSIONS_PATH`: narrows agents, tools and modalities per
tenant. Never widens. Backend refuses to start on invalid file.

### Agent governance (`app/governance/`)

Optional `AGENT_REGISTRY_PATH`: who each agent is (owner, organization,
version, purpose) and what it may do (environments, data scope, `max_risk`,
tool grants with argument limits, approvals and expiry). Agents outside the
file do not run. It never widens the tools file or the tenant permissions, and
never lifts an approval or a Guardian check. Backend refuses to start on an
invalid file. Start from `agents.example.json`.

Suspension works with or without the file: `POST /api/v1/agents/{name}/suspend`
(`agents:manage`, admin) for the tenant, the CLI for one tenant or all. Checked
before every task, retry and tool call, on approval of a held call, and before
an agent's result is used. If suspensions cannot be read, no agent works.

Full reference: [docs/agent-governance.md](../docs/agent-governance.md).

### Tenant isolation

Every route acts for the principal's tenant. Tools may belong to a tenant
(`Tool.tenant_id`). `RUNS_MAX_ACTIVE_PER_TENANT` prevents one tenant from
consuming every slot.

### Execution boundaries

`RUN_TIMEOUT_SECONDS`, `RUN_MAX_TOKENS` (checked after planning and after
each task). Each limit hit is logged, counted and audited
(`run.limit_exceeded`).

### Failure recovery

- **Task retries** after provider outage/rate limit only, from the last tool
  call, so an action is not repeated. Bounded by `AGENT_TASK_RETRIES` +
  backoff.
- **Cancel** — `POST /runs/{id}/cancel`. Audited. `409` once finished.
- **Resume** — `POST /runs/{id}/resume`. Starts a new run reusing succeeded
  tasks; a task that was calling tools goes on from its last call, and
  actions already done are not done again. Audited. `409` for completed,
  in-progress, waiting, no-plan or already resumed runs, and when a task may
  have changed something and left no progress to go on from.
- **Restarts** — approved calls that had not started run, waiting runs go on,
  and an action that was being sent waits for a person
  (`app/orchestration/housekeeping.py` repeats this every 30 s).

### Token and cost tracking

Every model call is recorded (`llm_usage`) with tenant, run, task, provider,
model, tokens and cost (from `LLM_PRICES`; no built-in prices). `GET
/api/v1/usage?group_by=model|day|run|agent` (`usage:read`) aggregates per
tenant.

### Workspace description

`GET /api/v1/workspace` (`runs:read`) tells a client what it is talking to: the
caller with its role and permissions, the features that are on, the limits, the
agents with their model chains, and the providers. Read-only, without keys or
addresses. `circuit` and `last_call` of a model come from calls already made
and are null when nothing is known, so reading them calls no model. The Control
Center is built on it.

### Audit log

Append-only, in SQLite (`audit_events`) and JSON lines on `koreai.audit`
logger. Actions: `auth.failed`, `access.denied`, `run.created`,
`run.cancelled`, `run.resumed`, `run.waiting`, `run.continued`,
`run.limit_exceeded`, `tool.called`, `approval.*`, `operation.needs_review`,
`operation.resolved`, `document.*`, `conversation.*`,
`api_key.*`, `agent.*`, `consent.*`, `media.*`, `audio.*`, `attachment.*`.
Each event: time, tenant, actor, outcome, target, request id, details.
**Never** stores objectives, tool args/results, or document text.

### Traces and metrics

- Every request gets `X-Request-ID` and `X-Process-Time-Ms`.
- Every run records spans: planning, tasks, LLM calls (provider/model/attempt
  /fallback/tokens), tool calls, document searches, review. Bounded by
  `TRACE_MAX_SPANS`.
- `GET /metrics` (bearer `METRICS_TOKEN`): HTTP, runs, tasks, LLM calls
  /tokens/latency, tool calls, actions in doubt, auth failures, Guardian blocks, limits hit,
  retries, cost, circuit breakers, cache ops. Labels never carry tenant ids,
  run ids or user input.

### Secrets

`<NAME>` or `<NAME>_FILE` (both = error; files > 64 KiB refused). Known
secrets and credential-looking values are redacted from logs, including
exception text. Tools file refused if it contains a credential.

### Isolated code execution (`sandbox.run_python`)

Runs Python in a fresh container per call, `docker run` under gVisor
(`SANDBOX_RUNTIME=runsc`): no network, read-only rootfs with small
`/tmp`, unprivileged user, all capabilities dropped, `no-new-privileges`,
memory/CPU/PID limits, time limit, capped code/output. Image never pulled
implicitly. Needs `docker` CLI + gVisor on the host; **not available inside
the Compose backend container**. An agent can use it only with an explicit
grant.

## Enterprise infrastructure (Phase 6)

### Model routes and fallback

`MODEL_ROUTES` gives an agent its own chain (JSON route → model or list).
Routes: `planner`, `reviewer`, `researcher`, `analyst`, `developer`,
`creative`, `browser`. Unknown route or unconfigured provider **stops
startup**.

Circuit breaker per model. After `LLM_CIRCUIT_FAILURES` consecutive failures
(that would move to the next model — outages, timeouts, 5xx, 429, auth
errors, empty answers) the circuit opens for
`LLM_CIRCUIT_COOLDOWN_SECONDS`; then one call at a time tests it (half
open). Invalid requests, refusals, cancelled calls do not count. Breakers
live in the process.

### Cache

`CACHE_BACKEND=none|memory|redis`. Keys are SHA-256 of tenant + entry kind +
whole request. Chat cache only when `LLM_CACHE_TTL_SECONDS > 0`. **Never
cached:** answers with tool calls, empty answers, token-limited answers,
Guardian-blocked answers, invalid plan/review. Cache hit = no model call,
no usage/cost. Cache error or > `CACHE_TIMEOUT_SECONDS` counts as a miss and
never fails a request.

### Readiness and graceful shutdown

`GET /ready`: `ready` (200), `degraded` (200, optional check failed),
`not_ready` (503, database failed), `starting`/`draining` (503). On SIGTERM:
`/ready` returns `draining`, new runs refused `503`, in-flight runs and
ingestion get `SHUTDOWN_GRACE_SECONDS` to finish; leftovers are cancelled
and marked failed at next start (resumable).

### Backups

`python -m app.core.backup <path>` — online SQLite backup, verified with
`PRAGMA integrity_check`, published only after verification, never
overwriting an existing file.

## Multimodal foundation (Phase 7, off by default)

Four flags. `MULTIMODAL_ENABLED` needs `RUNS_API_ENABLED`; `VOICE_ENABLED`
and `ATTACHMENTS_ENABLED` each need `MULTIMODAL_ENABLED` (not each other);
`IMAGE_INPUT_ENABLED` needs `ATTACHMENTS_ENABLED`. The backend refuses to
start with a flag on and its requirement off.

| Flag | Feature | Phases |
|---|---|---|
| `MULTIMODAL_ENABLED=true` | `media_consents`, `media_usage`, temp dir, `media_storage` readiness check. No route. | 7.0 |
| `VOICE_ENABLED=true` | `/api/v1/audio/*` — `/notice`, `/consent`, `/transcriptions`, `/usage`. Transcript returned in response; not persisted, not logged, not cached. Guardian-checks text first (`422 transcript_rejected`). | 7.1 |
| `ATTACHMENTS_ENABLED=true` | `/api/v1/attachments/*` — upload, list, get metadata, get content, delete. Images decoded, stripped of EXIF/GPS, resized to ≤ 1568 px, re-encoded. Hourly purge of expired attachments, which keeps running (with the reconciliation of deleted conversations) when the flag is off. | 7.2a |
| `IMAGE_INPUT_ENABLED=true` | `attachments` field on `POST /runs`, `/api/v1/vision/*`. Images labelled `A1`, `A2`… sent inline (base64) only to models the capability table allows; `422 model_lacks_vision` / `428` without consent. Run/conversation/logs/traces keep labels, never images. The text in each image is read on the server (RapidOCR) and checked by the Guardian before any model sees it: `422 image_rejected` on a finding, `503 image_screening_unavailable` when it cannot be done, no override (`IMAGE_SCREENING=off` outside production only). Tool calls other than low-risk reads wait for approval, also in the conversation's later runs (table `conversation_image_runs`); reviews say `image_content_checked: false`. | 7.2b |

Limits: `MEDIA_MAX_ACTIVE`, `AUDIO_MAX_BYTES`, `AUDIO_MIN_SECONDS`,
`AUDIO_MAX_SECONDS`, `AUDIO_FORMATS`, `STT_MODEL`,
`STT_FALLBACK_MODELS`, `IMAGE_MAX_BYTES`, `IMAGE_MAX_PIXELS`,
`IMAGE_MAX_SIDE`, `IMAGE_FORMATS`, `ATTACHMENTS_RETENTION_DAYS`,
`ATTACHMENTS_MAX_PER_TENANT`, `IMAGE_INPUT_MAX_PER_RUN`,
`IMAGE_SCREENING_TIMEOUT_SECONDS`, `IMAGE_SCREENING_MEMORY_MB`. See
`docs/multimodal.md` for full detail and error codes.

## Health and readiness

`GET /health` — liveness only (process is up). Does not check Qdrant or
providers.

`GET /ready` — ready-to-serve; runs every check with a 2 s limit, never
shows error details.

```json
{"status": "ok",  "service": "koreai-backend", "version": "0.1.0", "environment": "development", "timestamp": "..."}
{"status": "ready", "checks": {"database": "ok", "cache": "ok", "vector_store": "ok"}, "timestamp": "..."}
```

## Known limits

- **Single process per database.** Run state, cancellation, recovery,
  circuit breakers and metrics live in one process. Horizontal scaling
  needs PostgreSQL persistence (planned).
- **SQLite as the system of record.** Suitable for one writer process and
  moderate load. Postgres is in the dev Compose stack but not used.
- **Polling, not streaming.** No `/stream`, no WebSocket.
- **External actions are not exactly once.** At most once for a service
  without idempotency keys; when nobody can tell whether an action happened,
  a person must check. See
  [docs/execution-recovery.md](../docs/execution-recovery.md#what-is-guaranteed).
- **Interrupted runs are resumed by a person,** not automatically.
- **Image screening finds what OCR reads.** Credentials and blocked patterns in
  handwriting, very small or hidden text can pass, and it does not detect
  prompt injection. The approval rule above limits what follows.
- **Runs cannot be deleted through the API.** No retention policy.
- **Knowledge:** PDF only, text layer only, no OCR, no other formats.
  Changing to a different embedding model with different vector size
  requires a new `QDRANT_COLLECTION`.
- **Browser agent:** no JS rendering, no DNS-rebinding protection.
- **Connectors:** generic REST only. No vendor-specific or database tools.
- **Sandbox:** needs Docker + gVisor on the host; not inside the Compose
  backend container.
- **Identity:** four fixed roles; no user accounts, no SSO, no HTTP key
  management, Slack users not mapped to roles.
- **Cost:** tracked, not capped. No built-in prices.
- **Prompt injection:** mitigated by prompting and Guardian rules, not
  eliminated.
- **Release:** workflow exists, no tag has been pushed.
- **Control Center:** shows backend health only; `/dashboard` is a
  simulated prototype.
- **Monitoring:** Prometheus metrics are exposed; no dashboards, no alert
  rules, no OpenTelemetry trace export.
- **Sizing:** no capacity or performance benchmarks published.
- **Deployment target:** single-host Docker Compose only. No K8s manifests.

## Further documentation

| Document | Contents |
|---|---|
| `../README.md` | Front page of startIN. |
| `../docs/README.md` | Index of the documentation: architecture, agents, orchestration, governance, API reference, configuration, security. |
| `../docs/deployment.md` | Production runbook: release, deploy, upgrade, roll back, back up, restore, rotate secrets. |
| `../docs/agent-governance.md` | Who each agent is, what it may do, and how to stop it. |
| `../docs/execution-recovery.md` | Journal of external actions, idempotency, approvals, retries and recovery: states, guarantees, limits. |
| `../docs/multimodal.md` | Phase 7 detail: consent, retention, error codes. |
| `../docs/ocr-benchmark.md` | Tesseract and RapidOCR compared for image screening, and what the screening finds. |
| `../docs/go-gateway-evaluation.md` | Decision not to adopt the Go gateway prototype. |
| `../integrations/slack/README.md` | Slack app setup and security notes. |
| `../prototypes/README.md` | Earlier prototypes kept for reference. |
