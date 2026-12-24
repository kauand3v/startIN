# Governance

What agents may do, who decides, and what is recorded. startIN treats every action outside the platform as something that has to be allowed by configuration and, by default, confirmed by a person.

- [The model in one picture](#the-model-in-one-picture)
- [Tools and where they come from](#tools-and-where-they-come-from)
- [Grants](#grants)
- [Tenant permissions](#tenant-permissions)
- [What happens to a tool call](#what-happens-to-a-tool-call)
- [Human approval](#human-approval)
- [Approvals and the run](#approvals-and-the-run)
- [Runs that involve images](#runs-that-involve-images)
- [The Guardian](#the-guardian)
- [Roles](#roles)
- [Audit log](#audit-log)
- [Limits](#limits)

## The model in one picture

Six independent controls stand between a model's request and an effect in another system. Each one can only make access narrower.

```mermaid
flowchart LR
    M["Model asks<br/>for a tool"]:::agent --> A["1 · Agent grant<br/>tools file"]:::guard
    A --> B["2 · Tenant permission<br/>tenants file"]:::guard
    B --> C["3 · JSON Schema<br/>of the arguments"]:::guard
    C --> D["4 · Guardian<br/>on the arguments"]:::guard
    D --> E["5 · Approval<br/>by a person"]:::guard
    E --> F["6 · Fixed host, method<br/>and path"]:::guard
    F --> X["Business system"]:::ext

    classDef agent fill:#B7F36B,stroke:#111214,color:#111214
    classDef guard fill:#FF765E,stroke:#111214,color:#111214
    classDef ext fill:#7774E8,stroke:#111214,color:#111214
```

Nothing is allowed by default. With `TOOLS_ENABLED=false`, or without a grant, agents have no tools at all.

## Tools and where they come from

| Source | Tools | Access |
|---|---|---|
| **REST connectors** in the tools file | `<connector>.<operation>`, one per declared operation | `GET` is a read and every other method a write, unless the operation declares `access` itself. |
| **Slack**, when `SLACK_BOT_TOKEN` and `SLACK_ALLOWED_CHANNELS` are set | `slack.read_messages`, `slack.post_message` | Read, write |
| **Sandbox**, when `SANDBOX_ENABLED` is on | `sandbox.run_python` | Read. No network, no host files, new container per call. |

A connector is one external application. The operator fixes its address, credentials, methods and paths in a JSON file (`TOOLS_CONFIG_PATH`). **The model only fills in the arguments.**

```json
{
  "connectors": [
    {
      "name": "crm",
      "description": "Company CRM: contacts and notes",
      "base_url": "https://crm.example.com/api/v1",
      "auth": {"type": "bearer", "secret_env": "CRM_API_TOKEN"},
      "operations": [
        {
          "name": "add_note",
          "description": "Add a note to a contact.",
          "method": "POST",
          "path": "/contacts/{contact_id}/notes",
          "input_schema": {
            "type": "object",
            "properties": {
              "contact_id": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,64}$"},
              "text": {"type": "string", "minLength": 1, "maxLength": 2000}
            },
            "required": ["contact_id", "text"],
            "additionalProperties": false
          }
        }
      ]
    }
  ],
  "permissions": {"analyst": ["crm.*"]},
  "requires_approval": {}
}
```

The complete example is [`backend/tools.example.json`](../backend/tools.example.json).

- Credentials are named, never written: `secret_env` points to an environment variable or its `_FILE` form. A tools file that contains something shaped like a credential is refused at startup.
- Hosts must resolve to public addresses unless the connector sets `allow_private_network`. Credentials travel only over `https` unless it sets `allow_insecure_http`.
- Path arguments are percent-encoded, `.` and `..` are refused, and redirects are not followed.

## Grants

`permissions` maps an agent to the tools it may call, by name or as `<connector>.*`. An agent that is not listed has none. A grant that matches no tool stops the backend at startup, so a typo cannot pass unnoticed.

Agents see only the tools granted to them, and the Planner reads the same list when it chooses who does what.

## Tenant permissions

Optional. `TENANT_PERMISSIONS_PATH` names a JSON file that narrows agents, tools and media per tenant:

```json
{
  "default": {"agents": "*", "tools": []},
  "tenants": {
    "acme": {"agents": ["researcher", "analyst", "creative"], "tools": ["crm.*"]},
    "globex": {"agents": ["researcher"], "tools": ["crm.find_contacts"], "modalities": []}
  }
}
```

- A tool runs only if **both** the agent's grant and the tenant's permission allow it. The file never widens a grant.
- `default` applies to tenants that are not listed. **Without a `default`, unlisted tenants may use everything.** Set it to `{"agents": [], "tools": []}` to allow only the tenants you list.
- `modalities` limits which media a tenant may send (`audio`, `image`).
- The Planner, the Reviewer and the Guardian always run. They cannot be switched off per tenant.

## What happens to a tool call

```mermaid
flowchart TD
    REQ["Agent requests a tool call"]:::agent --> PERM{"Granted to this agent and<br/>allowed for this tenant?"}:::guard
    PERM -- no --> DENY["denied<br/>the model gets the reason"]
    PERM -- yes --> SCHEMA{"Arguments match<br/>the JSON Schema?"}:::guard
    SCHEMA -- no --> DENY
    SCHEMA -- yes --> GARG{"Guardian: no credentials,<br/>no blocked patterns?"}:::guard
    GARG -- no --> DENY
    GARG -- yes --> APPROVE{"Needs a person?"}:::guard
    APPROVE -- yes --> HOLD["pending_approval<br/>stored, NOT executed"]:::data
    APPROVE -- no --> EXEC["Execute within<br/>TOOL_TIMEOUT_SECONDS"]:::core
    EXEC --> GRES{"Guardian:<br/>result clean?"}:::guard
    GRES --> BACK["Result capped at<br/>TOOL_MAX_RESULT_CHARS,<br/>returned to the model"]
    DENY --> BACK
    HOLD --> BACK
    HOLD -.-> DECIDE["A person decides<br/>API or Slack"]
    DECIDE -. approve .-> RECHECK["All checks again,<br/>then sent at most once"]:::core

    classDef core fill:#111214,stroke:#B7F36B,color:#E9E7DF
    classDef agent fill:#B7F36B,stroke:#111214,color:#111214
    classDef guard fill:#FF765E,stroke:#111214,color:#111214
    classDef data fill:#E9E7DF,stroke:#111214,color:#111214
```

Each call leaves a record on its task with the tool, arguments, status, result or error, and times:

| `tool_calls[].status` | Meaning |
|---|---|
| `executed` | The tool ran. |
| `failed` | It ran or was attempted, and returned an error or timed out. A write that timed out may still have happened. |
| `denied` | Refused before it ran. Nothing happened. |
| `pending_approval` | Stored for a person. Nothing happened. |

Arguments or results that the Guardian blocks are withheld from the record too (`arguments_withheld`, `result_withheld`).

## Human approval

By default a **write** needs approval and a **read** does not. `requires_approval` in the tools file changes it per tool: `true` always asks, `false` never does. Setting `false` on a write is an explicit decision to let agents act alone.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> pending: call held
    pending --> approved: approve
    pending --> rejected: reject
    pending --> expired: nobody decided in time
    approved --> executed: tool succeeded
    approved --> failed: tool or a check failed
    executed --> [*]
    failed --> [*]
    rejected --> [*]
    expired --> [*]
```

What the request shows: the tool, its exact arguments, the agent, the run and task, when it expires, and whether images were involved.

**Who can decide**

- Through the API: keys with the `approver` or `admin` role.
- Through Slack buttons: the users in `SLACK_APPROVER_IDS`.

**What approving does.** The grant, the tenant's permission, the schema and the Guardian are checked again, then the call is sent, at most once, with the stored arguments. The decision is a compare-and-set on the stored status, so two people pressing approve at the same time send it once. The second one gets `409`.

**Expiry.** A request nobody decides expires after `TOOL_APPROVAL_TTL_SECONDS` (24 hours).

**Interrupted execution.** If the backend stops while an approved call is running, the request is marked `failed` at the next start with a note that the action may or may not have happened. startIN does not try it again.

```bash
curl "localhost:8000/api/v1/approvals?status=pending" -H "Authorization: Bearer $APPROVER_KEY"
curl -X POST "localhost:8000/api/v1/approvals/$APPROVAL_ID/approve" -H "Authorization: Bearer $APPROVER_KEY"
curl -X POST "localhost:8000/api/v1/approvals/$APPROVAL_ID/reject" -H "Authorization: Bearer $APPROVER_KEY" \
  -H "Content-Type: application/json" -d '{"reason": "Wrong contact"}'
```

## Approvals and the run

**A run never waits for a person.** The agent is told the action awaits approval, finishes its task, and the run ends with the request listed in `approval_requests`. An open approval therefore cannot hold a slot or time a run out.

The other side of that choice: **approving executes the action and does not continue the run.** Its result is on the approval, not in the run's output. If the next step depends on it, start another run. Runs that pause and continue after a decision are [in progress](roadmap.md#governance).

## Runs that involve images

An image can carry written instructions that no check here can see. So in a run given images, and in **every other run of its conversation**, only reads classified as low risk run alone. Writes, sensitive reads and tools nobody classified wait for a person. `requires_approval: false` does not lift this.

A connector's read is low risk only when the tools file says `"read_risk": "low"`. A read marked `sensitive`, or not marked at all, is held in these runs. `GET /api/v1/tools` reports the `risk` of each tool.

## The Guardian

A rule-based checker that makes no model call, so its decisions are predictable and a prompt cannot argue with them.

| It checks | When | On a match |
|---|---|---|
| Objectives: length and blocked patterns | Before any model call | The run fails |
| Task outputs and cited passages: credentials and blocked patterns | Before another agent or the caller gets them | The output is dropped and the task fails |
| Tool arguments: same | Before the call runs or is held, and again on approval | The call is refused |
| Tool results: same | Before the model sees them | The result is withheld |
| Audio transcripts, and text read from images | Before they are returned or a model gets the image | Blocked |

It recognises credentials of AWS, GitHub, OpenAI, Anthropic, Slack and Google, startIN's own API keys, private keys, and any regular expression in `GUARDIAN_BLOCKED_PATTERNS`. A finding names the rule and never the text. The rules are the same for every tenant.

It finds **patterns**. It does not understand intent, and it does not detect prompt injection.

## Roles

Each API key belongs to one tenant and has one of four fixed roles.

| Permission | `viewer` | `member` (default) | `approver` | `admin` |
|---|:-:|:-:|:-:|:-:|
| Read runs, conversations, documents, tools, approvals and attachments | ✓ | ✓ | ✓ | ✓ |
| Start, cancel and resume runs. Write conversations, documents and attachments. | | ✓ | ✓ | ✓ |
| Decide approvals | | | ✓ | ✓ |
| Read the audit log and usage | | | | ✓ |

Every route declares the permission it needs, and `tests/test_rbac_api.py` fails if one does not. Keys are created, listed and revoked only on the [command line](security.md#api-keys).

Roles limit **people and clients**. Grants limit **agents**. A `member` who cannot decide approvals can still start a run whose agent performs any tool configured with `requires_approval: false`.

## Audit log

An append-only record in SQLite, also written as JSON lines on the `koreai.audit` logger. Each event has the time, tenant, actor, action, target, outcome and request id.

| Area | Actions |
|---|---|
| Access | `auth.failed`, `access.denied`, `api_key.created`, `api_key.revoked` |
| Runs | `run.created`, `run.cancelled`, `run.resumed`, `run.limit_exceeded` |
| Tools | `tool.called`, `approval.approved`, `approval.rejected` |
| Data | `document.uploaded`, `document.deleted`, `conversation.created`, `conversation.deleted` |
| Media | `consent.*`, `audio.*`, `attachment.*`, `media.temp_swept` |

Prompts, outputs, tool arguments, results and file names are never stored in it. An `admin` key reads its tenant's events with `GET /api/v1/audit`. Expired approvals are not audited as such, because nobody acted.

## Limits

- The agent grants, the tool list and the approval rules are files read at startup. Changing them needs a restart.
- One approval decides one call. There are no multi-person approvals, thresholds or schedules.
- Slack users are not linked to API keys or roles.
- With the shared development key, decisions are recorded as `shared-key`, which does not identify a person.
- The four roles are fixed.
- An approval cannot be revoked after it was given.
