# startIN documentation audit

What the repository's documentation covered, what it got wrong and what was missing, before this documentation work. The result of the work is in [STARTIN_DOCUMENTATION_REPORT.md](STARTIN_DOCUMENTATION_REPORT.md).

| | |
|---|---|
| **Date** | 23 December 2026 |
| **Baseline** | `main` at `81bb73d` (merge of PR #27), 387 tracked files |
| **Method** | Reading the source of `backend/app`, `frontend/src`, `infrastructure/`, `.github/workflows/`, `integrations/` and every Markdown file; Git and pull request history; the OpenAPI schema generated with every feature flag on; a live backend driven over HTTP with a fake model provider and a fake CRM; the test suites |
| **Rule applied** | The code, the tests and observed behaviour decide. A document, a docstring or a pull request description alone is not evidence. |

## Summary

The documentation was **accurate in most places but badly distributed**. A single 1,652-line `README.md` carried the product pitch, architecture, API reference, configuration, security model, test status, deployment and roadmap. The deep references that existed (`docs/multimodal.md`, `docs/deployment.md`) are good. Everything between them, such as how orchestration works or how governance decides, had no page of its own.

- **18 of the 20 files** in the requested structure did not exist. Only `README.md` and `docs/deployment.md` did.
- **13 statements** were wrong or out of date. Two of them describe safety behaviour more favourably than the code supports.
- **No** changelog, contribution guide, security policy, Portuguese README, badge register or maintenance policy existed.
- **No licence** is published, although the package metadata says MIT.

## Evidence gathered

| Check | Result on `81bb73d` |
|---|---|
| Backend tests, Python 3.13, with live Qdrant 1.20.4 and Redis | 1,741 passed. Without the two services, 1,738 passed and 3 skipped. |
| Backend lint and format (`ruff check`, `ruff format --check`) | Clean, 274 files |
| Frontend tests, type check, lint | 26 of 26 passed, clean, clean |
| GitHub Actions CI on `main` | Passing on `81bb73d` |
| OpenAPI schema, every flag on | 40 operations on 31 paths, matching the endpoint table in the old README |
| Type check of the backend (mypy, default settings; not part of CI) | 56 errors in 17 files |
| Releases, version tags, published images | None. `release.yml` has never run. |
| Repository settings | Public; no licence detected; private vulnerability reporting disabled; no topics |

Not verified: calls to real model providers, Slack or speech-to-text; the gVisor sandbox on a prepared host; Compose stacks (CI covers them, they were not started for this audit).

## Coverage

**Good** means accurate and complete enough to work from. **Partial** means present but incomplete, misplaced or partly wrong. **Missing** means no document.

| Subject | Before | Where it was | Finding |
|---|---|---|---|
| README | Partial | `README.md` | Complete but 1,652 lines long. No visual identity, no licence statement, no contribution or security section. |
| Portuguese README | Missing | | |
| Documentation index | Missing | | `docs/` had five files and no entry point. |
| Getting started | Partial | `README.md` | Correct commands, buried after 1,050 lines. |
| Backend architecture | Good | `README.md`, `backend/README.md` | Duplicated in both files. |
| Frontend architecture | Good | `frontend/README.md` | Correctly says that the Control Center shows backend health only. |
| API endpoints | Good | `README.md` | Endpoint table matches the schema. Response examples predate four run fields. |
| Agent runtime and roles | Partial | `README.md` | Role table only. Nothing on the agent contract, what each agent receives, or how results pass between agents. |
| Orchestration and execution lifecycle | Partial | `README.md`, `backend/README.md` | Good diagrams. Two inaccuracies about concurrency and repeated actions (below). |
| Governance and approvals | Partial | `README.md`, `docs/multimodal.md` | Good flow diagram, no page of its own. |
| Knowledge and memory | Good | `README.md`, `backend/README.md` | |
| Model providers | Partial | `README.md`, `backend/README.md` | No capability matrix, no error-to-fallback table. |
| Integrations | Good | `integrations/slack/README.md`, `README.md` | |
| Database | Good | `README.md` | Storage map matches the tables the code creates. |
| Configuration | Partial | `README.md`, `backend/README.md`, `docs/multimodal.md`, `.env.example` | Four lists of the same variables. Six multimodal variables were missing from the README's complete reference. |
| Testing | Partial | `README.md` | The "current verified status" table was stale. |
| Deployment | Good | `docs/deployment.md` | Its restore section is checked against the smoke test by `test_docs.py`. |
| Security | Partial | `README.md` | Thorough on controls. No way to report a vulnerability. |
| Limitations | Partial | `README.md` | One safety limitation missing (resume, below). |
| Changelog | Missing | | |
| Contributing | Missing | | A short section existed until commit `4b4c59c` (15 December 2026) removed it. |
| Security policy | Missing | | |
| Roadmap | Partial | `README.md` | By phase only, without acceptance criteria. |
| Badges | Partial | `README.md` | CI badge correct. Status, version and Python badges were hand-written. No register of sources. |
| Maintenance policy | Missing | | |

## Statements that were wrong or out of date

| # | Where | What it said | What the code does |
|---|---|---|---|
| 1 | `README.md`, execution controls | `MAX_PARALLEL_AGENTS` limits "concurrent tasks within a run" | One semaphore is shared by **every run in the process** (`Orchestrator._semaphore`). Five parallel slots serve all tenants together. |
| 2 | `README.md`, `backend/README.md` | A task is never retried after a tool call, "so an action is never repeated" | True for automatic retries. **Not for resume:** `Run.resume_from` starts every task that did not succeed from the beginning, including one that had already executed a tool. A resumed run can repeat an action. |
| 3 | `README.md`, current verified status | CI and 1,466 tests at `c90676e` | `main` is six pull requests further on, with 1,741 tests. |
| 4 | `backend/README.md`, Slack limits | "per-agent permissions only (no per-tenant tool grants yet)" | Tenant permissions narrow agents, tools and modalities (`app/security/tenants.py`, PR #12). |
| 5 | `backend/README.md`, knowledge | "Every request names a tenant in `X-Tenant-ID`" | Only with `AUTH_MODE=shared_key`. With `api_keys` the tenant comes from the key. |
| 6 | `infrastructure/README.md`, feature flags | `MEMORY_ENABLED`, `KNOWLEDGE_ENABLED`, `METRICS_ENABLED` and `SANDBOX_ENABLED` are "not wired into these Compose files by default" | The development stack passes all four. Only the four multimodal flags are missing. |
| 7 | `README.md`, run response example | Fields of an earlier version | The run also returns `attachments`, `conversation_has_image_history`, `planning_usage` and `review_usage`. |
| 8 | `README.md`, project structure | Three files in `docs/` | There were five. `ocr-benchmark.md` and `multimodal-guardian-reviewer.md` were left out, and the second was also absent from the list of further documentation. |
| 9 | `backend/README.md`, `infrastructure/README.md`, `frontend/README.md` | | Each ends with a stray code fence that opens an empty code block. |
| 10 | `backend/pyproject.toml` | `license = { text = "MIT" }` | No `LICENSE` file exists or ever existed in the history. The README linked one until `4b4c59c`. |
| 11 | `app/tools/registry.py`, docstring | "tenant-level permissions are not implemented" | They are (see 4). Code comment, not changed here. |
| 12 | Runbook, workflow and Compose comments | Example version `0.6.0` | The code is version `0.1.0` and no version has been released. The examples are harmless, but they read like a release. |
| 13 | `README.md`, `backend/README.md` | Settings can be put in a `.env` file next to the backend | Only the settings of `app/core/config.py` are read from it. `DEFAULT_MODEL`, provider keys, orchestration limits and every other setting in the file are ignored without a message, unless Uvicorn gets `--env-file .env`. Reproduced both ways. |

## Gaps in the product that the documentation has to state

These are not documentation defects. They are behaviours a reader needs to know, and they are now written down.

- **Resuming can repeat an action** (item 2). A fix is being built and is not merged.
- **A run never pauses for approval.** It finishes with the action pending. Approving executes the stored call and does not continue the run.
- **The OpenAPI schema is incomplete about errors.** Outside the media routes, operations declare only their success status and `422`, although they also answer `401`, `403`, `404`, `409`, `413`, `415`, `429` and `503`. A generated client will not know about them.
- **`/docs` and `/openapi.json` are always public**, also with `ENVIRONMENT=production`. They describe the API and expose no data.
- **The development Compose stack does not pass the multimodal settings** from its `.env` to the backend. They have to go in `connectors.env`.
- **A `.env` file is read only in part** (item 13).
- **There is no private channel to report a vulnerability** until the owner turns on GitHub's private reporting.
- **The product is still called KoreAI in the code**, the prompts, the Slack manifest and the names of packages, images and metrics.

## Existing files and what happens to them

| File | Decision |
|---|---|
| `README.md` | Rewritten as a front page. Its reference content moves to `docs/`, corrected. |
| `docs/deployment.md`, `docs/multimodal.md` | Kept as they are. They are accurate and other files link to their sections. |
| `docs/ocr-benchmark.md`, `docs/multimodal-guardian-reviewer.md`, `docs/go-gateway-evaluation.md` | Kept. They are records of decisions and measurements. |
| `backend/README.md`, `infrastructure/README.md` | Kept as local references. The wrong statements above are corrected. |
| `frontend/README.md` | Not touched: the interface work in progress owns it. |
| `integrations/slack/README.md`, `prototypes/README.md` and the READMEs under `infrastructure/compose/` and `backend/benchmarks/` | Kept as they are. |

`backend/tests/test_docs.py` checks relative links, anchors, the CI badge, the feature-flag tree in the README and the restore runbook on every CI run. The new structure keeps it passing.
