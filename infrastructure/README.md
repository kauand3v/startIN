# startIN — Infrastructure

> Docker Compose stacks for **startIN** (formerly KoreAI): a development stack
> for Phases 1–6 and a production stack for Phase 6.
>
> **Naming note:** the product name is **startIN**. Repository, container images
> (`ghcr.io/kauand3v/koreai-backend`, `ghcr.io/kauand3v/koreai-frontend`),
> package names and Compose service names keep the `koreai` identifiers.

## At a glance

| | |
|---|---|
| **What it is** | Docker Compose definitions, env examples, secret layout, smoke tests and CI wiring for startIN. |
| **Stacks** | `compose/docker-compose.yml` (development: backend, frontend, Qdrant, Redis, Postgres, optional Ollama) and `compose/docker-compose.prod.yml` (production: released images, secrets from files, Redis and Qdrant behind credentials). |
| **Prerequisites** | Docker Engine + Docker Compose v2. Production stack needs Compose **2.24+**. |
| **Phase 7** | Multimodal flags (`MULTIMODAL_ENABLED`, `VOICE_ENABLED`, `ATTACHMENTS_ENABLED`, `IMAGE_INPUT_ENABLED`) exist in the backend and are **off by default**. The production stack passes them from `production.env` (no example lines yet); the development stack does not pass them to the backend. See `docs/multimodal.md`. |
| **Maturity** | Same as the product: pre-alpha, Phase 1–6 scopes. No release tag has been pushed yet. |

## Table of contents

- [What is here](#what-is-here)
- [Run the development stack](#run-the-development-stack)
- [Optional features in development](#optional-features-in-development)
- [Shutdown behavior](#shutdown-behavior)
- [Production stack](#production-stack)
- [Smoke tests and CI](#smoke-tests-and-ci)
- [Security](#security)
- [Known limits / not here yet](#known-limits--not-here-yet)
- [Further documentation](#further-documentation)

## What is here

| Path | Purpose |
|---|---|
| `compose/docker-compose.yml` | Development: backend, frontend (Control Center), Qdrant, Redis, Postgres, optional Ollama profile. |
| `compose/.env.example` | Optional overrides for ports and backend settings. |
| `compose/docker-compose.prod.yml` | Production: released images, secrets from files, Redis and (with `--profile knowledge`) Qdrant behind credentials. See `docs/deployment.md`. |
| `compose/production.env.example` | Backend settings for the production stack. Copy to `production.env` (not committed). |
| `compose/secrets/` | Secret files for the production stack (only its README is committed). |
| `compose/smoke-test.sh`, `compose/prod-smoke-test.sh` | Smoke tests of the two stacks, run in CI. The production one follows the restore procedure of [docs/deployment.md](../docs/deployment.md#restoring). |
| `compose/wait-for-health.sh` | Waits, with a bound, until Docker reports a container's health (for example Redis `healthy`); used by the restore runbook and the production smoke test. |
| `compose/config/` | Mounted read-only at `/config` in the backend: put `tools.json` here (tools and connectors, Phase 4). |
| `compose/connectors.env.example` | Secrets of REST connectors. Copy to `connectors.env` (not committed). |
| `../backend/Dockerfile` | FastAPI image (`uvicorn app.main:app`, port 8000, non-root, healthcheck on `/health`, up to 10 s to finish open requests on shutdown). |
| `../frontend/Dockerfile` | Next.js standalone image (port 3000, non-root). |
| `../.github/workflows/ci.yml` | CI: backend lint + tests (with Qdrant and Redis services for integration tests), frontend lint/typecheck/test/build, compose validation, image builds, both smoke tests. |
| `../.github/workflows/release.yml` | Release: on a `vX.Y.Z` tag, runs CI and publishes both images to GHCR. |

## Run the development stack

From the repository root:

```bash
cp infrastructure/compose/.env.example infrastructure/compose/.env   # optional
docker compose -f infrastructure/compose/docker-compose.yml up -d --build
docker compose -f infrastructure/compose/docker-compose.yml ps
```

| Service | URL | Notes |
|---|---|---|
| `backend` | http://localhost:8000/health | FastAPI. Docs at `/docs`. |
| `frontend` | http://localhost:3000 | Control Center; server-side proxy calls backend at `API_URL=http://backend:8000`. |
| `qdrant` | http://localhost:6333 | Vector store for document chunks; used when `KNOWLEDGE_ENABLED=true`. |
| `redis` | `localhost:6379` (loopback only) | Cache for embeddings and (with `LLM_CACHE_TTL_SECONDS`) chat answers. No password, no disk persistence in dev. |
| `postgres` | `localhost:5432` | Present in the dev stack, **not used by the backend yet** (planned for multi-replica persistence). |

The backend keeps its SQLite file (documents registry, conversations, runs,
approval requests, API keys, audit, usage) in the `backend_data` volume at
`/data/koreai.db`.

## Optional features in development

### Ollama (local models)

```bash
docker compose -f infrastructure/compose/docker-compose.yml --profile ollama up -d
docker compose -f infrastructure/compose/docker-compose.yml exec ollama ollama pull llama3.1
```

Knowledge also needs an embedding model:

```bash
docker compose -f infrastructure/compose/docker-compose.yml exec ollama ollama pull nomic-embed-text
```

### Tools and connectors (Phase 4)

Off by default. To enable:

```bash
cp backend/tools.example.json infrastructure/compose/config/tools.json    # then edit
cp infrastructure/compose/connectors.env.example infrastructure/compose/connectors.env
# in infrastructure/compose/.env:
#   RUNS_API_ENABLED=true
#   RUNS_API_KEY=<32+ chars>
#   TOOLS_ENABLED=true
```

The tools file is mounted read-only at `/config/tools.json`. Secrets referenced
by connectors live in `connectors.env` (not committed).

### Slack

Needs the backend reachable from Slack over HTTPS (a tunnel in development).
Setup and manifest: `integrations/slack/README.md`.

### Feature flags and Phase 7

Set `MEMORY_ENABLED`, `KNOWLEDGE_ENABLED`, `TOOLS_ENABLED`, `METRICS_ENABLED`
and `SANDBOX_ENABLED` in `infrastructure/compose/.env` (dev) or
`production.env` (prod).

The development stack passes from `.env` only the variables listed in
`docker-compose.yml`. The Phase 7 flags and settings are not among them, and
neither are some limits
([the list](../docs/configuration.md#where-to-set-them)). To use one of them,
put it in `connectors.env`, which reaches the backend whole, or add it to
`docker-compose.yml`. The production stack passes all of `production.env`. For
Phase 7 detail see [docs/multimodal.md](../docs/multimodal.md).

## Shutdown behavior

`docker compose stop` gives the backend **40 s**: up to **10 s** for open HTTP
requests, then `SHUTDOWN_GRACE_SECONDS` (default **20 s**) for runs and document
ingestion in progress. Leftovers are cancelled and marked failed at next start
(resumable).

Stop the stack:

```bash
docker compose -f infrastructure/compose/docker-compose.yml down      # keep volumes
docker compose -f infrastructure/compose/docker-compose.yml down -v   # delete volumes
```

## Production stack

`compose/docker-compose.prod.yml` runs the released images on a server.

Requirements and defaults:

- Docker Compose **2.24+**.
- `ENVIRONMENT=production` and `AUTH_MODE=api_keys` are forced by the prod stack.
- Secrets come from files (`KOREAI_SECRETS_DIR`, one file per secret).
- Redis requires a password; Qdrant (with `--profile knowledge`) requires an API key.
- Backend and Control Center listen on `127.0.0.1` only — put a TLS-terminating reverse proxy in front.
- Images come from GHCR (`ghcr.io/kauand3v/koreai-backend:<version>`, `ghcr.io/kauand3v/koreai-frontend:<version>`).
- `--wait` returns once Docker reports every container healthy. The backend's healthcheck is `GET /ready` (which passes when `degraded` too); if Redis is reported unhealthy, `--wait` fails at once even though the backend runs. See [docs/deployment.md](../docs/deployment.md#troubleshooting).
- No Ollama in the prod stack: use a hosted provider or point `OLLAMA_BASE_URL` at your own server.
- Run **one backend replica per SQLite database**; multi-replica needs PostgreSQL persistence (planned).
- The sandbox (`sandbox.run_python`) needs Docker + gVisor on the host and is **not available inside the Compose backend container**.

The full runbook (release, first deploy, upgrade, rollback, backups, restore,
secret rotation, monitoring, scaling limits) is `docs/deployment.md`.

## Smoke tests and CI

- `compose/smoke-test.sh` — starts the development stack and checks health,
  readiness, authentication and role enforcement over HTTP.
- `compose/prod-smoke-test.sh` — starts the production stack and checks
  readiness, Redis/Qdrant credentials, backup and restore, operator CLI on the
  read-only filesystem, and graceful stop.
- Both run on every CI run (`.github/workflows/ci.yml`), together with backend
  lint/tests, frontend lint/typecheck/test/build, compose validation, and image
  builds.
- `release.yml` publishes versioned images with SBOM and provenance on a
  `vX.Y.Z` tag. No tag has been pushed yet.

## Security

- **Dev credentials are not for production.** The dev Compose file ships
  PostgreSQL credentials `koreai` / `koreai` and a password-less Redis. Never
  reuse them in production.
- **Never commit** `.env`, `connectors.env`, `config/tools.json`,
  `production.env`, or anything under `compose/secrets/` (only its README is
  committed).
- **Prod secrets are file-based.** Every secret can be read from
  `<NAME>_FILE` (Docker/Kubernetes secrets); setting both `<NAME>` and
  `<NAME>_FILE` is an error.
- **No implicit pulls.** The sandbox image is never pulled implicitly; make it
  available on the host beforehand.
- **TLS.** The prod stack binds to `127.0.0.1`; a reverse proxy is required for
  external exposure.
- **Control Center sessions.** The Control Center keeps the API key of whoever
  signs in inside an encrypted cookie. Set `SESSION_SECRET` (at least 32
  characters, `openssl rand -hex 32`) where Compose reads its variables: the
  shell or `infrastructure/compose/.env`. Without it, a restart signs everybody
  out. The production stack sends the cookie over HTTPS only, except to
  `localhost`; `SESSION_COOKIE_SECURE=false` changes that.

## Known limits / not here yet

- `prototypes/docker/` (Redis config, Grafana dashboard) belongs to the earlier
  prototypes and is not wired into these stacks.
- No Grafana dashboards or alert rules are shipped; Prometheus `/metrics` is
  exposed by the backend but scraping is the operator's task.
- Multiple backend replicas are not supported: run state, cancellation,
  recovery, circuit breakers and metrics live in one process. Postgres
  persistence is planned.
- No Kubernetes manifests or Helm charts. Every secret can be read from a file,
  which is compatible with Kubernetes secrets, but that is a separate effort.
- No CPU or memory sizing benchmarks have been published for either stack.
- Streaming (SSE/WebSocket) is not part of the current stacks; clients poll.
- Phase 7 multimodal flags exist in the backend, off by default. The
  development stack does not pass them from `.env`, and `production.env.example` has no
  lines for them yet.

## Further documentation

| Document | Contents |
|---|---|
| `../README.md` | Front page of startIN. |
| `../backend/README.md` | Backend reference: configuration, agents, knowledge, tools, security, Phase 6. |
| `../frontend/README.md` | Control Center scope, configuration, scripts. |
| `../docs/README.md` | Index of the documentation, with getting started, configuration and architecture. |
| `../docs/deployment.md` | Production runbook: release, deploy, upgrade, roll back, back up, restore, rotate secrets, monitor, scale. |
| `../docs/multimodal.md` | Phase 7 detail: consent, retention, error codes. |
| `../integrations/slack/README.md` | Slack app setup and security notes. |
| `../prototypes/README.md` | Earlier prototypes kept for reference. |
