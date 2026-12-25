# Agent governance

Who each agent is, who answers for it, what it may do and until when, and how
to stop it. Implemented in `backend/app/governance/` and enforced by the
orchestrator and the tool executor.

- [What it does](#what-it-does)
- [The agent registry](#the-agent-registry)
- [What is checked, and when](#what-is-checked-and-when)
- [Suspending an agent](#suspending-an-agent)
- [API](#api)
- [What is recorded](#what-is-recorded)
- [Known limitations](#known-limitations)

## What it does

| Part | Without `AGENT_REGISTRY_PATH` | With it |
|---|---|---|
| Suspending and reinstating agents | Yes | Yes |
| `GET /api/v1/agents` | Status, description and tools | Also the registration of each agent |
| Usage and cost by agent | Yes | Yes |
| Agents that may run | All (as limited by the tenant permissions) | Only the agents in the file, in their environments, until they expire |
| Tools of an agent | As in the tools file | Only those the file also grants |
| Documents, conversation messages and images handed to an agent | As before | Only those in its data scope |

All of it needs `RUNS_API_ENABLED=true`, which opens the database. The registry
is off by default: a deployment that does not set `AGENT_REGISTRY_PATH` keeps
working as before.

## The agent registry

A JSON file, read when the backend starts. Start from
[`backend/agents.example.json`](../backend/agents.example.json), which fits
[`backend/tools.example.json`](../backend/tools.example.json):

```bash
cp backend/agents.example.json infrastructure/compose/config/agents.json
# then set AGENT_REGISTRY_PATH=/config/agents.json and restart the backend
```

```json
{
  "agents": {
    "analyst": {
      "version": "1.0.0",
      "owner": "Sales operations",
      "organization": "Example Ltd",
      "purpose": "Analyses the sales pipeline and keeps CRM notes.",
      "environments": ["development", "production"],
      "expires_at": "2027-06-30T00:00:00Z",
      "data_scope": ["conversation"],
      "max_risk": "write",
      "grants": [
        {"tools": ["crm.find_contacts"]},
        {
          "tools": ["crm.add_note"],
          "arguments": {"contact_id": ["c42", "c43"]},
          "requires_approval": true,
          "expires_at": "2027-01-31T00:00:00Z"
        }
      ]
    }
  }
}
```

| Field | Meaning | Default |
|---|---|---|
| `version`, `owner`, `organization`, `purpose` | Who the agent is and who answers for it. Shown to every tenant that may use the agent, so they must hold nothing confidential. | required |
| `environments` | Where it may run, compared with `ENVIRONMENT`: `development`, `test`, `production`. | required |
| `expires_at` | When it stops running unless its owner renews it. With a time zone. | never |
| `data_scope` | What the platform hands it besides the objective and the results of earlier tasks: `documents` (searches of the tenant's documents), `conversation` (earlier messages), `images` (images given to the run). | nothing |
| `max_risk` | The riskiest class of tool it may call: `low_risk_read`, `sensitive_read` or `write`. A read that nobody classified counts as `sensitive_read`. | `low_risk_read` |
| `grants[].tools` | Tools it may call: names, or `<connector>.*`. | required |
| `grants[].arguments` | Argument name to the only values it may have. For a list argument, every item must be listed. | any value |
| `grants[].requires_approval` | A human must approve each of these calls, even when the approval policy would not ask. | `false` |
| `grants[].expires_at` | When the grant ends. | never |

**Deny by default.** With a registry, an agent that is not in the file does not
run, and an agent makes no tool call that none of its grants allows.

**It only narrows.** A tool call needs the tools file's grant, the tenant's
permission and a grant here. Nothing in the registry lifts an approval that the
approval policy asks for, the mandatory approval in runs that involve images,
or any check of the Guardian. When several grants allow a call, it needs
approval if any of them says so.

**Mistakes stop the backend at startup** instead of silently changing access:

- unknown agents, tools or keys, and repeated JSON keys;
- grants of tools the tools file does not give the agent, or above its `max_risk`;
- restrictions on arguments the tool does not have, on tools whose schema accepts
  unknown arguments, or next to a grant that makes them pointless;
- dates without a time zone;
- anything that looks like a credential.

An expired agent or grant does not stop the backend. The agent is refused, and
a warning is logged.

## What is checked, and when

Nothing is decided once and remembered. Each check reads the suspensions and
the clock again.

| Moment | Check |
|---|---|
| `POST /api/v1/runs` naming an agent | May it work now? If not, `403` with the reason. |
| Planning | Only agents that may work are offered to the Planner. |
| Before each task and each retry | May the agent work now? If not, the task fails and the run ends. |
| When the agent is done | The same. The result of an agent suspended or expired meanwhile is not used. |
| Each tool call | The agent, the grant, the risk, the grant's expiry and the argument values. |
| When a held call is approved, and before an action is sent again | All of it again, right before the call runs, with the tenant, the requester's API key, the tool's configuration and the Guardian (see [execution-recovery.md](execution-recovery.md#what-is-checked-when-the-action-happens)). |
| When a run that waited for a person goes on | May the agent work now, and may it still be given the data its saved conversation holds? |
| Before documents, conversation messages or images are handed over | The data scope. |

If the suspensions cannot be read, no agent works (`policy_unavailable`).

Each refusal has a code, kept in the audit log. The model is told why a tool
call was refused, but never which values would have been allowed.

| Code | Meaning |
|---|---|
| `agent_suspended` | Suspended for the tenant or for everyone. |
| `agent_not_registered` | The registry does not define the agent. |
| `agent_expired` | The registration expired. |
| `agent_environment` | Not registered for this environment. |
| `policy_unavailable` | The suspensions could not be read. |
| `tool_not_granted` | No grant covers the tool. |
| `tool_risk` | The tool is above the agent's `max_risk`. |
| `grant_expired` | The grants that cover the tool expired. |
| `argument_not_allowed` | An argument has a value no grant allows. |
| `agent_data_scope` | `POST /api/v1/runs` with images, for agents that can see images but are not registered for them. |

## Suspending an agent

Suspension is the kill switch. It works with or without a registry, and counts
from the next check on, in a server that is already running.

A tenant's administrator suspends an agent for that tenant, on the agent's page in
the [Control Center](frontend.md) or with the API:

```bash
curl -X POST localhost:8000/api/v1/agents/analyst/suspend "${H[@]}" \
  -H 'Content-Type: application/json' -d '{"reason": "wrong notes in the CRM"}'
curl -X POST localhost:8000/api/v1/agents/analyst/reinstate "${H[@]}"
```

The operator suspends it for one tenant or for all of them, on the command line
(in the backend container, or from `backend/` with the same `SQLITE_PATH`):

```bash
python -m app.security agents suspend analyst --all-tenants --reason "incident 42"
python -m app.security agents list
python -m app.security agents reinstate analyst --all-tenants
```

No tenant can lift a suspension the operator made for every tenant.

A model or tool call that was already sent is not interrupted, but nothing the
agent returns afterwards is used. Approving a held call of a suspended agent
does not run it: the request ends as `failed`, and so does the run that waited.
After the agent is reinstated, the run can be resumed: the agent is told that the
call was refused, and may ask for it again.

## API

| Method | Path | Permission | Purpose |
|---|---|---|---|
| `GET` | `/api/v1/agents` | `agents:read` (`viewer` and above) | The agents the tenant may use: registration, status and tools. |
| `GET` | `/api/v1/agents/{name}` | `agents:read` | One agent. |
| `POST` | `/api/v1/agents/{name}/suspend` | `agents:manage` (`admin`) | Suspend it for this tenant, with a `reason` of 1 to 500 characters. Suspending it again changes nothing. |
| `POST` | `/api/v1/agents/{name}/reinstate` | `agents:manage` | Lift that suspension. `409` when there is none, or when only the operator can lift it. |

`status` is `active` or one of the `agent_*` and `policy_unavailable` codes above.
The answer leaves out what one tenant must not learn: the values an argument is
limited to (only the argument's name is given), tools of other tenants, and why
the operator suspended an agent for everyone.

## What is recorded

- **Tasks** carry `agent_version` and `agent_revision`: which definition of the
  agent did the work. The revision is a fingerprint of the definition, so the
  same content always has the same one.
- **Approval requests** carry the same two fields, from the moment of the request.
- **Tool calls** refused by the policy carry the code in `denied_by`.
- **Definitions.** Every definition the backend was started with is kept in the
  `agent_revisions` table. `python -m app.security agents revisions [<agent>]`
  prints them, so the revision of an old run can be looked up. A definition that
  changed without a new `version` is logged as a warning.
- **Usage.** `GET /api/v1/usage?group_by=agent` gives tokens and cost by agent,
  with the Planner and the Reviewer apart.
- **Audit events.** `agent.registered`, `agent.suspended`, `agent.reinstated` and
  `agent.denied`. `tool.called` events carry the agent's revision and, when the
  policy refused the call, the code.

## Known limitations

- **Agents are the built-in ones.** The registry gives them an identity and a
  policy. It does not create agents or change their prompts or models, and the
  revision does not cover those.
- **The Planner, the Reviewer and the Guardian are not in the registry.** They
  cannot be suspended or limited here. They call no tools.
- **The data scope limits sources, not information.** It decides what the platform
  hands an agent. It does not follow data: the Planner still reads the
  conversation, and the result of one task, which is given to the tasks that
  depend on it, can repeat what its agent read.
- **Argument limits are exact values** of the tool's top-level arguments. There are
  no patterns, ranges or limits inside nested objects.
- **The Browser agent's reach** is still set by `BROWSER_ALLOWED_DOMAINS` alone.
- **Changes to the file need a restart.** To stop an agent at once, suspend it.
- **Suspensions cover agents**, not single tools, grants or runs.
- **Events without a tenant** (`agent.registered`, and suspensions for every tenant)
  are not in `GET /api/v1/audit`, which only shows a tenant's own. They are in the
  `koreai.audit` log lines and in the database.
- **The Control Center** shows the registration and suspends for one tenant. It does
  not edit the registry, and suspending for every tenant takes the command line.
