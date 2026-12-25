<p align="center">
  <img src="assets/brand/startin-banner.svg" alt="startIN. Intelligence in Motion." width="100%">
</p>

<p align="center">
  <strong>A self-hosted platform where AI agents plan and do the work, and people decide what the agents may touch.</strong>
</p>

<div align="center">

[![CI](https://github.com/kauand3v/startIN/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/kauand3v/startIN/actions/workflows/ci.yml)
[![Status: pre-alpha](assets/badges/status.svg)](docs/roadmap.md)
[![Python 3.11 and 3.12](assets/badges/python.svg)](backend/pyproject.toml)
[![Next.js 16](assets/badges/nextjs.svg)](frontend/package.json)
[![License: MIT](assets/badges/license.svg)](LICENSE)
[![Documentation](assets/badges/docs.svg)](docs/README.md)
[![Security policy](assets/badges/security.svg)](SECURITY.md)

[Quickstart](#quickstart) &nbsp; [Documentation](docs/README.md) &nbsp; [API](docs/api-reference.md) &nbsp; [Roadmap](docs/roadmap.md) &nbsp; [Changelog](CHANGELOG.md) &nbsp; [Português](README.pt-BR.md)

</div>

Give startIN an objective. A Planner splits it into tasks, specialised agents work on them side by side, and a Reviewer compares the result with what you asked for. Agents quote your documents by page. When one of them wants to change something in another system, the action stops and waits for a person.

> [!IMPORTANT]
> **startIN is pre-alpha.** What is described here is on `main` and covered by automated tests that use a simulated model ([details](#what-has-been-tested-and-how)). There is no release yet and no production deployment is documented. You work with agents in the web interface, through the API or from Slack.

## See it work

<p align="center">
  <a href="docs/screenshots.md"><img src="assets/screenshots/01-command-center.webp" alt="The startIN Command Center: seven agents as geometric forms around an orbit, recent executions, pending approvals and the bar where an objective is written" width="100%"></a>
</p>

**Agents work on an objective together.** The Planner splits it, and each agent passes its result on. [Watch the recording (MP4)](assets/animations/03-agent-task-delegation.mp4).

[![Still of the recording: the Planner has passed a task to the Researcher on the Command Center](assets/animations/03-agent-task-delegation.webp)](assets/animations/03-agent-task-delegation.mp4)

**A person decides what leaves startIN.** An action that changes something waits until someone has read exactly what will be sent.

![Recording: a person opens a held action, reads what the tool would receive and approves it](assets/animations/05-human-approval.gif)

**Answers come from your documents.** Each passage names its document and page.

![Recording: a question to the documents returns passages with their document and page](assets/animations/07-knowledge-retrieval.gif)

These are captures of the real application with a small local model and an invented company. Waiting for the model is played faster. See [all screens](docs/screenshots.md) and [all ten demonstrations](docs/demonstrations.md).

## Why startIN exists

A model can write a convincing answer. Work needs more than that: several steps in the right order, facts somebody can check, access to real systems, and a person who stays responsible for the outcome.

startIN is the layer between the two. It does not train a model and it is not a chat window. It decides which agent does what, which documents it may read, which tools it may call and which of those calls need a yes. Then it keeps the record.

## Core capabilities

| | What it does |
|---|---|
| **[Planning](docs/orchestration.md)** | Turns an objective into tasks with dependencies, checks the plan and runs independent tasks in parallel |
| **[Knowledge](docs/knowledge-memory.md)** | Searches the PDFs you upload and cites file, page and excerpt |
| **[Tools](docs/governance.md)** | Calls your REST applications and Slack, with fixed addresses and validated arguments |
| **[Human approval](docs/governance.md#human-approval)** | Holds writes until somebody approves them, in the API or in Slack. The run waits, and goes on after the decision |
| **[Agent governance](docs/agent-governance.md)** | Gives each agent an owner, limits and an expiry date, and lets an administrator suspend it at once |
| **[Safe recovery](docs/execution-recovery.md)** | Records every action before it is sent, so that a retry, a resume or a restart does not repeat it |
| **[Model choice](docs/providers.md)** | Four providers, one chain of models per agent, automatic fallback |
| **[Tenants and roles](docs/security.md)** | Separates the data, tools and agents of each tenant, with four roles for API keys |
| **[Evidence](docs/execution-engine.md#observing-a-run)** | Keeps a timeline, tokens, cost and an append-only audit log |
| **[Audio and images](docs/multimodal.md)** | Transcribes audio and gives images to models that can see. **Partial:** documents as run input have not started |

All of it is on `main`.

### What has been tested, and how

Three different things, which should not be read as one:

| | What it covers |
|---|---|
| **Tested with a simulated model** | The automated tests in CI, the browser tests of the Control Center, which are run by hand and not in CI yet, and the API examples on this page. startIN's own code is real. The answers of the models, Slack, the connected applications and the sandbox's Docker are stand-ins |
| **Tested on real Docker stacks** | CI builds the images, starts the development backend and the full production stack, and checks start-up, health, keys, roles, backup and restore. **No agent runs there and no model is called** |
| **Not tested yet** | An agent run inside a Docker stack with a real model, which is what the Quickstart does. Live accounts of the four providers, a Slack workspace, speech to text, and the gVisor sandbox on a host. The Control Center in browsers other than Chromium |

The screenshots and recordings come from a run by hand, outside Docker, with the real backend and a small local model. They show the product at work. They are not a repeatable test.

## Multi-agent architecture

Agents never talk to each other. The orchestrator hands the result of one task to the tasks that depend on it, so every exchange is recorded, limited and checked on the way.

```mermaid
flowchart LR
    OBJ(["Objective"]) --> GUARD["Guardian"]:::guard
    GUARD --> PLAN["Planner"]:::core

    PLAN --> RES["Researcher"]:::agent
    PLAN --> ANA["Analyst"]:::agent
    PLAN --> DEV["Developer"]:::agent
    PLAN --> CRE["Creative"]:::agent
    PLAN --> BRO["Browser"]:::agent

    RES --> REV["Reviewer"]:::core
    ANA --> REV
    DEV --> REV
    CRE --> REV
    BRO --> REV
    REV --> OUT(["Result, sources<br/>and verdict"])

    classDef core fill:#111214,stroke:#B7F36B,color:#E9E7DF
    classDef agent fill:#B7F36B,stroke:#111214,color:#111214
    classDef guard fill:#FF765E,stroke:#111214,color:#111214
```

In every diagram, lime is an agent, coral is a control that can stop something, and ink is the runtime.

## Agent ecosystem

| Agent | What it is for |
|---|---|
| **Planner** | Decides who does what, and in which order |
| **Researcher** | Finds facts, in your documents too, and cites them |
| **Analyst** | Finds patterns and risks, and separates findings from interpretation |
| **Developer** | Writes, explains and reviews code. It never runs it |
| **Creative** | Drafts, summaries and reports |
| **Browser** | Reads web pages on the domains you allow. Off until you name them |
| **Reviewer** | Compares the result with the objective, and cited claims with their source |
| **Guardian** | Rules, with no model behind them. Blocks credentials and the patterns you forbid |

Each agent can use its own model. An optional file registers who answers for each agent, what it may do and until when. It limits the built-in agents: a new agent still needs code. More in [Agent system](docs/agent-system.md) and [Agent governance](docs/agent-governance.md).

## Execution lifecycle

1. The **Guardian** checks the objective before any model is called.
2. The **Planner** writes the plan. Unknown agents, missing dependencies and cycles are refused.
3. **Agents** start as soon as the tasks they depend on have succeeded. The Guardian checks every output before anybody else reads it.
4. The results are combined, and the **Reviewer** writes a verdict. A result it rejects is still delivered, with the verdict attached.
5. You read the output with its sources, the verdict, the tokens and the cost.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> planning
    planning --> running
    running --> waiting: needs a person
    waiting --> running: decided
    running --> reviewing
    reviewing --> completed
    planning --> failed
    running --> failed
    waiting --> failed
    reviewing --> failed
    failed --> planning: resume, as a new run
    completed --> [*]
```

A run is asynchronous: the API answers `202` and you poll for the result. Time, tool calls and parallel tasks are limited, and a token budget can be set. A failed or cancelled run can be resumed without paying again for the tasks that succeeded.

> [!WARNING]
> startIN does not promise that an action happens exactly once in another system. It does not repeat one that was done. If the connection drops or the server stops while an action is being sent, nobody can tell from here whether it happened. Then a person has to check, unless you declared that the other system recognises repeated requests. [What is guaranteed](docs/execution-recovery.md#what-is-guaranteed).

## Governance and human approval

Nothing is allowed by default. A tool call passes six controls, and each of them can only narrow access:

1. The **agent** was granted the tool.
2. The **tenant** may use it.
3. The **arguments** match its schema.
4. The **Guardian** finds no credential or forbidden pattern in them.
5. A **person** approved it, if it changes something. This is the default for every write, and an operator can switch it off per tool.
6. The **address**, method and path are the ones the operator fixed.

A pending approval shows the exact arguments. Approving does not lift any limit: every check runs again at that moment, and two people pressing the button together send the call once. If nobody can tell whether an approved action happened, a person looks and [says so](docs/execution-recovery.md#settling-an-action-in-doubt). If nobody decides within 24 hours, the request expires.

The run waits for the decision and then goes on by itself, with the result of the action or with the refusal. With `MEMORY_ENABLED` it also survives a restart of the backend. A waiting run takes no agent's place, and the wait does not count against its time limit. [Governance](docs/governance.md) has the whole model, with roles and the audit log.

## Knowledge and memory

**Knowledge** is what you upload. startIN reads the text of a PDF page by page, stores the passages in Qdrant and lets the Researcher search those of its own tenant. Claims carry a label such as `[S1]`, tied to the file, the page and the excerpt. Scanned PDFs without a text layer are not supported.

**Memory** is what happened before. A conversation gives agents the recent messages, and runs survive a restart. Agents do not learn from past runs.

Both are off until you turn them on. See [Knowledge and memory](docs/knowledge-memory.md).

## Supported providers

| Provider | Chat and tools | Images | Embeddings | Speech-to-text |
|---|:-:|:-:|:-:|:-:|
| **Ollama** (local) | ✓ | Listed | ✓ | – |
| **OpenAI** and compatible servers | ✓ | ✓ | ✓ | ✓ |
| **Anthropic** | ✓ | ✓ | – | – |
| **Google Gemini** | ✓ | ✓ | – | – |

*Listed:* you name the Ollama models that can see images. The adapters are [tested against simulated responses](#what-has-been-tested-and-how), not live accounts, so try your model before you depend on it. Routes, fallback and prices are in [Providers](docs/providers.md).

## Control Center

The web interface does what the examples below do with `curl`. It calls a run an *execution*.

| | |
|---|---|
| **Command Center** | Write an objective, watch the agents work on it, decide what waits. Three views: Command, Immersive and Focus |
| **Executions, Orchestration, Agents** | The history, the plan as a graph or a timeline, and what each agent does and did. An admin can suspend an agent |
| **Governance** | Approvals with the exact arguments, actions nobody knows the outcome of, what each role may do, and the audit log |
| **Knowledge, Workspace** | Documents, search, conversations and stored images |
| **Integrations, System** | Providers, tools, services, limits, use and cost |

**It shows only what the backend reports**, and says when something is unavailable. You sign in with an API key, which is kept for 12 hours in an encrypted cookie that scripts on the page cannot read.

While a run is in progress it asks the backend for news every second, because there is no event stream yet. It shows the 100 latest runs, has no voice input and is in English only. [Frontend](docs/frontend.md) has the pages, the sign-in and the limits.

## Architecture

One backend process, three data stores and a separate web application. Your browser never calls the backend: the web application's own server does.

```mermaid
flowchart TB
    API["API clients"]:::ext --> BE
    SLK["Slack"]:::ext --> BE
    WEB["Browser"]:::ext --> CC["Control Center<br/>Next.js"]:::core --> BE

    subgraph BE["startIN backend, one FastAPI process"]
        direction TB
        SEC["Keys, roles, tenants"]:::guard --> ORC["Orchestrator"]:::core
        ORC --> AGT["Agents"]:::agent
        AGT --> TOOL["Tools, Guardian,<br/>approvals"]:::guard
        AGT --> KNOW["Knowledge"]:::core
        AGT --> ROUTE["Model router"]:::core
    end

    ORC --> SQL[("SQLite<br/>system of record")]:::data
    KNOW --> QD[("Qdrant<br/>vectors")]:::data
    ROUTE --> RD[("Redis<br/>cache")]:::data
    ROUTE --> LLM["Model providers"]:::ext
    TOOL --> SYS["Your applications,<br/>Slack, code sandbox"]:::ext

    classDef core fill:#111214,stroke:#B7F36B,color:#E9E7DF
    classDef agent fill:#B7F36B,stroke:#111214,color:#111214
    classDef guard fill:#FF765E,stroke:#111214,color:#111214
    classDef data fill:#E9E7DF,stroke:#111214,color:#111214
    classDef ext fill:#7774E8,stroke:#111214,color:#111214
```

One process keeps scheduling, limits and cancellation simple to reason about. It also means one backend per database, with no horizontal scaling for now. [Architecture](docs/architecture.md) explains the components, the stores and the reasons.

## Technology

| Layer | Built with |
|---|---|
| Backend | Python 3.11+, FastAPI, Pydantic v2, httpx |
| Data | SQLite, Qdrant, Redis |
| Control Center | Next.js 16, React 19, TypeScript, Tailwind CSS |
| Isolation | gVisor sandbox for code that agents ask to run. Needs a prepared host and a grant |
| Quality | pytest, Ruff, Vitest, Playwright, ESLint, GitHub Actions |
| Delivery | Docker Compose for development and production |

No agent framework and no provider SDK: orchestration and adapters are part of this repository.

## Quickstart

You need Docker with Compose v2. This starts everything with a local model, which is a download of several gigabytes. To use OpenAI, Anthropic or Google instead, see [Getting started](docs/getting-started.md#2-start-it). The parts were tested one by one, but [nobody has recorded the whole path with a real model yet](#what-has-been-tested-and-how).

```bash
git clone https://github.com/kauand3v/startIN.git
cd startIN

# settings: turn the runs API on and give it a key
cp infrastructure/compose/.env.example infrastructure/compose/.env
export RUNS_API_KEY=$(openssl rand -hex 32)
sed -i.bak -e "s/^RUNS_API_ENABLED=.*/RUNS_API_ENABLED=true/" \
           -e "s/^RUNS_API_KEY=.*/RUNS_API_KEY=$RUNS_API_KEY/" infrastructure/compose/.env

# start, and get the model
alias dc="docker compose -f infrastructure/compose/docker-compose.yml --profile ollama"
dc up -d --build
dc exec ollama ollama pull llama3.1

# first run
curl -X POST localhost:8000/api/v1/runs \
  -H "X-API-Key: $RUNS_API_KEY" -H "X-Tenant-ID: acme" -H "Content-Type: application/json" \
  -d '{"objective": "Compare fixed-price and time-and-materials contracts for a six-month project."}'
```

Read the result with the `id` from the answer:

```bash
curl localhost:8000/api/v1/runs/<id> -H "X-API-Key: $RUNS_API_KEY" -H "X-Tenant-ID: acme"
```

Or open the Control Center at <http://localhost:3000>. Sign in with the value of `RUNS_API_KEY` and the workspace `acme`, and the run is in *Executions*. The interactive API is at <http://localhost:8000/docs>. [Getting started](docs/getting-started.md) goes on with documents, tools, approvals, keys, and running without Docker.

## Configuration

Every setting is an environment variable. These are the ones to know first:

| Variable | What it decides |
|---|---|
| `DEFAULT_MODEL`, `FALLBACK_MODEL` | The model agents use, and what to try when it fails |
| `AUTH_MODE` | One shared key for development, or keys per tenant and role |
| `TOOLS_CONFIG_PATH` | The file with your connectors, grants and approval rules |
| `RUN_MAX_TOKENS`, `RUN_TIMEOUT_SECONDS` | How much a run may spend |

Capabilities are switched on one by one, and all of them are off by default.

### Feature-flag dependencies

```text
RUNS_API_ENABLED
├── MEMORY_ENABLED
├── KNOWLEDGE_ENABLED      (also needs Qdrant and an embedding model)
├── TOOLS_ENABLED          (also needs a tools file)
└── MULTIMODAL_ENABLED
    ├── VOICE_ENABLED      (also needs STT_MODEL)
    └── ATTACHMENTS_ENABLED
        └── IMAGE_INPUT_ENABLED
```

The backend refuses to start when a flag is on without what it needs. The complete list, with defaults, is in [Configuration](docs/configuration.md).

## Usage examples

The key goes in one place for all of them:

```bash
H=(-H "X-API-Key: $RUNS_API_KEY" -H "X-Tenant-ID: acme")
```

<details>
<summary><strong>Ask a PDF and get the page</strong></summary>

<br>

Needs `MEMORY_ENABLED` and `KNOWLEDGE_ENABLED`, and an [embedding model](docs/knowledge-memory.md#embedding-models).

```bash
curl -X POST "localhost:8000/api/v1/knowledge/documents?filename=notice.pdf" "${H[@]}" \
  -H "Content-Type: application/pdf" --data-binary @notice.pdf

curl -X POST localhost:8000/api/v1/runs "${H[@]}" -H "Content-Type: application/json" \
  -d '{"objective": "What is the submission deadline?"}'
```

The finished run has the answer with `[S1]` in the text, and `citations` with the file, the page and the excerpt.

</details>

<details>
<summary><strong>Let an agent act, with your approval</strong></summary>

<br>

Needs `TOOLS_ENABLED` and a [tools file](docs/governance.md#tools-and-where-they-come-from).

```bash
curl -X POST localhost:8000/api/v1/runs "${H[@]}" -H "Content-Type: application/json" \
  -d '{"objective": "Add a note to contact c42: call back on Monday"}'

curl "localhost:8000/api/v1/approvals?status=pending" "${H[@]}"
curl -X POST localhost:8000/api/v1/approvals/<approval id>/approve "${H[@]}"
```

The run is `waiting` until then. The note is written by the last command and not before it, and the run goes on to its result.

</details>

<details>
<summary><strong>Use one agent, without a plan</strong></summary>

<br>

```bash
curl -X POST localhost:8000/api/v1/runs "${H[@]}" -H "Content-Type: application/json" \
  -d '{"objective": "Explain what a circuit breaker does in software.", "agent": "developer"}'
```

</details>

<details>
<summary><strong>See what a run did</strong></summary>

<br>

```bash
curl localhost:8000/api/v1/runs/<id>/trace "${H[@]}"
curl "localhost:8000/api/v1/usage?group_by=model" "${H[@]}"
curl localhost:8000/api/v1/audit "${H[@]}"
```

</details>

Every endpoint, with captured responses, is in the [API reference](docs/api-reference.md).

## Documentation

| To | Read |
|---|---|
| Run it | [Getting started](docs/getting-started.md), [Configuration](docs/configuration.md), [Deployment](docs/deployment.md) |
| Understand it | [Architecture](docs/architecture.md), [Agent system](docs/agent-system.md), [Orchestration](docs/orchestration.md), [Execution engine](docs/execution-engine.md) |
| Control it | [Governance](docs/governance.md), [Agent governance](docs/agent-governance.md), [Approvals and recovery](docs/execution-recovery.md), [Security](docs/security.md), [Providers](docs/providers.md) |
| Build on it | [API reference](docs/api-reference.md), [Knowledge and memory](docs/knowledge-memory.md), [Frontend](docs/frontend.md) |
| Follow it | [Changelog](CHANGELOG.md), [Roadmap](docs/roadmap.md), [Documentation policy](docs/DOCUMENTATION_MAINTENANCE.md) |

The [documentation index](docs/README.md) lists every page.

## Roadmap

| State | What |
|---|---|
| **Done** | Orchestration, knowledge, memory, tools, approvals, governed agents, runs that wait for a person and go on, security, observability, audio and image stages, the Control Center |
| **Planned** | A first release, documents as run input, streaming, PostgreSQL, more connectors |
| **Blocked** | Several backends, until PostgreSQL is in place |

The [roadmap](docs/roadmap.md) covers every area and says when each milestone counts as done. What already changed is in the [changelog](CHANGELOG.md).

## Contributing

Issues and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) has the set-up, the checks and what a change needs. Please open an issue before a large change. Contributions come in under the same [licence](LICENSE).

## Security

Do not report a vulnerability in a public issue. The repository has no private channel for reports yet, and [SECURITY.md](SECURITY.md) explains what to do until it has one. Protections and known gaps are in [Security](docs/security.md).

## License

The startIN Community Edition, which is the code in this repository, is released under the [MIT License](LICENSE). Copyright (c) 2026 Kauan Oliveira.

Dependencies, container images and models keep their own licences. Llama 3.1, which the Quickstart downloads, comes under Meta's.
