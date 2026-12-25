# startIN API mapping

Which backend route is behind each screen and control of the Control Center.
Checked against the code of `main` at `f850de5` plus pull request
[#31](https://github.com/kauand3v/startIN/pull/31).

## The path of a call

```
browser ── /api/backend/<path> ──► Next.js server ── /api/v1/<path> ──► FastAPI backend
           encrypted cookie         allowed routes       Authorization: Bearer <key>
           X-StartIN-Request: 1     same-origin check    X-Tenant-ID (shared key only)
```

- The browser never sees the API key after signing in, and never calls the backend itself.
- The server forwards only the routes in `frontend/src/server/backend.ts`. Any other path gets a
  `404` with the code `route_not_offered`.
- **The backend decides every permission.** The interface reads the same permissions from
  `GET /workspace` only to explain what a role may not do.
- Every answer is checked against a Zod schema (`frontend/src/lib/api/schemas.ts`). An answer the
  interface does not understand is an error on the screen, never a guess.

## Routes of the Next.js server

| Route | What it does | Backend call |
|---|---|---|
| `POST /api/session` | Checks the key, then sets the cookie | `GET /api/v1/workspace` |
| `DELETE /api/session` | Deletes the cookie | none |
| `GET /api/health` | Whether the backend answers, and its version. Open to everybody | `GET /health` |
| `GET /api/ready` | State of the services behind the backend. Signed in only | `GET /ready` |
| `/api/backend/*` | Forwards the routes below | `/api/v1/*` |

## Added to the backend

One read-only route, because nothing told a client its role, the features that are on, the agents or
the providers.

| | |
|---|---|
| **Route** | `GET /api/v1/workspace` |
| **Permission** | `runs:read`, which every role has |
| **Flag** | `RUNS_API_ENABLED` |
| **Answers** | `401` without a valid key, `403` for another tenant's name, `404` when the flag is off |
| **Code and tests** | `backend/app/api/routes/workspace.py`, `backend/tests/test_workspace_api.py` |

| Field | Content |
|---|---|
| `version`, `environment` | Of the server |
| `principal` | `id`, `name`, `role`, `tenant_id`, `auth_mode`, `permissions` of the caller |
| `features` | `memory`, `knowledge`, `tools`, `attachments`, `image_input`, `voice`, `slack`, `review` |
| `limits` | Executions at once, plan size, times, tokens, tries, sizes |
| `default_models` | `DEFAULT_MODEL`, then `FALLBACK_MODEL` |
| `agents` | `name`, `description`, `system`, `models`, `sees_images`, `available`. An agent that gets no work now, such as a suspended one, is listed with `available: false` |
| `providers` | `name`, `configured`, and its `models` with `used_by`, `circuit` and `last_call` |

It holds no key, address or other setting. `circuit` and `last_call` come from the calls the server
already made: reading them calls no model. Both are null when nothing is known.

## Calls by screen

Every path is under `/api/v1`. "Every" is how often it is read again while the tab is visible.

### On every page

| What | Route | Permission | Flag | Every |
|---|---|---|---|---|
| Name, role, features, agents | `GET /workspace` | `runs:read` | `RUNS_API_ENABLED` | 30 s |
| Current execution, notices, search | `GET /runs?limit=100` | `runs:read` | `RUNS_API_ENABLED` | 2.5 s with one in progress, else 10 s |
| Requests that wait for a person | `GET /approvals` | `tools:read` | `TOOLS_ENABLED` | 4 s |
| Actions nobody knows the outcome of | `GET /operations?status=needs_review&limit=200` | `tools:read` | `TOOLS_ENABLED` | 4 s |
| State of the system | `GET /ready` | none | always on | 15 s |

### Command Center (`/`)

| What | Route | Permission | Flag |
|---|---|---|---|
| Execute an objective | `POST /runs` | `runs:write` | `RUNS_API_ENABLED` |
| The execution and its tasks | `GET /runs/{id}`, every second in progress | `runs:read` | `RUNS_API_ENABLED` |
| Live activity | `GET /runs/{id}/trace`, every second in progress | `runs:read` | `RUNS_API_ENABLED` |
| Cancel, Resume | `POST /runs/{id}/cancel`, `/resume` | `runs:write` | `RUNS_API_ENABLED` |
| Approve, Deny | `POST /approvals/{id}/approve`, `/reject` | `approvals:decide` | `TOOLS_ENABLED` |
| Say what happened | `POST /operations/{id}/resolve` | `approvals:decide` | `TOOLS_ENABLED` |
| What an agent may use | `GET /tools` | `tools:read` | `TOOLS_ENABLED` |
| Start or continue a conversation | `POST /conversations`, `GET /conversations` | `conversations:write`, `:read` | `MEMORY_ENABLED` |
| Attach an image | `POST /attachments`, `DELETE /attachments/{id}` | `attachments:write` | `ATTACHMENTS_ENABLED` |
| Notice before images go to a hosted model | `GET /vision/notice`, `POST /vision/consent` | `attachments:read`, `runs:write` | `IMAGE_INPUT_ENABLED` |
| Add a PDF | `POST /knowledge/documents` | `documents:write` | `KNOWLEDGE_ENABLED` |

### The other screens

| Screen | Route | Permission | Flag |
|---|---|---|---|
| Workspace, conversations | `GET /conversations`, `GET`, `DELETE /conversations/{id}` | `conversations:read`, `:write` | `MEMORY_ENABLED` |
| Workspace, images | `GET /attachments`, `GET /attachments/{id}/content`, `DELETE /attachments/{id}` | `attachments:read`, `:write` | `ATTACHMENTS_ENABLED` |
| Orchestration | `GET /runs/{id}`, `/trace` | `runs:read` | `RUNS_API_ENABLED` |
| Agents | `GET /workspace`, `GET /runs`, and `GET /runs/{id}` for the recent ones | `runs:read` | `RUNS_API_ENABLED` |
| Agents, tools of one | `GET /tools` | `tools:read` | `TOOLS_ENABLED` |
| Agents, registration | `GET /agents` | `agents:read` | `RUNS_API_ENABLED` |
| Agents, Suspend and Reinstate | `POST /agents/{name}/suspend`, `/reinstate` | `agents:manage` | `RUNS_API_ENABLED` |
| Executions | `GET /runs`, `/runs/{id}`, `/trace`, `GET /approvals` | `runs:read`, `tools:read` | `RUNS_API_ENABLED`, `TOOLS_ENABLED` |
| Governance, approvals | `GET /approvals`, `/approvals/{id}`, `/approve`, `/reject` | `tools:read`, `approvals:decide` | `TOOLS_ENABLED` |
| Governance, actions in doubt | `GET /operations`, `POST /operations/{id}/resolve` | `tools:read`, `approvals:decide` | `TOOLS_ENABLED` |
| Governance, permissions | `GET /workspace`, `GET /tools` | `runs:read`, `tools:read` | |
| Governance, audit log | `GET /audit?action=&since=&limit=` | `audit:read` | `RUNS_API_ENABLED` |
| Knowledge, documents | `GET`, `POST /knowledge/documents`, `DELETE /knowledge/documents/{id}` | `documents:read`, `:write` | `KNOWLEDGE_ENABLED` |
| Knowledge, search | `POST /knowledge/search` | `documents:read` | `KNOWLEDGE_ENABLED` |
| Integrations | `GET /workspace`, `GET /tools` | `runs:read`, `tools:read` | |
| System, services | `GET /health`, `GET /ready` | none | always on |
| System, use and cost | `GET /usage?group_by=day` and `model` | `usage:read` | `RUNS_API_ENABLED` |
| Settings | `GET /workspace`; preferences stay in the browser | `runs:read` | |

## What an answer turns into

| Answer | On the screen |
|---|---|
| `401` | The sign-in, with the reason. What was typed in the composer stays |
| `403` | The backend's own words. A control that the role cannot use is left out or disabled beforehand, with the reason |
| `404` | For an execution: "There is no such execution", with a way back. A feature that is off is not asked for, and its page says which setting turns it on |
| `409` | The backend's own words: the execution already ended, or somebody already decided or settled it |
| `413`, `422` | The backend's own words, next to the form or as a notice for a file |
| `429` | The backend's own words, for example that too many executions are in progress |
| `502`, `503`, `504`, no answer | A banner on every page: the backend cannot be reached, and what is shown may be out of date. What was read stays on the screen |

Reads are tried again twice when there was no answer. **A change is never sent again by itself.** The
same press while one is on its way sends nothing more.

When no answer comes back to Execute, the execution may have started or not, and the interface says so.
Every try of one draft carries the same `Idempotency-Key`. The backend keeps it with the execution, so
sending the draft again opens the first execution and starts no other. Without `MEMORY_ENABLED` it
forgets the key when it restarts. The key belongs to the caller: another person who sends the same one
gets an execution of their own.

Resuming repeats no action that was already done. The backend decides that from its record of actions,
not from what the interface sends. When an action may be sent more than once, and how, is in
[Execution recovery](docs/execution-recovery.md#when-an-action-is-sent-again).

## Executions that wait

| State from the backend | On the screen |
|---|---|
| Run or task `waiting`, `waiting_for` with the reason `approval` | "Waiting for a decision", with the request. The execution goes on by itself after the answer |
| `waiting_for` with the reason `review`, and the operation `needs_review` | A card says "Nobody knows whether it happened". *Say what happened* sends the outcome `done` or `not_done`, with a note if there is one. Nothing is sent to the other system by it |
| Approval with `outcome_unknown` | "Needs checking", with the same *Say what happened* |
| Agent with `available: false` | "Gets no work now", or "Suspended" where the registration says so |
| A state the interface does not know | Its own name, in neutral. Never shown as done or failed |

## Not used

| Backend route | Why |
|---|---|
| `/audio/*` | Recording and transcribing speech was left out |
| `GET /metrics` | Has its own token, for a monitoring system |
| `/integrations/slack/*` | For Slack itself, with its signature |
| `DELETE /vision/consent`, `GET /knowledge/documents/{id}`, `GET /attachments/{id}` | Allowed by the server, with no control yet |
| `POST /approvals/{id}/revoke` | Withdrawing a request needs the API. Denying it does the same for the execution |
| `GET /operations/{id}`, and operations that are settled | Only actions in doubt need a person. The execution shows its own calls |

## Asked for, and not in the backend

The interface says so, or leaves the control out. None is simulated.

| Capability | In the interface |
|---|---|
| Live events (SSE or WebSocket) | Polling |
| Choosing a model for one execution | The model chain is shown, not chosen |
| Changing a plan before it runs | The plan is read-only |
| Time left | "Not provided by the backend" |
| Processor, memory and disk use | "Unavailable here" |
| Testing a provider's connection | The outcome of its last real call |
| Adding a provider or a tool | Which setting of the server does it |
| Managing users and keys | The command line of the backend |
| History past 100 executions | Said on the page |
