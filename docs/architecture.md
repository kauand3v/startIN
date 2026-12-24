# Architecture

How startIN is put together: the processes, the packages, the data stores and the path a request takes through them. For how a run is planned and executed, see [Orchestration](orchestration.md) and [Execution engine](execution-engine.md).

- [Shape of the system](#shape-of-the-system)
- [Components](#components)
- [Life of a request](#life-of-a-request)
- [Startup and shutdown](#startup-and-shutdown)
- [Data and storage](#data-and-storage)
- [Technology](#technology)
- [Project structure](#project-structure)
- [Design decisions](#design-decisions)
- [Boundaries](#boundaries)

## Shape of the system

startIN is deliberately **one backend process**: a FastAPI application whose components run together in memory. It uses three data services (SQLite, Qdrant and Redis) and reaches model providers and business systems over HTTP. The Control Center is a separate Next.js application. Its server calls the backend, so a browser never does.

```mermaid
flowchart TB
    subgraph IN["Who calls it"]
        direction LR
        APIC["API clients"]:::ext
        SLK["Slack workspace"]:::ext
        WEB["Browser"]:::ext --> CC["Control Center<br/>Next.js server"]:::core
    end

    subgraph BE["startIN backend · one FastAPI process"]
        MW["Request middleware<br/>request id, timing, logs"]:::core
        AUTH["Authentication, roles,<br/>tenant resolution"]:::guard
        API["REST routers /api/v1"]:::core
        ORCH["Orchestrator<br/>plan, dispatch, aggregate, review"]:::core
        AG["Agents"]:::agent
        GRD["Guardian<br/>rules, no model"]:::guard
        TL["Tool executor<br/>grants, schemas, approvals"]:::guard
        KN["Knowledge service<br/>ingestion, retrieval"]:::core
        MR["Model router<br/>routes, fallback, breakers"]:::core
        MM["Multimodal, off by default<br/>audio, images, consent"]:::core
    end

    subgraph DATA["What it stores"]
        direction LR
        SQL[("SQLite<br/>system of record")]:::data
        QD[("Qdrant<br/>document vectors")]:::data
        RD[("Redis<br/>cache")]:::data
        FS[("Attachment files")]:::data
    end

    subgraph OUT["What it calls"]
        direction LR
        LLM["Model providers"]:::ext
        REST["REST connectors"]:::ext
        SAPI["Slack Web API"]:::ext
        SBX["Docker + gVisor<br/>sandbox"]:::ext
    end

    APIC --> MW
    SLK -->|signed requests| MW
    CC -->|"GET /health"| MW
    MW --> AUTH --> API
    API --> ORCH
    API --> KN
    API --> TL
    API --> MM
    ORCH --> AG
    ORCH --> GRD
    AG --> MR
    AG --> TL
    AG --> KN
    TL --> GRD
    MR --> LLM
    MR <--> RD
    KN --> QD
    TL --> REST
    TL --> SAPI
    TL --> SBX
    MM --> FS
    ORCH --> SQL

    classDef core fill:#111214,stroke:#B7F36B,color:#E9E7DF
    classDef agent fill:#B7F36B,stroke:#111214,color:#111214
    classDef guard fill:#FF765E,stroke:#111214,color:#111214
    classDef data fill:#E9E7DF,stroke:#111214,color:#111214
    classDef ext fill:#7774E8,stroke:#111214,color:#111214
```

Every diagram in this documentation uses the same colours: **ink** for the runtime, **lime** for agents, **coral** for a control that can stop something, **paper** for data and **iris** for systems outside startIN.

Slack requests do not carry an API key. Each one is verified against the Slack signing secret instead.

## Components

| Component | Package | Responsibility |
|---|---|---|
| Application factory | `app/main.py` | Builds the app and its services from the feature flags, mounts only the routers whose feature is on, manages startup and draining. |
| API layer | `app/api/` | Routers, authentication and tenant dependencies, one declared permission per route (`deps.py`). |
| Orchestration | `app/orchestration/` | Planner, plan validation, the run engine, run and task state with checked transitions. |
| Agents | `app/agents/` | The agent interface, the specialists, the Researcher with retrieval, the Browser agent, the Reviewer, the Guardian and the registry. |
| Model layer | `app/core/llm/` | Provider adapters, neutral chat and tool types, routing, fallback, circuit breakers, embeddings, prices, vision capabilities. |
| Knowledge | `app/knowledge/` | PDF extraction, chunking, vector store, background ingestion, retrieval, citation numbering. |
| Memory | `app/memory/` | Conversations and persisted runs. |
| Tools | `app/tools/` | Registry, tools file, grants, approval policy, executor, approvals, REST connectors, the sandbox tool. |
| Integrations | `app/integrations/slack/` | Slack client, tools, mentions, approval buttons, signature verification. |
| Security | `app/security/` | API keys, roles, tenant permissions, audit log, secrets, code sandbox, operator command line. |
| Observability | `app/observability/` | Request middleware, traces, Prometheus metrics, token and cost ledger. |
| Core services | `app/core/` | Settings, logging, SQLite helper, tenant ids, outbound address checks, cache, readiness, backups. |
| Multimodal | `app/multimodal/` | Media validation, speech-to-text, image sanitisation and attachments, notices and consent, image screening. Off by default. |
| Control Center | `frontend/` | The web interface, and a server that keeps the session and forwards an allowed list of routes. It stores nothing. See [Frontend](frontend.md). |

`tests/test_package_layout.py` keeps this layout in place.

## Life of a request

A run is asynchronous. The API answers `202 Accepted` as soon as the run is admitted, and the client polls until it reaches a final status.

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant A as API layer
    participant O as Orchestrator
    participant G as Guardian
    participant P as Planner
    participant S as Specialist agents
    participant R as Reviewer

    C->>A: POST /api/v1/runs {objective}
    A->>A: request id, API key, tenant, role
    A->>A: capacity (429 when full)
    A->>O: submit
    O->>G: is the objective allowed?
    O-->>C: 202 with the run, status planning
    Note over O,R: Everything below runs in the background
    O->>P: plan this objective
    P-->>O: validated tasks and dependencies
    par tasks whose dependencies succeeded
        O->>S: task, results it depends on
        S-->>O: output, citations, tool calls
        O->>G: is the output clean?
    end
    O->>R: does the result meet the objective?
    R-->>O: approved, summary, issues
    C->>A: GET /api/v1/runs/{id}
    A-->>C: output, citations, review, usage, cost
```

The request id appears in the response (`X-Request-ID`), in every log line the run writes, including the background ones, and in every audit event.

## Startup and shutdown

**Startup is strict.** A flag without the flags it needs, a model route for an unknown agent, a provider without its key, a tools file with an invalid schema, a grant that matches no tool, or a tenant permissions file with an unknown agent stops the backend with a message. Nothing waits to fail on the first request.

At startup the backend also repairs state a stopped process left behind. Runs, documents and approvals that were in progress are marked failed, and attachments of deleted conversations are removed.

**Shutdown drains.** From the stop signal on, `/ready` answers `draining` and new runs and uploads are refused with `503`. Work in progress gets `SHUTDOWN_GRACE_SECONDS` (20 by default) to finish. What is left is cancelled and can be resumed later.

| Endpoint | Answers | Use it for |
|---|---|---|
| `GET /health` | `200` while the process runs | Liveness |
| `GET /ready` | `200` `ready` or `degraded`, `503` `starting`, `draining` or `not_ready` | Readiness. Only the database is required. Cache, vector store and media storage degrade it. |

## Data and storage

| Store | Technology | What it holds | Lifetime |
|---|---|---|---|
| **System of record** | SQLite in WAL mode, at `SQLITE_PATH` | API key hashes, audit events, usage and cost, approvals, the document registry, conversations, runs. With multimodal on: consents, media usage, attachment metadata. | Durable. Back it up with `python -m app.core.backup`. |
| **Vectors** | Qdrant, over REST | One collection for all tenants. Each point holds the tenant, document, file name, page, text and embedding model. | Rebuilt by uploading the documents again. |
| **Cache** | Redis or process memory | Embeddings (7 days) and, when enabled, complete chat answers. | Disposable. Redis writes nothing to disk in either Compose stack. |
| **Attachments** | Files in `ATTACHMENTS_DIR/<tenant>/<id>` | Sanitised copies of uploaded images. | `ATTACHMENTS_RETENTION_DAYS` (7). Not part of the SQLite backup. |
| **Temporary media** | `MEDIA_TMP_DIR` | Uploaded audio while its request runs. | Removed when the request ends. |
| **Process memory** | Python | Active tasks, circuit breakers, counters. Runs too, when `MEMORY_ENABLED` is off. | Lost on restart. |

Each store creates its own tables when its feature is first used. There is no migration tool. PostgreSQL is started by the development stack and **is not used by the backend**.

**Retention.** Image attachments are the only data with an automatic expiry. Conversations, documents and attachments can be deleted through the API. Runs, audit events and usage records cannot.

## Technology

| Layer | Choice | Notes |
|---|---|---|
| Backend | Python 3.11+, FastAPI, Uvicorn, Pydantic v2 | CI tests 3.11 and 3.12. The image uses 3.12. |
| HTTP | httpx | For every provider, Qdrant, Slack, connectors and the Browser agent. No vendor SDK. |
| Storage | SQLite, Qdrant 1.20.4, Redis 8.12 | Versions pinned in Compose and CI. |
| Documents and media | pypdf, Pillow, tinytag, python-multipart, RapidOCR | RapidOCR is the optional `ocr` extra. |
| Metrics | prometheus-client | `GET /metrics`. |
| Control Center | Next.js 16, React 19, TypeScript 5, Tailwind CSS 3, TanStack Query, Zustand, Zod, three.js | Standalone build. |
| Quality | pytest, Ruff, Vitest, Testing Library, ESLint, `tsc` | All run in CI. |
| Browser tests | Playwright, axe | Run by hand with `npm run e2e`. |
| Delivery | Docker, Docker Compose, GitHub Actions | Release images are defined for GHCR and have not been published. |

There is no agent framework (LangChain or similar), no WebSocket and no message queue.

## Project structure

```text
startIN/
├── backend/
│   ├── app/                    The packages in the table above
│   ├── tests/                  pytest suite, with end-to-end tests on a real server
│   ├── benchmarks/ocr/         Comparison of OCR engines. Not shipped.
│   ├── tools.example.json      Example connectors, grants and approval rules
│   └── tenants.example.json    Example tenant permissions
├── frontend/                   Control Center (Next.js)
├── infrastructure/compose/     Development and production stacks, smoke tests
├── integrations/slack/         Slack app manifest and setup
├── docs/                       This documentation
├── assets/                     Brand files, badges, screenshots and recordings
├── scripts/                    Demo data and capture, brand files, documentation checks
├── prototypes/                 Earlier Python and Go code. Not used by the product.
└── .github/workflows/          ci.yml and release.yml
```

Start reading the code here:

| File | Why |
|---|---|
| `backend/app/main.py` | Exactly which services exist for a given configuration. |
| `backend/app/orchestration/engine.py` | The run engine. |
| `backend/app/tools/executor.py` | The boundary every tool call crosses. |
| `backend/app/agents/guardian.py` | Policy and credential rules. |
| `backend/app/api/deps.py` | Where identity, tenant and permission are enforced. |

## Design decisions

| Decision | Reason | Cost |
|---|---|---|
| One process | Orchestration, cancellation and limits stay simple and testable without a queue. | One backend per database. No horizontal scaling. |
| SQLite as the system of record | No service to operate, and online backups. | One writer. Several replicas need PostgreSQL, which is planned. |
| Rule-based Guardian | A prompt cannot argue with a regular expression. | It finds patterns, not intentions. |
| Runs never wait for a person | An open approval cannot hold agent slots or time a run out. | The run does not continue after the decision. |
| Providers called over plain HTTP | One neutral contract and a small dependency set. | Provider features are added by hand. |
| No fallback between embedding models | Vectors of two models are not comparable. | If the embedding model fails, the operation fails. |
| Python router instead of the Go gateway prototype | The prototype had 11 reproduced defects and little to gain. | See the [evaluation](go-gateway-evaluation.md). |

## Boundaries

- One backend process per SQLite database. A second one would mark the first one's runs as interrupted.
- Clients poll. There is no streaming.
- Single-host Docker Compose is the only supported deployment. There are no Kubernetes manifests.
- No capacity or performance figures have been measured for the platform.

## Naming

The product is **startIN**. The code keeps its first name, KoreAI, in technical identifiers, and this documentation uses them as they are:

| Identifier | Value |
|---|---|
| Python and npm packages | `koreai-backend`, `koreai-frontend` |
| Release image names | `ghcr.io/kauand3v/koreai-backend`, `ghcr.io/kauand3v/koreai-frontend` |
| Database, collection, cache prefix | `koreai.db`, `koreai_chunks`, `koreai` |
| API keys and metrics | `kai_…`, `koreai_…` |
| Slack app | `KoreAI` |
