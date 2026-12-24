# API reference

The REST API of the startIN backend, version `0.1.0`. The running backend also publishes an OpenAPI schema at `/openapi.json` and interactive pages at `/docs`. Both are always public, in production too.

- [Conventions](#conventions)
- [Authentication](#authentication)
- [Which routes exist](#which-routes-exist)
- [Endpoints](#endpoints)
- [Workspace](#workspace)
- [Runs](#runs)
- [Approvals and tools](#approvals-and-tools)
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
| `RUNS_API_ENABLED` | `/api/v1/runs`, `/api/v1/workspace`, `/api/v1/audit`, `/api/v1/usage`, `/api/v1/integrations/slack/*` |
| `MEMORY_ENABLED` | `/api/v1/conversations` |
| `KNOWLEDGE_ENABLED` | `/api/v1/knowledge/*` |
| `TOOLS_ENABLED` | `/api/v1/tools`, `/api/v1/approvals` |
| `METRICS_ENABLED` | `/metrics` |
| `VOICE_ENABLED` | `/api/v1/audio/*` |
| `ATTACHMENTS_ENABLED` | `/api/v1/attachments` |
| `IMAGE_INPUT_ENABLED` | `/api/v1/vision/*`, and runs accept `attachments` |

Flags depend on each other. See [Configuration](configuration.md#feature-switches).

## Endpoints

41 operations on 32 paths.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| `GET` | `/health` | none | The process is up |
| `GET` | `/ready` | none | It can take traffic |
| `GET` | `/metrics` | `METRICS_TOKEN` | Prometheus metrics |
| `GET` | `/api/v1/workspace` | `runs:read` | What the caller can see and do here |
| `POST` | `/api/v1/runs` | `runs:write` | Start a run. `202` |
| `GET` | `/api/v1/runs` | `runs:read` | Recent runs. `limit` 1 to 100, default 20 |
| `GET` | `/api/v1/runs/{run_id}` | `runs:read` | One run, complete |
| `GET` | `/api/v1/runs/{run_id}/trace` | `runs:read` | Its timeline |
| `POST` | `/api/v1/runs/{run_id}/cancel` | `runs:write` | Stop it |
| `POST` | `/api/v1/runs/{run_id}/resume` | `runs:write` | Continue a failed or cancelled run as a new one. `202` |
| `GET` | `/api/v1/tools` | `tools:read` | Tools, schemas, approval rules and the agents that hold them |
| `GET` | `/api/v1/approvals` | `tools:read` | Approval requests. `status`, `run_id`, `limit` 1 to 200, default 50 |
| `GET` | `/api/v1/approvals/{approval_id}` | `tools:read` | One request |
| `POST` | `/api/v1/approvals/{approval_id}/approve` | `approvals:decide` | Approve and execute |
| `POST` | `/api/v1/approvals/{approval_id}/reject` | `approvals:decide` | Reject, with an optional `reason` |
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
| `GET` | `/api/v1/usage` | `usage:read` | Tokens and cost. `group_by` `model`, `day` or `run`; `since`, `until` |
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
    {"name": "analyst", "description": "Analyses data and information, identifies patterns, risks and conclusions.", "system": false, "models": ["ollama/llama3.1"], "sees_images": false}
  ],
  "providers": [
    {"name": "openai", "configured": false, "models": []},
    {"name": "ollama", "configured": true, "models": [{"ref": "ollama/llama3.1", "used_by": ["default", "planner", "analyst"], "circuit": "closed", "last_call": null}]}
  ]
}
```

The lists are shortened here. `last_call` is the outcome of the last real call to a model, and `null` when the backend has made none. The Planner, the Reviewer and the Guardian have `system: true`.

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

### Read a run

`GET /api/v1/runs/{run_id}` until `status` is `completed`, `failed` or `cancelled`. This run asked for a write, so the action is waiting for a person:

```json
{
  "id": "007753688c35…",
  "objective": "Add a note to contact c42: call back on Monday",
  "tenant_id": "acme",
  "conversation_id": null,
  "created_by": "key:7555dc0c35ed",
  "resumed_from": null,
  "attachments": [],
  "conversation_has_image_history": false,
  "status": "completed",
  "plan": {"tasks": [{"id": "t1", "agent": "analyst", "instruction": "…", "depends_on": []}]},
  "tasks": [
    {
      "id": "t1",
      "agent": "analyst",
      "instruction": "…",
      "depends_on": [],
      "status": "succeeded",
      "output": "The note for contact c42 is waiting for approval.",
      "error": null,
      "model": "ollama/fake-llm",
      "usage": {"prompt_tokens": 200, "completion_tokens": 40},
      "citations": [],
      "tool_calls": [
        {
          "id": "b581f11863a5…",
          "tool": "crm.add_note",
          "arguments": {"contact_id": "c42", "text": "Call back on Monday"},
          "arguments_withheld": false,
          "status": "pending_approval",
          "result": null,
          "result_withheld": false,
          "error": null,
          "approval_id": "428f81cfd0e0…",
          "started_at": "2026-12-23T14:34:02.921166Z",
          "finished_at": "2026-12-23T14:34:02.921148Z"
        }
      ],
      "attempts": 1,
      "retry_errors": [],
      "reused": false,
      "started_at": "2026-12-23T14:34:02.912901Z",
      "finished_at": "2026-12-23T14:34:02.926637Z",
      "latency_ms": 13.736
    }
  ],
  "output": "The note for contact c42 is waiting for approval.",
  "error": null,
  "review": {
    "verdict": {"approved": true, "summary": "complete", "issues": []},
    "model": "ollama/fake-llm",
    "usage": {"prompt_tokens": 100, "completion_tokens": 20},
    "image_content_checked": null
  },
  "guardian_findings": [],
  "planning_usage": {"prompt_tokens": 100, "completion_tokens": 20},
  "review_usage": {"prompt_tokens": 100, "completion_tokens": 20},
  "usage": {"prompt_tokens": 400, "completion_tokens": 80},
  "cost": {"currency": "USD", "amount": 0.00056, "priced_calls": 4, "unpriced_calls": 0},
  "citations": [],
  "approval_requests": ["428f81cfd0e0…"],
  "created_at": "2026-12-23T14:34:02.894787Z",
  "finished_at": "2026-12-23T14:34:02.932112Z",
  "trace_id": "2af5115cf651…"
}
```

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

Neither takes a body. `cancel` returns the run. `resume` returns a new run with `resumed_from`. Read [what resume repeats](execution-engine.md#resume) before you use it on a run that called tools.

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
  "id": "428f81cfd0e0…",
  "tool": "crm.add_note",
  "access": "write",
  "arguments": {"contact_id": "c42", "text": "Call back on Monday"},
  "agent": "analyst",
  "tenant_id": "acme",
  "run_id": "007753688c35…",
  "task_id": "t1",
  "status": "executed",
  "created_at": "2026-12-23T14:34:02.920899Z",
  "expires_at": "2026-12-24T14:34:02.920899Z",
  "decided_at": "2026-12-23T14:34:03.063420Z",
  "decided_by": "key:2e3e7ffc01c2",
  "reason": null,
  "result": "{\"status\": 201, \"body\": {\"id\": \"note-1\"}}",
  "error": null,
  "finished_at": "2026-12-23T14:34:03.069393Z",
  "notification": null,
  "run_has_images": false,
  "conversation_has_image_history": false,
  "image_labels": []
}
```

`status` is `pending`, `approved`, `rejected`, `expired`, `executed` or `failed`. **Approving can answer `200` with `status: "failed"`**: the decision was accepted and the tool did not succeed. `result` is text, and for a connector it is JSON in a string.

`reject` accepts `{"reason": "…"}` or no body.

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
| `403` | Key of another tenant, role without the permission, or agent not available to the tenant |
| `404` | Not found, **owned by another tenant**, or the feature is off |
| `409` | The state does not allow it: `run already completed`, `approval is executed, not pending`, a document still processing |
| `413` | Upload too large |
| `415` | Wrong content type |
| `422` | Invalid request: empty objective, unknown agent, missing tenant |
| `428` | Media notice not accepted |
| `429` | Too many runs, ingestions or media requests at once |
| `502`, `504` | Speech provider misconfigured, or timed out |
| `503` | Shutting down, not ready, or a storage is unavailable |

> [!NOTE]
> Outside the media routes, the published OpenAPI schema declares only the success and `422` responses. The table above lists what the backend returns. A client generated from the schema has to handle the others itself.
