# startIN frontend audit

State of `main` at `81bb73d` (December 23, 2026), read before the Control Center
was built. Every statement comes from the code. What was built afterwards is in
[STARTIN_FRONTEND_IMPLEMENTATION.md](STARTIN_FRONTEND_IMPLEMENTATION.md).

## Current architecture

| Part | What it is |
|---|---|
| Backend | One FastAPI process (`backend/app`). Runs execute as asyncio tasks in that process. There is no worker process and no queue. |
| Storage | SQLite for API keys, audit events, runs, conversations, documents, approvals and usage. Qdrant for document vectors. Redis or memory for the answer cache. PostgreSQL is in the Compose file, but the backend does not use it. |
| Frontend | Next.js 14.2 (App Router), React 18, Tailwind 3, Vitest. One functional page. |
| Traffic | Browser to the Next.js server, and from there to the backend. The backend sends no CORS headers. |
| Delivery | Docker Compose for development and production, GitHub Actions for lint, types, tests, builds and smoke tests. |

Every product API is behind a flag that is off by default (`RUNS_API_ENABLED`, then
`MEMORY_ENABLED`, `KNOWLEDGE_ENABLED`, `TOOLS_ENABLED`, `MULTIMODAL_ENABLED` and the
flags below it). A feature that is off has no routes, so it answers `404`.

## Existing frontend components

| Path | State |
|---|---|
| `/` (`features/status`) | Functional. Polls the backend's health through `/api/health`. |
| `/api/health` | Functional server-side proxy. |
| `/dashboard` | A prototype with simulated telemetry and a policy form that saves nowhere. |
| `lib/api/health.ts`, `lib/config.ts` | Functional, tested, reused. |

There was no sign-in, no API client, no navigation and no design system.

## Backend endpoint inventory

Permissions come from `app/security/rbac.py`: `viewer` ⊂ `member` ⊂ `approver` ⊂ `admin`.

| Endpoint | Permission | Flag |
|---|---|---|
| `GET /health`, `GET /ready` | none | always on |
| `GET /metrics` | separate token | `METRICS_ENABLED` |
| `POST /api/v1/runs` | `runs:write` | `RUNS_API_ENABLED` |
| `GET /api/v1/runs`, `/{id}`, `/{id}/trace` | `runs:read` | `RUNS_API_ENABLED` |
| `POST /api/v1/runs/{id}/cancel`, `/resume` | `runs:write` | `RUNS_API_ENABLED` |
| `GET /api/v1/audit` | `audit:read` | `RUNS_API_ENABLED` |
| `GET /api/v1/usage` | `usage:read` | `RUNS_API_ENABLED` |
| `GET /api/v1/tools` | `tools:read` | `TOOLS_ENABLED` |
| `GET /api/v1/approvals`, `/{id}` | `tools:read` | `TOOLS_ENABLED` |
| `POST /api/v1/approvals/{id}/approve`, `/reject` | `approvals:decide` | `TOOLS_ENABLED` |
| `GET`, `POST /api/v1/conversations`; `GET`, `DELETE /{id}` | `conversations:*` | `MEMORY_ENABLED` |
| `GET`, `POST /api/v1/knowledge/documents`; `GET`, `DELETE /{id}` | `documents:*` | `KNOWLEDGE_ENABLED` |
| `POST /api/v1/knowledge/search` | `documents:read` | `KNOWLEDGE_ENABLED` |
| `GET`, `POST /api/v1/attachments`; `GET`, `DELETE /{id}`; `GET /{id}/content` | `attachments:*` | `ATTACHMENTS_ENABLED` |
| `GET /api/v1/vision/notice`; `POST`, `DELETE /consent` | `attachments:read`, `runs:write` | `IMAGE_INPUT_ENABLED` |
| `/api/v1/audio/*` (notice, consent, usage, transcriptions) | several | `VOICE_ENABLED` |
| `POST /slack/events`, `/slack/interactions` | Slack signature | Slack settings |

## Available data models

- **Run**: objective, status (`planning`, `running`, `reviewing`, `completed`, `failed`,
  `cancelled`), plan, tasks, output, error, review verdict, Guardian findings, citations,
  approval ids, token usage, cost, `resumed_from`.
- **Task**: agent, instruction, `depends_on`, status (`pending`, `running`, `succeeded`,
  `failed`, `skipped`), output, model, attempts, retry errors, tool calls, timings.
- **Trace span**: `run`, `plan`, `images`, `task`, `llm.chat`, `tool.call`,
  `retrieval.search`, `review`, with parent, times, status and attributes. No prompts or outputs.
- **Approval**: tool, arguments, agent, run, task, status (`pending`, `approved`,
  `rejected`, `expired`, `executed`, `failed`), expiry, decision, result.
- **Audit event**, **usage summary**, **document**, **conversation** with messages and
  citations, **attachment** with its screening result.

## Authentication mechanisms

- `AUTH_MODE=api_keys`: each key belongs to one tenant and has one role. Keys are created on
  the command line only.
- `AUTH_MODE=shared_key`: one key for everyone, the caller names the tenant in
  `X-Tenant-ID`. Refused in production.
- The backend has no user accounts, passwords, browser sessions or cookies.

## Available real-time events

None. There is no SSE and no WebSocket. A run in progress is held in memory, so
`GET /runs/{id}` and `/{id}/trace` always return its current state. Polling both gives every
step the runtime records, with the server's own times.

## Existing integration capabilities

- **Models**: OpenAI, Anthropic, Google and Ollama, with a model chain per agent, fallback and
  circuit breakers. Set with environment variables. There is no connection test.
- **REST connectors**: declared in the tools file.
- **Slack**: mentions, tools and approval buttons.
- **Sandbox**: a Python tool in a gVisor container.

## Missing endpoints

| Gap | Consequence | Decision |
|---|---|---|
| Nothing tells a client its role, tenant, enabled features or limits | The UI could only find out by being refused | Add `GET /api/v1/workspace` (read-only) |
| Nothing lists the agents or their models | No agent directory | Same endpoint |
| Nothing says which providers are configured or answering | No provider screen | Same endpoint, from the circuit breakers |
| No model choice per run | The composer cannot offer one | Show the chain, do not offer a choice |
| No plan editing before execution | Plans can only be read | Left out |
| No time estimate | None can be shown | Shown as not available |
| No file artifacts from runs | Nothing to download from the server | Export the run's own text and JSON |
| No resource usage outside `/metrics` | Not available to a tenant key | Shown as not available |

## Frontend implementation plan

1. Upgrade the stack: Next.js 14.2 has published critical advisories that are only fixed in
   later versions, and this app starts to hold credentials.
2. Session: exchange the API key for an encrypted, `HttpOnly` cookie. The Next.js server adds
   the key to backend calls, from a list of allowed routes.
3. Typed client with Zod validation, TanStack Query for server state, Zustand for interface state.
4. Design system from the reference image, then the shell, the Command Center and the pages.
5. Tests against the real backend with a scripted model server.

## Security concerns

1. **Next.js 14.2.35, Zod 3 and Vitest 2 have open advisories**, several critical. Fixed by the upgrade.
2. **An API key in the browser** would be readable by any injected script. It must stay on the server.
3. **Cookies bring CSRF.** The backend is immune because it uses headers. The proxy is not, so it needs its own check.
4. **Model output is untrusted.** Rendering its Markdown must not allow HTML, and must not load remote images, which could leak data through their address.
5. **Resuming a run can repeat an action that already happened**, because failed tasks start over. This is a backend problem, being fixed in separate work. The interface must warn before a resume.
6. **Approving runs the tool at once.** The button must not fire twice. The backend already decides each request once.

## Technical debt

- `/dashboard` shows simulated data in a production build.
- Listing runs reads every run's full record, and there is no paging past 100.
- The runs list has no task counts, so agent history needs one request per run.
- CI and the images use Node.js 20, which no longer receives updates.

## Testing strategy

- **Backend**: pytest for the new endpoint: roles, tenants, no secrets in the answer.
- **Frontend unit and component**: Vitest and Testing Library for the pure logic (activity,
  graph, agent state), the client, the session and proxy, and the approval controls.
- **End to end**: Playwright against the real backend process with a scripted model server and
  a scripted CRM. Nothing in the application itself is mocked.
