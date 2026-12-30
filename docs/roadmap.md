# Roadmap

What is done, what is being built and what may come. Last reviewed on **25 December 2026** against `main` at `f850de5` and pull request [#31](https://github.com/kauand3v/startIN/pull/31). Changes already made are in the [changelog](../CHANGELOG.md).

Planned items are intentions, not promises, and have no dates.

- [How to read the status](#how-to-read-the-status)
- [At a glance](#at-a-glance)
- [Agent runtime](#agent-runtime)
- [Governance](#governance)
- [Knowledge](#knowledge)
- [Backend](#backend)
- [Frontend](#frontend)
- [Integrations](#integrations)
- [Infrastructure](#infrastructure)
- [Security](#security)
- [Developer experience](#developer-experience)
- [Next milestones and when they count as done](#next-milestones-and-when-they-count-as-done)

## How to read the status

| Status | Means |
|---|---|
| **Completed** | On `main`, covered by automated tests that pass in CI, and its behaviour was checked. |
| **In progress** | Being written now, on a branch or a local copy. **Not on `main`, and not usable.** |
| **Planned** | Intended, not started. |
| **Blocked** | Cannot go on until the condition named in the table is met. |
| **Under investigation** | Not decided whether or how to do it. |

**Completed does not mean proven in production.** No deployment is documented. A note says when a part was only tested against simulated services.

## At a glance

| Phase | Theme | Status |
|---|---|---|
| 1 | Foundation: backend, model layer, Control Center, CI, containers | **Completed** |
| 2 | Agent runtime: planning, orchestration, Reviewer, Guardian, Browser agent | **Completed** |
| 3 | Knowledge and memory: documents, search, citations, conversations | **Completed** |
| 4 | Tools: registry, connectors, Slack, approvals | **Completed** |
| 5 | Security and observability: keys, roles, tenants, audit, traces, cost, sandbox | **Completed** |
| 6 | Enterprise infrastructure: routing, breakers, cache, backups, production stack | **Completed** |
| 7 | Multimodal: audio, images | **In progress**. 7.0 to 7.2b are completed and off by default. 7.3 has not started. |

## Agent runtime

| Item | Status | Notes |
|---|---|---|
| Planning, parallel execution, aggregation, review | **Completed** | |
| Time and token limits, retries, cancel | **Completed** | |
| Resume of failed and cancelled runs | **Completed** | Goes on from the [last saved call](execution-engine.md#resume) |
| Durable record of operations, so that a retry, a resume or a restart does not repeat an action | **Completed** | [At most once, not exactly once](execution-recovery.md#what-is-guaranteed). Tested by killing the real server process, with a simulated model and application |
| Runs that wait for a person and then go on | **Completed** | Also after a restart, with `MEMORY_ENABLED` |
| Automatic resume of runs that were working when the server crashed | **Under investigation** | A person resumes them today |
| Streaming of progress and results | **Planned** | Clients poll today |
| Custom agents through configuration | **Planned** | New agents need code today. The registry limits the built-in ones |
| JavaScript rendering in the Browser agent | **Planned** | Static pages only today |

## Governance

| Item | Status | Notes |
|---|---|---|
| Grants per agent, permissions per tenant, schemas, approval of writes | **Completed** | |
| Guardian on objectives, outputs, tool data and citations | **Completed** | |
| Mandatory approval in runs that involve images | **Completed** | |
| Registry of agents with owner, version, permissions, expiry and suspension | **Completed** | [Agent governance](agent-governance.md). Optional, a file read at startup |
| Revoking an open approval, and a second person for approvals | **Completed** | The second person is off by default, and cannot tell that a key and a Slack account are one person |
| Suspending an agent and settling actions in doubt in the Control Center | **Completed** | [Executions that wait](frontend.md#executions-that-wait) |
| Reviewer reads the text found in images | **Under investigation** | Design approved as optional, [step 4](multimodal-guardian-reviewer.md). Not started. |
| Approval by several people, or by amount | **Under investigation** | |
| Budgets that stop spending | **Planned** | Cost is recorded and not capped. Tokens per run can be capped. |

## Knowledge

| Item | Status | Notes |
|---|---|---|
| PDF ingestion, search, citations | **Completed** | Tested against a real Qdrant in CI |
| Conversations and persistent runs | **Completed** | |
| Documents as run input (phase 7.3) | **Planned** | Waits for the owner's go-ahead |
| OCR for scanned documents, more formats | **Planned** | OCR exists for image screening only |
| Retention rules for documents, conversations and runs | **Planned** | Only image attachments expire today |
| Graph retrieval, episodic memory | **Under investigation** | |

## Backend

| Item | Status | Notes |
|---|---|---|
| REST API with a published schema | **Completed** | The schema does not declare every error status |
| Four model providers, routes, fallback, breakers, cache | **Completed** | Tested against simulated responses, not live accounts |
| Audio transcription, image attachments, images as input | **Completed** | Off by default. Simulated providers only |
| Image screening with local OCR | **Completed** | Measured on synthetic images |
| PostgreSQL persistence | **Planned** | [Milestone](#more-than-one-backend) |
| Several backend replicas | **Blocked** | Needs PostgreSQL persistence and run coordination outside the process |
| Real-time voice | **Under investigation** | Excluded from phase 7 |

## Frontend

| Item | Status | Notes |
|---|---|---|
| Control Center: objectives, executions, approvals, documents, audit, use and cost | **Completed** | Browser tests run by hand with a simulated model. [What has been tested](frontend.md#what-has-been-tested) |
| Read-only workspace route (`GET /api/v1/workspace`) | **Completed** | |
| Browser tests in CI | **Planned** | `npm run e2e` runs by hand |
| Live updates without polling | **Planned** | Needs an event stream in the backend |
| History past the 100 latest runs | **Planned** | Needs paging in the backend |
| Voice input in the Control Center | **Under investigation** | The API can transcribe audio already |
| Removal of the simulated `/dashboard` from the code | **Planned** | A production build no longer serves it |

## Integrations

| Item | Status | Notes |
|---|---|---|
| Declared REST connectors | **Completed** | Generic. Tested end to end with a simulated application |
| Slack: mentions, tools, approval buttons | **Completed** | Tested with simulated calls, not a live workspace |
| Idempotency keys for REST connectors | **Completed** | [Declared per operation](execution-recovery.md#when-an-action-is-sent-again). Tested with a simulated application |
| Connectors for specific products, database tools | **Planned** | |
| Marketplace for tools and agents, third-party agents | **Under investigation** | |

## Infrastructure

| Item | Status | Notes |
|---|---|---|
| Development and production Compose stacks | **Completed** | Both started and tested in CI |
| Backup and restore | **Completed** | Exercised by the production smoke test |
| Release workflow | **Completed**, never run | It cannot be called proven before a first tag |
| First release | **Planned** | [Milestone](#first-release) |
| Dashboards, alert rules, trace export | **Planned** | Metrics are exposed today |
| Kubernetes manifests | **Under investigation** | |
| Separate API gateway | **Under investigation** | A prototype was [evaluated](go-gateway-evaluation.md) and not adopted |
| Performance and capacity measurements | **Planned** | None exist |

## Security

| Item | Status | Notes |
|---|---|---|
| Keys, roles, tenant isolation, audit, secrets from files | **Completed** | |
| gVisor sandbox for code | **Completed** | CI replaces Docker with a simulated process. Validate it on your host |
| Private channel to report vulnerabilities | **Completed** | GitHub's private vulnerability reporting. A repository setting, checked on 29 December 2026: it is on. No automated test covers it. [How to report](../SECURITY.md#private-vulnerability-reporting) |
| Rate limiting of requests | **Planned** | Work in progress is limited, requests per second are not |
| User accounts, single sign-on, custom roles, keys over HTTP | **Planned** | |
| Protection against DNS rebinding | **Planned** | |
| External security review | **Planned** | |

## Developer experience

| Item | Status | Notes |
|---|---|---|
| CI on every pull request | **Completed** | Lint, format, tests, builds and both stacks |
| Test that checks the documentation | **Completed** | Links, the README's CI badge and flag tree, the restore procedure |
| Second documentation check in CI | **Planned** | `scripts/docs/check.py` compares the API reference and the settings with the code. It runs by hand today |
| Documentation set, changelog, contribution guide | **Completed** | |
| Licence | **Completed** | [MIT](../LICENSE), for the Community Edition |
| Backend type check in CI | **Planned** | mypy reports 43 errors in 14 files with default settings |
| One `.env` file that works for every setting | **Planned** | [Part of it is ignored today](configuration.md#where-to-set-them) without `--env-file` |
| Clean-up of `prototypes/` | **Planned** | Issue [#2](https://github.com/kauand3v/startIN/issues/2) describes the old code |

## Next milestones and when they count as done

A milestone is complete when **every** line is true, on `main`, with the evidence in CI or written down.

### A Control Center ready for other people

- `npm run e2e` runs in CI on every pull request.
- Its image runs in the production stack, and somebody went through the main pages over HTTPS, with `SESSION_SECRET` set and the model they mean to use.
- The images and CI use a Node.js version that still gets updates.
- Images in objectives and the shared-key sign-in have browser tests.
- It was tried in Firefox and Safari, and with a screen reader.

### First release

- `LICENSE` exists with the MIT text and the confirmed copyright holder, and the package metadata agrees with it.
- A private channel for vulnerability reports is open.
- A tag ran `release.yml` to the end, and both images can be pulled by the documented audience.
- The production stack was started from the **published** images by following [Deployment](deployment.md), on a clean server.
- At least one run per provider was made with a real account, and the result is written down.
- The changelog section carries the version and the date.

### Documents as run input (phase 7.3)

- The owner has approved the scope.
- Limits, consent and retention are at least as strict as for images.
- Text extracted from a document passes the Guardian before a model reads it.
- Off by default, with tests for each refusal.

### More than one backend

- PostgreSQL holds everything SQLite holds, with a documented migration.
- Two backends on one database do not mark each other's runs as interrupted, and share limits and cancellation.
- Stopping one of them during a run loses no completed work.
- The one-process warnings in [Architecture](architecture.md#boundaries) and [Deployment](deployment.md#scaling) are gone.
