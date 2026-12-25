# API reference

The REST API of the startIN backend, version `0.1.0`. The running backend also publishes an OpenAPI schema at `/openapi.json` and interactive pages at `/docs`. Both are always public, in production too.

- [Conventions](#conventions)
- [Authentication](#authentication)
- [Which routes exist](#which-routes-exist)
- [Endpoints](#endpoints)
- [Workspace](#workspace)
- [Runs](#runs)
- [Approvals and tools](#approvals-and-tools)
- [Operations](#operations)
- [Agents](#agents)
- [Conversations](#conversations)
- [Knowledge](#knowledge)
- [Audit and usage](#audit-and-usage)
- [Audio, attachments and vision](#audio-attachments-and-vision)
- [Health and metrics](#health-and-metrics)
- [Errors](#errors)

The JSON examples were captured from this version of the backend running with a simulated model and a simulated CRM. Identifiers are shortened.

## Conventions

- Base URL: `http://localhost:8000` in development. Everything but health, readiness and metrics is under `/api/v1`.
- Requests and responses are JSON, except uploads and image downloads. Times are ISO 8601 in UTC.
- Lists come as a bare JSON array, newest first, limited by `limit`. **There is no pagination cursor.**
- Runs and documents are asynchronous: `202` now, then poll.
- Every response carries `X-Request-ID` (yours, when you send a valid one) and `X-Process-Time-Ms`.

## Authentication

Send the key in either header:

```http
Authorization: Bearer kai_<id>_<secret>
X-API-Key: kai_<id>_<secret>
```

| `AUTH_MODE` | Key | Tenant |
|---|---|---|
| `api_keys` | One per person or service, with a [role](governance.md#roles). Created on the [command line](security.md#api-keys). | Comes from the key. `X-Tenant-ID` is optional, and naming another tenant is refused with `403`. |
| `shared_key` (default) | One `RUNS_API_KEY` for everyone, with the `admin` role. **Development only**, refused with `ENVIRONMENT=production`. | Named by the caller in `X-Tenant-ID`. |

A tenant id has 1 to 64 letters, digits, `_`, `.` or `-`. Conversation, knowledge, audit, usage and media routes need one.

## Which routes exist

Everything is off by default, and a route that is off answers `404`.

| Setting | Adds |
|---|---|
| always | `/health`, `/ready`, `/docs`, `/openapi.json` |
| `RUNS_API_ENABLED` | `/api/v1/runs`, `/api/v1/workspace`, `/api/v1/agents`, `/api/v1/audit`, `/api/v1/usage`, `/api/v1/integrations/slack/*` |
| `MEMORY_ENABLED` | `/api/v1/conversations` |
| `KNOWLEDGE_ENABLED` | `/api/v1/knowledge/*` |
| `TOOLS_ENABLED` | `/api/v1/tools`, `/api/v1/approvals`, `/api/v1/operations` |
| `METRICS_ENABLED` | `/metrics` |
| `VOICE_ENABLED` | `/api/v1/audio/*` |
| `ATTACHMENTS_ENABLED` | `/api/v1/attachments` |
| `IMAGE_INPUT_ENABLED` | `/api/v1/vision/*`, and runs accept `attachments` |

Flags depend on each other. See [Configuration](configuration.md#feature-switches).

## Endpoints

49 operations on 40 paths.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| `GET` | `/health` | none | The process is up |
| `GET` | `/ready` | none | It can take traffic |
| `GET` | `/metrics` | `METRICS_TOKEN` | Prometheus metrics |
| `GET` | `/api/v1/workspace` | `runs:read` | What the caller can see and do here |
| `POST` | `/api/v1/runs` | `runs:write` | Start a run. `202`. Accepts [`Idempotency-Key`](#start-a-run) |
| `GET` | `/api/v1/runs` | `runs:read` | Recent runs. `limit` 1 to 100, default 20 |
| `GET` | `/api/v1/runs/{run_id}` | `runs:read` | One run, complete |
| `GET` | `/api/v1/runs/{run_id}/trace` | `runs:read` | Its timeline |
| `POST` | `/api/v1/runs/{run_id}/cancel` | `runs:write` | Stop it, working or waiting |
| `POST` | `/api/v1/runs/{run_id}/resume` | `runs:write` | Continue a failed or cancelled run as a new one. `202` |
| `GET` | `/api/v1/tools` | `tools:read` | Tools, schemas, approval rules and the agents that hold them |
| `GET` | `/api/v1/approvals` | `tools:read` | Approval requests. `status`, `run_id`, `limit` 1 to 200, default 50 |
| `GET` | `/api/v1/approvals/{approval_id}` | `tools:read` | One request |
| `POST` | `/api/v1/approvals/{approval_id}/approve` | `approvals:decide` | Approve and execute. The run goes on |
| `POST` | `/api/v1/approvals/{approval_id}/reject` | `approvals:decide` | Reject, with an optional `reason`. The run goes on |
| `POST` | `/api/v1/approvals/{approval_id}/revoke` | `approvals:decide` | Withdraw a pending request, with an optional `reason` |
| `GET` | `/api/v1/operations` | `tools:read` | Actions sent or to be sent. `status`, `run_id`, `limit` 1 to 200, default 50 |
| `GET` | `/api/v1/operations/{operation_id}` | `tools:read` | One, with every change of its state |
| `POST` | `/api/v1/operations/{operation_id}/resolve` | `approvals:decide` | Say whether an action in doubt happened |
| `GET` | `/api/v1/agents` | `agents:read` | The tenant's agents: registration, status and tools |
| `GET` | `/api/v1/agents/{name}` | `agents:read` | One agent |
| `POST` | `/api/v1/agents/{name}/suspend` | `agents:manage` | Stop it for the tenant, with a `reason` |
| `POST` | `/api/v1/agents/{name}/reinstate` | `agents:manage` | Lift that suspension |
| `POST` | `/api/v1/conversations` | `conversations:write` | Create. `201` |
| `GET` | `/api/v1/conversations` | `conversations:read` | List. `limit` 1 to 200, default 50 |
| `GET` | `/api/v1/conversations/{conversation_id}` | `conversations:read` | With its messages. `limit` 1 to 1000, default 100 |
| `DELETE` | `/api/v1/conversations/{conversation_id}` | `conversations:write` | Delete. `204` |
| `POST` | `/api/v1/knowledge/documents?filename=…` | `documents:write` | Upload a PDF as the raw body. `202` |
| `GET` | `/api/v1/knowledge/documents` | `documents:read` | List. `limit` 1 to 200, default 50 |
| `GET` | `/api/v1/knowledge/documents/{document_id}` | `documents:read` | Status of one |
| `DELETE` | `/api/v1/knowledge/documents/{document_id}` | `documents:write` | Delete it and its vectors. `204` |
| `POST` | `/api/v1/knowledge/search` | `documents:read` | Find passages |
| `GET` | `/api/v1/audit` | `audit:read` | Audit events. `action`, `since`, `limit` 1 to 500, default 100 |
| `GET` | `/api/v1/usage` | `usage:read` | Tokens and cost. `group_by` `model`, `day`, `run` or `agent`; `since`, `until` |
| `GET` | `/api/v1/audio/notice` | `runs:read` | Audio processing notice |
| `POST` | `/api/v1/audio/consent` | `runs:write` | Accept it |
| `DELETE` | `/api/v1/audio/consent` | `runs:write` | Withdraw. `204` |
| `POST` | `/api/v1/audio/transcriptions` | `runs:write` | Transcribe one file (`multipart/form-data`) |
| `GET` | `/api/v1/audio/usage` | `usage:read` | Minutes and cost |
| `POST` | `/api/v1/attachments` | `attachments:write` | Upload one image (`multipart/form-data`, field `file`). `201` |
| `GET` | `/api/v1/attachments` | `attachments:read` | List. `limit` 1 to 200, default 50 |
| `GET` | `/api/v1/attachments/{attachment_id}` | `attachments:read` | Metadata |
| `GET` | `/api/v1/attachments/{attachment_id}/content` | `attachments:read` | The stored image |
| `DELETE` | `/api/v1/attachments/{attachment_id}` | `attachments:write` | Delete. `204` |
| `GET` | `/api/v1/vision/notice` | `attachments:read` | Image processing notice |
| `POST` | `/api/v1/vision/consent` | `runs:write` | Accept it |
| `DELETE` | `/api/v1/vision/consent` | `runs:write` | Withdraw. `204` |
| `POST` | `/api/v1/integrations/slack/events` | Slack signature | Mentions |
| `POST` | `/api/v1/integrations/slack/interactions` | Slack signature | Approval buttons |

Each Slack route answers `404` until its feature is configured.

## Workspace

`GET /api/v1/workspace` tells a client what it is talking to. The [Control Center](frontend.md) is built on it. It is read-only, calls no model, and holds no key, no address and nothing of another tenant.

```json
{
  "version": "0.1.0",
  "environment": "development",
  "principal": {
    "id": "key:35646babae17",
    "name": "Ana",
    "role": "member",
    "tenant_id": "acme",
    "auth_mode": "api_keys",
    "permissions": ["attachments:read", "…", "runs:read", "runs:write", "tools:read"]
  },
  "features": {"memory": false, "knowledge": false, "tools": false, "attachments": false, "image_input": false, "voice": false, "slack": false, "review": true},
  "limits": {"max_active_runs": 10, "max_plan_tasks": 8, "max_parallel_agents": 5, "run_timeout_seconds": 600.0, "…": "…"},
  "default_models": ["ollama/llama3.1"],
  "agents": [
    {"name": "analyst", "description": "Analyses data and information, identifies patterns, risks and conclusions.", "system": false, "models": ["ollama/llama3.1"], "sees_images": false, "available": true}
  ],
  "providers": [
    {"name": "openai", "configured": false, "models": []},
    {"name": "ollama", "configured": true, "models": [{"ref": "ollama/llama3.1", "used_by": ["default", "planner", "analyst"], "circuit": "closed", "last_call": null}]}
  ]
}
```

The lists are shortened here. `last_call` is the outcome of the last real call to a model, and `null` when the backend has made none. The Planner, the Reviewer and the Guardian have `system: true`. An agent with `available: false` gets no work now, for example because it is [suspended](agent-governance.md#suspending-an-agent). `GET /api/v1/agents` says why.

## Runs

### Start a run

```bash
curl -X POST localhost:8000/api/v1/runs \
  -H "Authorization: Bearer $STARTIN_KEY" -H "Content-Type: application/json" \
  -d '{"objective": "Add a note to contact c42: call back on Monday"}'
```

| Field | Type | |
|---|---|---|
| `objective` | string, required | What the agents should accomplish |
| `agent` | string | Use only this agent and skip planning: `researcher`, `analyst`, `developer`, `creative`, or `browser` when it is on |
| `conversation_id` | string | Continue a conversation. Needs `MEMORY_ENABLED` |
| `attachments` | array of strings | Image attachment ids. Needs `IMAGE_INPUT_ENABLED`, otherwise a non-empty list answers `422` |

The answer is `202` with the run at `status: "planning"`.

**Sending it again safely.** With an `Idempotency-Key` header of 1 to 255 characters, the same request from the same key answers with the first run, as it is now, and `Idempotent-Replayed: true`. No second run starts. The same key with another request answers `422`. Without `MEMORY_ENABLED` this holds until the backend restarts.

### Read a run

`GET /api/v1/runs/{run_id}` until `status` is `completed`, `failed` or `cancelled`. This run asked for a write, so it waits for a person:

```json
{
  "id": "6300e5b73b2c…",
  "objective": "Add a note to contact c42: call back on Monday",
  "tenant_id": "acme",
  "conversation_id": null,
  "created_by": "key:c4e2286ec029",
  "requested_by": ["key:c4e2286ec029"],
  "resumed_from": null,
  "origin_run_id": null,
  "resumed_by": null,
  "attachments": [],
  "conversation_has_image_history": false,
  "status": "waiting",
  "waiting_for": [
    {
      "task_id": "t1",
      "tool": "crm.add_note",
      "operation_id": "b6068c84ea0e…",
      "approval_id": "d702953f2613…",
      "reason": "approval"
    }
  ],
  "waiting_since": "2026-12-24T12:22:46.987282Z",
  "waited_seconds": 0.0,
  "active_seconds": 0.016,
  "plan": {
    "tasks": [
      {
        "id": "t1",
        "agent": "analyst",
        "instruction": "…",
        "depends_on": []
      }
    ]
  },
  "tasks": [
    {
      "id": "t1",
      "agent": "analyst",
      "agent_version": null,
      "agent_revision": null,
      "instruction": "…",
      "depends_on": [],
      "status": "waiting",
      "output": null,
      "error": null,
      "model": null,
      "usage": {"prompt_tokens": 100, "completion_tokens": 20},
      "citations": [],
      "tool_calls": [
        {
          "id": "35bac7379cb3…",
          "tool": "crm.add_note",
          "arguments": {"contact_id": "c42", "text": "Call back on Monday"},
          "arguments_withheld": false,
          "status": "pending_approval",
          "result": null,
          "result_withheld": false,
          "error": null,
          "denied_by": null,
          "approval_id": "d702953f2613…",
          "operation_id": "b6068c84ea0e…",
          "reused": false,
          "started_at": "2026-12-24T12:22:46.986274Z",
          "finished_at": "2026-12-24T12:22:46.986252Z"
        }
      ],
      "attempts": 1,
      "retry_errors": [],
      "reused": false,
      "started_at": "2026-12-24T12:22:46.979528Z",
      "finished_at": null,
      "waiting_since": "2026-12-24T12:22:46.986802Z",
      "waited_seconds": 0.0,
      "latency_ms": null
    }
  ],
  "output": null,
  "error": null,
  "review": null,
  "guardian_findings": [],
  "planning_usage": {"prompt_tokens": 100, "completion_tokens": 20},
  "review_usage": {"prompt_tokens": 0, "completion_tokens": 0},
  "usage": {"prompt_tokens": 200, "completion_tokens": 40},
  "cost": {"currency": "USD", "amount": 0.00028, "priced_calls": 2, "unpriced_calls": 0},
  "citations": [],
  "approval_requests": ["d702953f2613…"],
  "created_at": "2026-12-24T12:22:46.969812Z",
  "finished_at": null,
  "trace_id": "e4069d0d8c6e…"
}
```

After the approval the same run goes on. `GET` then answers with `status: "completed"`, an empty `waiting_for`, the call as `executed` with its result, and the output:

```json
{"status": "completed", "output": "The note for contact c42 was added.", "waited_seconds": 0.116, "approval_requests": []}
```

| Field | |
|---|---|
| `waiting_for[].reason` | `approval`: decide in `/approvals`. `review`: say what happened in `/operations` |
| `waited_seconds`, `active_seconds` | Time spent waiting for a person, and working. Only the second counts against the time limit |
| `tasks[].attempts` | Times the agent was run: more than 1 after a retry, and after a wait |
| `tasks[].agent_version`, `agent_revision` | Which definition of the agent did the work, with an [agent registry](agent-governance.md#what-is-recorded) |
| `tool_calls[].operation_id` | The [operation](#operations) of a call that can write or that a person had to approve |
| `tool_calls[].denied_by` | The [code](agent-governance.md#what-is-checked-and-when) when the agent's policy refused the call |

**A run that fails is a `200`** with `status: "failed"` and an `error`. Statuses are explained in [Orchestration](orchestration.md#status-of-runs-and-tasks).

The list, `GET /api/v1/runs`, returns summaries: `id`, `status`, `objective`, `conversation_id`, `created_by`, `resumed_from`, `created_at` and `finished_at`.

### Trace

`GET /api/v1/runs/{run_id}/trace` returns `run_id`, `trace_id` and `spans`. Names are `run`, `plan`, `task`, `llm.chat`, `tool.call`, `retrieval.search` and `review`.

```json
{
  "span_id": "a91353de0562…",
  "parent_id": "df81ad35916c…",
  "name": "llm.chat",
  "status": "ok",
  "error": null,
  "attributes": {
    "provider": "ollama", "model": "fake-llm", "route": "analyst", "attempt": 1, "fallback": false,
    "prompt_tokens": 100, "completion_tokens": 20, "finish_reason": "stop", "tool_calls": 1, "cost": 0.00014
  },
  "started_at": "2026-12-23T14:34:02.913504Z",
  "finished_at": "2026-12-23T14:34:02.920619Z",
  "duration_ms": 7.115
}
```

### Cancel and resume

Neither takes a body. `cancel` returns the run, and revokes the approvals it asked for. `resume` returns a new run with `resumed_from`. It does not repeat an action that was done, and one in doubt makes the new run wait for a person. A run can be resumed once: `409` otherwise. See [Resume](execution-engine.md#resume).

## Approvals and tools

`GET /api/v1/tools` lists what agents may call:

```json
[
  {
    "name": "crm.add_note",
    "connector": "crm",
    "description": "Add a note to a contact. (Company CRM)",
    "access": "write",
    "requires_approval": true,
    "risk": "write",
    "agents": ["analyst"],
    "input_schema": {"type": "object", "properties": {"…": {}}, "required": ["contact_id", "text"], "additionalProperties": false}
  }
]
```

`access` is `read` or `write`. `risk` is `low_risk_read`, `sensitive_read`, `write` or `unclassified`.

`POST /api/v1/approvals/{approval_id}/approve` executes the call and answers with its outcome:

```json
{
  "id": "d702953f2613…",
  "tool": "crm.add_note",
  "access": "write",
  "arguments": {"contact_id": "c42", "text": "Call back on Monday"},
  "agent": "analyst",
  "agent_version": null,
  "agent_revision": null,
  "tenant_id": "acme",
  "run_id": "6300e5b73b2c…",
  "task_id": "t1",
  "operation_id": "b6068c84ea0e…",
  "requested_by": ["key:c4e2286ec029"],
  "tool_revision": "227a69cf0010…",
  "status": "executed",
  "created_at": "2026-12-24T12:22:46.985679Z",
  "expires_at": "2026-12-25T12:22:46.985679Z",
  "decided_at": "2026-12-24T12:22:47.096185Z",
  "decided_by": "key:f9cca938cf81",
  "reason": null,
  "result": "{\"status\": 201, \"body\": {\"id\": \"note-1\"}}",
  "error": null,
  "outcome_unknown": false,
  "finished_at": "2026-12-24T12:22:47.102798Z",
  "notification": null,
  "run_has_images": false,
  "conversation_has_image_history": false,
  "image_labels": []
}
```

`status` is `pending`, `approved`, `rejected`, `expired`, `revoked`, `executed` or `failed`. **Approving can answer `200` with `status: "failed"`**: the decision was accepted, and the tool did not succeed or a check no longer allowed the call. With `outcome_unknown: true` the call was sent and nobody can tell whether it happened. Its [operation](#operations) then waits for a person. `result` is text, and for a connector it is JSON in a string.

`reject` and `revoke` accept `{"reason": "…"}` or no body. A request that is no longer pending answers `409`. With `TOOL_APPROVAL_SECOND_PERSON=true`, whoever is in `requested_by` cannot approve (`403`).

## Operations

One record for each action: a call that can write, or that a person had to approve. It is written before the call is sent. `GET /api/v1/operations/{operation_id}`, for the note above:

```json
{
  "id": "b6068c84ea0e…",
  "key": "6300e5b73b2c…/t1/0",
  "tool": "crm.add_note",
  "access": "write",
  "tool_revision": "227a69cf0010…",
  "arguments": {"contact_id": "c42", "text": "Call back on Monday"},
  "fingerprint": "8d7bfafa59ba…",
  "agent": "analyst",
  "agent_revision": null,
  "tenant_id": "acme",
  "run_id": "6300e5b73b2c…",
  "origin_run_id": "6300e5b73b2c…",
  "task_id": "t1",
  "status": "completed",
  "attempts": 1,
  "approval_id": "d702953f2613…",
  "record": {
    "id": "94ad21da1b2d…",
    "tool": "crm.add_note",
    "arguments": {"contact_id": "c42", "text": "Call back on Monday"},
    "arguments_withheld": false,
    "status": "executed",
    "result": "{\"status\": 201, \"body\": {\"id\": \"note-1\"}}",
    "result_withheld": false,
    "error": null,
    "denied_by": null,
    "approval_id": "d702953f2613…",
    "operation_id": "b6068c84ea0e…",
    "reused": false,
    "started_at": "2026-12-24T12:22:47.097204Z",
    "finished_at": "2026-12-24T12:22:47.101512Z"
  },
  "cancelled_because": null,
  "created_at": "2026-12-24T12:22:46.985833Z",
  "started_at": "2026-12-24T12:22:47.097204Z",
  "finished_at": "2026-12-24T12:22:47.101571Z",
  "resolved_by": null,
  "resolution": null,
  "note": null,
  "events": [
    {
      "at": "2026-12-24T12:22:46.985941Z",
      "from_status": null,
      "to_status": "not_started",
      "attempt": 0,
      "actor": "agent:analyst",
      "note": null
    },
    {
      "at": "2026-12-24T12:22:47.097363Z",
      "from_status": "not_started",
      "to_status": "in_progress",
      "attempt": 1,
      "actor": "agent:analyst",
      "note": null
    },
    {
      "at": "2026-12-24T12:22:47.101756Z",
      "from_status": "in_progress",
      "to_status": "completed",
      "attempt": 1,
      "actor": "agent:analyst",
      "note": null
    }
  ]
}
```

`status` is `not_started`, `in_progress`, `completed`, `failed_no_effect`, `unknown`, `needs_review` or `cancelled`. The list leaves `events` out. What each state means, and when an action is sent again, is in [Operations and their states](execution-recovery.md#operations-and-their-states).

`POST /api/v1/operations/{operation_id}/resolve` takes `{"outcome": "done"}` or `{"outcome": "not_done"}`, with an optional `note`. It sends nothing. It records what a person found, and the waiting run goes on with it. It answers `409` when the operation is not in doubt.

## Agents

`GET /api/v1/agents` lists the agents the tenant may use. Without an [agent registry](agent-governance.md#the-agent-registry), `registered` is `false` and the fields of the registration are `null`:

```json
{
  "name": "analyst",
  "description": "Analyses data and information, identifies patterns, risks and conclusions.",
  "status": "active",
  "registered": false,
  "version": null,
  "revision": null,
  "owner": null,
  "organization": null,
  "purpose": null,
  "environments": null,
  "expires_at": null,
  "data_scope": null,
  "max_risk": null,
  "tools": [
    {
      "name": "crm.add_note",
      "access": "write",
      "risk": "write",
      "requires_approval": true,
      "limited_arguments": [],
      "expires_at": null
    }
  ],
  "suspensions": []
}
```

`status` is `active` or the [code](agent-governance.md#what-is-checked-and-when) of what stops the agent, such as `agent_suspended`. `suspend` needs `{"reason": "…"}`, 1 to 500 characters. Both answer with the agent. `reinstate` answers `409` when there is nothing to lift, or only the operator can lift it.

## Conversations

```json
{"id": "86b63c2faf42…", "tenant_id": "acme", "created_at": "2026-12-23T14:34:03.122560Z", "updated_at": "2026-12-23T14:34:03.122560Z", "has_image_history": false}
```

Creating one takes no body. Reading one adds `messages`: `id`, `role` (`user` or `assistant`), `content`, `run_id`, `citations`, `image_context` and `created_at`.

## Knowledge

A document has `id`, `filename`, `content_type`, `size_bytes`, `sha256`, `status` (`processing`, `ready` or `failed`), `error`, `pages`, `chunks`, `embedding_model`, `embedding_tokens`, `created_at` and `updated_at`.

`POST /api/v1/knowledge/search` takes `query` and an optional `top_k` (1 to 20). Examples are in [Knowledge and memory](knowledge-memory.md#ingestion).

## Audit and usage

```json
{
  "id": "f49573b51080…",
  "occurred_at": "2026-12-23T14:34:03.063656Z",
  "tenant_id": "acme",
  "actor": "key:2e3e7ffc01c2",
  "action": "approval.approved",
  "outcome": "success",
  "target_type": "approval",
  "target_id": "428f81cfd0e0…",
  "request_id": "37cf43820c27…",
  "details": {"tool": "crm.add_note", "agent": "analyst", "run_id": "007753688c35…"}
}
```

`actor` is `key:<id>`, `shared-key`, `slack:<user id>`, `agent:<name>`, `cli`, `system` or `anonymous`. `outcome` is `success`, `failure` or `denied`.

```json
{
  "tenant_id": "acme",
  "currency": "USD",
  "since": null,
  "until": null,
  "group_by": "model",
  "total": {"calls": 4, "prompt_tokens": 400, "completion_tokens": 80, "cost": 0.00056, "unpriced_calls": 0},
  "groups": [{"key": "ollama/fake-llm", "calls": 4, "prompt_tokens": 400, "completion_tokens": 80, "cost": 0.00056, "unpriced_calls": 0}]
}
```

## Audio, attachments and vision

Off by default. The flow is: read the notice, accept its version, then send media. Without an accepted notice the answer is `428 consent_required`.

| Response | Fields |
|---|---|
| Notice | `version`, `modality`, `providers`, `region`, `text`, `accepted` |
| Transcription | `text`, `language`, `duration_seconds`, `provider`, `model`, `notice_version`, `format`, `size_bytes` |
| Attachment | `id`, `kind`, `filename`, `format`, `mime_type`, `size_bytes`, `width`, `height`, `sha256`, `created_at`, `expires_at`, `screening` |

Limits, consent, screening and every error code are in [Multimodal](multimodal.md).

## Health and metrics

```json
{"status": "ok", "service": "koreai-backend", "version": "0.1.0", "environment": "development", "timestamp": "2026-12-23T14:34:02.810130Z"}
```

```json
{"status": "ready", "checks": {"database": "ok", "vector_store": "ok"}, "timestamp": "2026-12-23T14:34:02.815060Z"}
```

`/ready` answers `200` with `ready` or `degraded`, and `503` with `starting`, `draining` or `not_ready`. `checks` lists only what is configured.

`GET /metrics` needs `Authorization: Bearer <METRICS_TOKEN>`. Metric names start with `koreai_`. Labels never hold tenants, run ids or user input.

## Errors

The body is `{"detail": "<message>"}`. For a schema violation, `detail` is a list with the field and the reason. Media routes, and runs with images, add a stable `code`.

```json
{"detail": "the member role does not allow approvals:decide"}
```

| Status | When |
|---|---|
| `401` | Missing, unknown, revoked or expired key. Wrong metrics token. Invalid or old Slack signature |
| `403` | Key of another tenant, role without the permission, agent not available to the tenant, suspended or expired, or approving what you asked for yourself when a second person is required |
| `404` | Not found, **owned by another tenant**, or the feature is off |
| `409` | The state does not allow it: `run already completed`, a run already resumed, `approval is executed, not pending`, an operation that is not in doubt, a document still processing |
| `413` | Upload too large |
| `415` | Wrong content type |
| `422` | Invalid request: empty objective, unknown agent, missing tenant, an `Idempotency-Key` used with another request |
| `428` | Media notice not accepted |
| `429` | Too many runs, ingestions or media requests at once |
| `502`, `504` | Speech provider misconfigured, or timed out |
| `503` | Shutting down, not ready, or a storage is unavailable |

> [!NOTE]
> Outside the media routes, the published OpenAPI schema declares only the success and `422` responses. The table above lists what the backend returns. A client generated from the schema has to handle the others itself.
