# Changelog

Notable changes to startIN. Each entry links to the pull request that made it.

**No version has been released.** There is no tag, no GitHub release and no published container image. The code reports version `0.1.0` and its status is pre-alpha, so everything below is **Unreleased**. The first tag will turn this section into a version.

The categories are Added, Changed, Fixed, Security, Performance, Documentation and Removed. How this file is maintained is described in the [documentation policy](docs/DOCUMENTATION_MAINTENANCE.md#changelog). What comes next is in the [roadmap](docs/roadmap.md).

## Unreleased

Version in the code: `0.1.0`, pre-alpha. December 2026.

### Added

**Agent runtime**

- Planner, dependency-ordered execution in parallel, checked run and task states, result aggregation and the Reviewer, with the Researcher, Analyst, Developer and Creative agents. ([#7])
- Guardian, a rule-based checker of objectives and outputs, and the Browser agent for allowed domains. ([#8])
- Runs over HTTP: start, list and read. Off by default. ([#8])
- Cancel a run, resume a failed or cancelled one, and retry tasks after a provider outage. ([#12])
- Time limit and token budget per run, and a limit of runs in flight per tenant. ([#11])
- Runs wait for a person and go on by themselves after the decision, also when the backend was restarted in between. New status `waiting`, for runs and tasks. ([#30])
- A durable record of every action, written before it is sent, with an API to read it and to settle an action whose outcome nobody can tell. ([#30])
- `Idempotency-Key` on `POST /api/v1/runs`, so that sending a request again does not start a second run. ([#30])

**Knowledge and memory**

- PDF ingestion, passage search in Qdrant and page-level citations that stay consistent across agents. ([#9])
- Conversations, and runs that survive a restart. ([#9])

**Governance and tools**

- Tool registry, per-agent grants, JSON Schema validation, REST connectors declared in a file, and native tool calling. ([#10])
- Human approval of write actions, with single execution, expiry and an API. ([#10])
- Slack: mentions start runs, agents read and post in allowed channels, and buttons decide approvals. ([#10])
- Four roles, a permission on every route, and a file of agents and tools allowed per tenant. ([#12])
- Optional registry of agents: owner, version, environments, expiry, data scope, highest risk and limits on arguments. Agents can be suspended and reinstated at once, with or without it. ([#30])
- Open approvals can be revoked, and whoever asked for a run can be kept from approving what it asks for. ([#30])
- REST operations can declare that their service recognises idempotency keys. Only those may be sent again. ([#30])

**Model providers**

- Provider-neutral model layer with Ollama and OpenAI. ([#5])
- Anthropic and Google Gemini, a model chain per agent, and a circuit breaker per model. ([#13])

**Multimodal**, off by default

- Shared foundation: media validation, temporary storage, consent records and usage. ([#16])
- Audio upload and transcription. ([#17])
- Image attachments, with sanitisation, retention and deletion. ([#18])
- Images as input to agents, with a processing notice and consent. ([#19])

**Observability and operations**

- Audit log, run traces and Prometheus metrics. ([#11])
- Token and cost ledger, priced from configuration. ([#12])
- Usage and cost by agent, and a metric of actions in doubt. ([#30])
- Readiness endpoint, graceful drain on shutdown and online SQLite backups. ([#13])
- Production Compose stack, release workflow for versioned images with SBOM and provenance, and an operations runbook. The workflow has not been run yet. ([#13])
- `wait-for-health.sh`, which waits for a container with a bound. ([#24])

**Interface**

- Control Center with the health of the backend, through a server-side proxy. ([#5])
- Control Center to work in: write objectives, follow the agents, decide approvals, search documents, read the history, the audit log, use and cost. Sign-in with an API key, kept in an encrypted cookie. ([#29])
- In the Control Center: what an execution waits for, a place to say what became of an action in doubt, and reinstating a suspended agent. ([#31])
- `available` for each agent in `GET /api/v1/workspace`, which now also lists suspended agents. ([#31])
- `GET /api/v1/workspace`, which tells a client its role, the features, the limits, the agents and the providers. ([#29])

**Developer experience**

- FastAPI backend package, CI for backend, frontend and containers, Dockerfiles and the development stack. ([#5])
- End-to-end tests against a real server process, and a smoke test of the stack. ([#12])
- A test that checks links and other facts in the documentation. ([#24])
- Benchmark of two OCR engines. ([#26])

### Changed

- **Approving continues the run.** It used to execute the action only, and the run had already ended without it. ([#30])
- Resuming a run goes on from the last tool call that was saved, instead of starting unfinished tasks from the beginning. A run can be resumed once. ([#30])
- An action whose outcome nobody can tell is `unknown` and waits for a person. It used to be reported as `failed`. ([#30])
- A task that has called tools can be retried after a provider outage. It goes on from the last call. ([#30])
- The project is now called **startIN**. Code identifiers keep the first name, `koreai`. (`eb37812`, 21 December)
- The earlier prototypes moved to `prototypes/`. The product does not use them. ([#5])
- In runs that involve images, writes, sensitive reads and unclassified tools always wait for approval, whatever the tools file says. ([#25])
- The image processing notice changed twice and has to be accepted again. ([#25], [#27])

### Fixed

- Resuming a run could send again an action that an unfinished task had already sent. ([#30])
- A crash lost the results of the tasks that had finished during the run. ([#30])
- Gemini: function call ids are returned as the API expects, and malformed metadata leads to fallback instead of an error. ([#14])
- The Redis cache could wait twice as long as its limit. ([#14])
- Images of deleted conversations stayed on disk when attachments were turned off. They are now removed at startup and every hour. ([#20], [#23])
- Expired images were not purged while attachments were turned off. ([#23])
- The production smoke test, and later the restore procedure, no longer fail while Redis is still marked unhealthy. ([#21], [#24])

### Security

- An approved call is checked again right before it is sent, also against the agent's suspension and expiry, the key that asked for the run, and changes of the tool's configuration since the request. ([#30])
- Credentials that a model provider or a crash repeats in its error text are removed before the error is stored with the run and shown. ([#31])
- With `TOOL_APPROVAL_SECOND_PERSON`, a request that does not say who asked for it can be rejected or revoked, and no longer approved. That concerns requests made before [#30]. ([#31])
- API keys bound to one tenant, stored as hashes, with expiry and revocation. The shared development key is refused in production. ([#11])
- Runs, documents, conversations, approvals and audit events are isolated per tenant. ([#11])
- Secrets can be read from files, and are redacted from logs. ([#11])
- Code written by agents runs only in a gVisor container without network. ([#11])
- Connectors and the Browser agent reach public addresses only, unless a connector is explicitly allowed otherwise. ([#8], [#10])
- Approvals say whether images were involved, and the review says that it did not see them. ([#25])
- The text in images is read locally and checked for credentials and blocked patterns before a model gets the image. This cannot be turned off in production. ([#27])
- Vulnerabilities can be reported privately, through GitHub. [How to report](SECURITY.md#private-vulnerability-reporting). (Repository setting, confirmed on 29 December, [#32])

### Performance

- Optional cache, in Redis or in memory, for embeddings and complete answers, separated by tenant. ([#13])

No performance figures of the platform have been published. The evaluation of the Go gateway prototype and the OCR benchmark have their own measurements: [gateway](docs/go-gateway-evaluation.md), [OCR](docs/ocr-benchmark.md).

### Documentation

- Pages on [agent governance](docs/agent-governance.md) and on [execution, approvals and recovery](docs/execution-recovery.md), with what is guaranteed and what is not. ([#30])
- README rewritten for startIN. ([#15])
- Design decision on images, the Guardian and the Reviewer. ([#22])
- Documentation aligned with the code of Phases 1 to 7.2b. ([#24])
- [MIT License](LICENSE) for the Community Edition. ([#28])
- A documentation set in `docs/`, a Portuguese README, this changelog, the roadmap, contribution and security guides, a register of badges and a maintenance policy. Statements that did not match the code were corrected. They are listed in the [audit](STARTIN_DOCUMENTATION_AUDIT.md). ([#28])
- Ten screenshots and ten recordings of the running application, with the scripts that make them. ([#29])

### Removed

- The contributing and licence sections of the README. (`4b4c59c`, 15 December)
- The simulated `/dashboard` from production builds. It opens only in development. ([#29])

### Before you upgrade a running copy

Relevant if you deployed `main` during December:

- API keys created before roles existed are `admin`. Replace them with narrower ones. ([#12])
- Callers must accept the current image notice again. Until then, runs with images answer `428`. ([#27])
- A connector's `GET` without `read_risk` waits for approval in runs that involve images. ([#25])
- The Control Center asks everybody to sign in with an API key and needs `RUNS_API_ENABLED=true`. Set `SESSION_SECRET`, or a restart signs everybody out. The production stack sends its cookie over HTTPS only. ([#29])
- The backend image is larger, and image screening needs about 1.5 GB more memory when image input is on. ([#27])
- **Breaking:** clients that poll a run have to handle the status `waiting`. A run no longer finishes while an approval is open, and goes on by itself after the decision. Do not start a second run for the next step. [What changes for a client](docs/execution-recovery.md#what-changes-for-a-client-of-the-api). ([#30])
- **Breaking:** new values in answers: `waiting` for runs and tasks, `unknown` for tool calls, `revoked` for approvals. ([#30])
- Let the runs in progress finish first. One that the upgrade interrupts, or that ended badly before it, can be resumed only when none of its tasks may have changed something. ([#30])
- To go back to an earlier version, restore the backup from before the upgrade. Earlier code cannot read waiting runs or revoked approvals, and it ignores suspended agents. [Going back](docs/execution-recovery.md#going-back-to-an-earlier-version). ([#30])
- The Control Center and the backend have to be of the same version. ([#29])

## Earlier prototypes

From June to December 2026 the repository held Python, Go and TypeScript prototypes under the name KoreAI. They were never released. They are kept in [`prototypes/`](prototypes/README.md), and the consolidated code starts with [#5].

[#5]: https://github.com/kauand3v/startIN/pull/5
[#7]: https://github.com/kauand3v/startIN/pull/7
[#8]: https://github.com/kauand3v/startIN/pull/8
[#9]: https://github.com/kauand3v/startIN/pull/9
[#10]: https://github.com/kauand3v/startIN/pull/10
[#11]: https://github.com/kauand3v/startIN/pull/11
[#12]: https://github.com/kauand3v/startIN/pull/12
[#13]: https://github.com/kauand3v/startIN/pull/13
[#14]: https://github.com/kauand3v/startIN/pull/14
[#15]: https://github.com/kauand3v/startIN/pull/15
[#16]: https://github.com/kauand3v/startIN/pull/16
[#17]: https://github.com/kauand3v/startIN/pull/17
[#18]: https://github.com/kauand3v/startIN/pull/18
[#19]: https://github.com/kauand3v/startIN/pull/19
[#20]: https://github.com/kauand3v/startIN/pull/20
[#21]: https://github.com/kauand3v/startIN/pull/21
[#22]: https://github.com/kauand3v/startIN/pull/22
[#23]: https://github.com/kauand3v/startIN/pull/23
[#24]: https://github.com/kauand3v/startIN/pull/24
[#25]: https://github.com/kauand3v/startIN/pull/25
[#26]: https://github.com/kauand3v/startIN/pull/26
[#27]: https://github.com/kauand3v/startIN/pull/27
[#28]: https://github.com/kauand3v/startIN/pull/28
[#29]: https://github.com/kauand3v/startIN/pull/29
[#30]: https://github.com/kauand3v/startIN/pull/30
[#31]: https://github.com/kauand3v/startIN/pull/31
[#32]: https://github.com/kauand3v/startIN/pull/32
