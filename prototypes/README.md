# startIN — Prototypes

> Experimental code from before the Phase 1 consolidation.
> **Nothing here is imported by `backend/` or covered by CI.** It is kept for
> reference while the corresponding roadmap phases are implemented in the
> consolidated structure.

**Naming note:** the product name is **startIN**. Package names
(`koreai-backend`, `koreai-frontend`), container images
(`ghcr.io/kauand3v/koreai-*`) and the Slack app manifest keep the `koreai`
identifiers. This document does not rename them. The GitHub repository itself
is now `kauand3v/startIN` (renamed from `kauand3v/KoreAI`).

## At a glance

| | |
|---|---|
| **What it is** | Pre-consolidation experimental code: Python, Go and TypeScript prototypes plus early Docker/Redis files. |
| **Used by the product?** | **No.** `backend/` and `frontend/` do not import anything from here. |
| **Covered by CI?** | **No.** No tests run here; the consolidated suites live in `backend/tests/` and `frontend/`. |
| **Runnable?** | Some pieces are (e.g. the FastAPI proxy prototype), but most are not. See **Status** below. |
| **Why it is kept** | Reference while the corresponding roadmap phases are implemented in the consolidated structure. See `../README.md` → **Project structure** and **Roadmap**. |
| **Maturity** | Archived reference. **Do not deploy or ship any of this.** |

## Table of contents

- [What is here](#what-is-here)
- [Status of each prototype](#status-of-each-prototype)
- [What was removed from version control](#what-was-removed-from-version-control)
- [Safety notes](#safety-notes)
- [Known limits](#known-limits)
- [Further documentation](#further-documentation)

## What is here

| Path | Contents |
|---|---|
| `kore-ai/proxy/` | Early FastAPI proxy prototype. Health endpoint and request logging have been superseded by `backend/`. |
| `kore-ai/kore-ai/security/` | Tenant registry and Guardian policy validator (self-contained). Candidates for `backend/app/security/` in Phase 5. |
| `kore-ai/kore-ai/kore-ai/parser/` | `.kore` route-policy lexer/parser. The lexer has indentation errors and does not import. Kept for reference only. |
| `kore-ai/kore-ai/engine.py`, `interface/` | Import modules that do not exist (`kore_ai.*`, `engine.*`). Not runnable. |
| `kore-ai/**/*.go` | Go proxy, cache, circuit breaker and security middleware. Input for the optional Go gateway evaluation — see `../docs/go-gateway-evaluation.md`. |
| `kore-ai/tests/test.py` | Imports a missing `engine` package. Does not run. Superseded by `backend/tests/`. |
| `docker/` | Early Docker/Redis files, superseded by `infrastructure/`. `redis.conf` contains Compose YAML; `grafana-dashboard.json` is an editor error dump. |

## Status of each prototype

Where each prototype stands today, and where it is expected to go (per
`../README.md` → **Project structure** and **Roadmap**):

| Prototype | Runs? | Target in consolidated structure |
|---|---|---|
| `kore-ai/proxy/` | Yes; health + request logging superseded by `backend/`. | Tenant header check to be revisited with authentication (Phase 5). |
| `kore-ai/.../security/` | Self-contained; likely runs. | `backend/app/security/` (Phase 5). |
| `kore-ai/.../parser/` | **No** (indentation errors). | Not in the startIN roadmap; kept for reference. |
| `kore-ai/engine.py`, `interface/` | **No** (missing imports). | Not runnable; kept for reference. |
| `kore-ai/**/*.go` | Not exercised. | Input for the optional Go gateway evaluation (Phase 6) — see `../docs/go-gateway-evaluation.md`. |
| `kore-ai/tests/test.py` | **No** (missing `engine`). | Superseded by `backend/tests/`. |
| `docker/` | **No** (broken `redis.conf`, corrupted Grafana JSON). | Replaced by `infrastructure/`. |

The consolidated code does **not** depend on any of the above; the table is
informational. If a prototype is ever revived, it is ported into
`backend/`/`frontend/` and covered by the corresponding phase's tests and CI,
not kept here as a live dependency.

## What was removed from version control

- `node_modules/` directories.
- Compiled `.pyc` files.

Both had been committed historically. To run anything under `kore-ai/proxy/`
you would need to reinstall its dependencies (e.g. `npm install` in
`kore-ai/proxy/` or `pip install` from its requirements), but see
**Safety notes** first.

## Safety notes

- **Do not deploy anything from this directory.** No CI, no security review,
  no coverage guarantees.
- **Do not add new code here.** New work goes into `backend/` or `frontend/`
  under the same rules (tests, lint, CI, review).
- **Prototype secrets, if any, are not sanctioned.** Do not reuse credentials
  from these folders in any environment.
- **Go gateway prototype:** evaluated and not adopted for now. See
  `../docs/go-gateway-evaluation.md` for the decision and reasoning.
- **Grafana / Redis legacy files:** `docker/redis.conf` and
  `docker/grafana-dashboard.json` are broken. Do not use them. Use
  `infrastructure/compose/`.

## Known limits

- **No tests, no CI, no coverage.** The backend's suite (`backend/tests/`) and
  the frontend's (`frontend/`) are the only suites in the repository.
- **Some modules are broken or missing:** the `.kore` parser, the engine and
  the interface modules do not import as-is.
- **No guarantees** about API compatibility, security, or performance.
- **No release process.** These files are frozen; they do not receive patches
  or dependency updates.
- **Not referenced by the top-level README as a feature.** The root README
  mentions them only as pre-consolidation code (**Project structure**, the
  Phase 1 row of **Roadmap**, and the Go gateway prototype as Experimental).
- **Not wired into Compose.** `infrastructure/` does not build or run any
  prototype image.

## Further documentation

| Document | Contents |
|---|---|
| `../README.md` | Top-level startIN README — includes **Project structure**, which lists `prototypes/`, and **Roadmap**, which lists the phases. |
| `../docs/go-gateway-evaluation.md` | Evaluation of the Go gateway prototype and the decision not to adopt it for now. |
| `../backend/README.md` | Backend reference: configuration, agents, knowledge, tools, security, Phase 6. |
| `../frontend/README.md` | Control Center scope, configuration, scripts. |
| `../infrastructure/README.md` | Development and production Compose stacks. |
| `../docs/deployment.md` | Production runbook. |
