# Execution, approvals and recovery

What happens to an action an agent asks for: how it is recorded, when it may be
sent again, how a run waits for a person and goes on, and what is guaranteed
when something fails halfway. Implemented in `backend/app/tools/operations.py`
(the journal), `executor.py` and `approvals.py`, and in
`backend/app/orchestration/engine.py`.

Everything here is implemented and tested, except what
[Known limitations](#known-limitations) says is not.

- [What is guaranteed](#what-is-guaranteed)
- [The life of a run](#the-life-of-a-run)
- [Operations and their states](#operations-and-their-states)
- [When an action is sent again](#when-an-action-is-sent-again)
- [Human approval](#human-approval)
- [What is checked when the action happens](#what-is-checked-when-the-action-happens)
- [Resuming a run](#resuming-a-run)
- [After a restart](#after-a-restart)
- [Settling an action in doubt](#settling-an-action-in-doubt)
- [API](#api)
- [Settings](#settings)
- [What is recorded](#what-is-recorded)
- [Upgrading and going back](#upgrading-and-going-back)
- [Known limitations](#known-limitations)

## What is guaranteed

An **action** is a tool call that can change something outside the platform
(`access: write`), or any call that a person had to approve.

| Situation | Guarantee |
|---|---|
| The service does not accept idempotency keys | The action is sent **at most once**. When nobody can tell whether it happened, it is not sent again: a person checks. |
| The service accepts them, and its operation declares `idempotency` | The action may be sent up to `TOOL_IDEMPOTENT_ATTEMPTS` times, always with the same key. It takes effect once **if the service keeps its promise**. |
| A decision on an approval | Takes effect once, whoever and however many decide at the same time. |
| `POST /api/v1/runs` with an `Idempotency-Key` header | One run per key and caller, with `MEMORY_ENABLED=true`. Without it, until the server restarts. |

**This is not exactly-once execution.** Between the moment a request leaves and
the moment its answer is written to the database there is a gap that no local
record can close. A server that stops in that gap cannot know whether the
service acted. The platform says so (`needs_review`) instead of guessing.

Reads that nobody had to approve are not recorded as operations, and can be
made again.

## The life of a run

```mermaid
stateDiagram-v2
    [*] --> planning
    planning --> running
    running --> waiting: no task can go on without a person
    waiting --> running: approved, rejected, expired, revoked or resolved
    running --> reviewing
    reviewing --> completed
    planning --> failed
    running --> failed
    waiting --> failed: may no longer go on
    reviewing --> failed
    running --> cancelled
    waiting --> cancelled
    failed --> [*]
    cancelled --> [*]
    completed --> [*]
```

A task whose tool call needs a person saves its conversation with the model and
stops at that call. Tasks that do not depend on it go on. When none can, the run
is `waiting`, and `waiting_for` lists what for:

| `waiting_for[].reason` | Who does what |
|---|---|
| `approval` | Someone approves or rejects the call (`/api/v1/approvals`, or Slack). |
| `review` | Someone checks whether an action happened, and says so (`/api/v1/operations`). |

A waiting run holds no agent slot, does not count against `RUNS_API_MAX_ACTIVE`
or `RUNS_MAX_ACTIVE_PER_TENANT`, and the wait does not count against
`RUN_TIMEOUT_SECONDS`. Once the calls of a task are settled, **the same run goes
on by itself** from that call: the model gets the outcome and says what comes
next. Tasks that were done are not done again. Cancelling a waiting run
withdraws what it asked for.

## Operations and their states

Each action has one record, in the `tool_operations` table. It is written to
disk **before** the tool runs, and again with what came of it. If it cannot be
written, the tool does not run.

```mermaid
stateDiagram-v2
    [*] --> not_started
    not_started --> in_progress: claimed by one caller
    not_started --> cancelled: rejected, expired, revoked, refused, run ended
    in_progress --> completed
    in_progress --> failed_no_effect
    in_progress --> unknown: no usable answer, or the server stopped
    unknown --> in_progress: same key, only if the service recognises it
    unknown --> needs_review
    needs_review --> completed: a person says it was done
    needs_review --> failed_no_effect: a person says it was not
    cancelled --> not_started: a resumed run asks again, after run ended only
    completed --> [*]
    failed_no_effect --> [*]
```

| State | Meaning | Sent again? |
|---|---|---|
| `not_started` | Recorded. Nothing was sent. May wait for an approval. | Not yet sent |
| `in_progress` | Being sent, by one caller. | No |
| `completed` | Done. | Never |
| `failed_no_effect` | It failed, and certainly changed nothing. | Not this one. The model may ask for a new action. |
| `unknown` | Sent, and nobody can tell whether it happened. | Only with the same key, to a service that recognises it |
| `needs_review` | The same, and the platform can do nothing more by itself. | No. A person says what happened. |
| `cancelled` | Never sent. `cancelled_because` says why. | Only after `run_ended`, by the run that resumes it, through every check again |

**Its name.** An operation is named by where it stands: the first run of the
chain, the task, and the position of the call in the task's conversation. A
retry, a resumed run or a restart makes the same call under the same name, finds
the record, and gets the recorded outcome instead of a second action. Starting
one is a compare-and-set, so of several callers at once only one sends it.

The same action (same tool and same arguments) asked for again **under another
name in the same run** is refused while the first is in doubt, and after a
person rejected it.

### How a failure is classified

| What happened (REST connectors) | State |
|---|---|
| The request could not be built, the host was refused, or no connection was made | `failed_no_effect` |
| The service answered 4xx, except 408 | `failed_no_effect` |
| Success, but the answer is larger than `max_response_bytes` | `completed`, without the answer |
| Time limit, connection lost after it was made, 3xx, 408, 5xx | `unknown` |

`slack.post_message` follows the same rule: errors with which Slack refuses a
message changed nothing, and any other failure is unknown. An error a tool did
not foresee is always unknown for a tool that can write.

## When an action is sent again

Only when **all** of these hold. Otherwise it goes to a person.

1. Its operation declares `idempotency` in the tools file.
2. The outcome is `unknown`.
3. The key is still within `valid_for_seconds` of the **first** time it was sent.
4. It was sent fewer than `TOOL_IDEMPOTENT_ATTEMPTS` times (3 by default).
5. The configuration of the tool did not change since.
6. Every check in [What is checked when the action happens](#what-is-checked-when-the-action-happens)
   still passes.

Declare it only for a service whose documentation says that it recognises a
repeated key and for how long:

```json
{
  "name": "create_order",
  "description": "Create an order.",
  "method": "POST",
  "path": "/orders",
  "idempotency": {"header": "Idempotency-Key", "valid_for_seconds": 86400, "quoted": false},
  "input_schema": {"type": "object", "properties": {}, "additionalProperties": false}
}
```

`header` is `Idempotency-Key` unless the service uses another. `quoted` sends the
key as a quoted string, as the
[IETF draft](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/)
of that header asks. The key is the id of the operation. Declaring it for a
service that ignores the header **can repeat actions**: the platform takes the
declaration's word for it.

For services without keys, the policy is: record first, send once, never repeat
a doubt, and let a person look. Slack is one of them.

## Human approval

```mermaid
sequenceDiagram
    participant M as Agent
    participant X as Tool executor
    participant J as Journal (SQLite)
    participant P as Person
    participant S as External service
    M->>X: call
    X->>X: grant, policy, schema, Guardian
    X->>J: operation not_started and approval pending
    X-->>M: pending_approval, the run waits
    P->>X: approve
    X->>X: every check again, now
    X->>J: claim (compare-and-set, on disk)
    X->>S: the stored call, once
    S-->>X: answer
    X->>J: outcome
    X-->>M: the same run goes on with the outcome
```

| Decision or event | The call | The run |
|---|---|---|
| Approved | Runs once, with exactly the stored arguments | Goes on with the result |
| Approved, but no longer allowed | Does not run. The approval ends `failed`, with the reason | Goes on with that, unless its agent or its requester may do nothing any more: then it fails |
| Rejected | Does not run | Goes on: the model is told that a person said no |
| Revoked (`POST /approvals/{id}/revoke`) | Does not run | Goes on, told that the request was withdrawn |
| Expired (`TOOL_APPROVAL_TTL_SECONDS`) | Does not run | Goes on, told that nobody decided in time |
| Approved, outcome unknown | Is not repeated. The approval ends `failed` with `outcome_unknown: true` | Waits for a person to check |
| The run failed or was cancelled | Does not run. The approval ends `revoked` | Is over |

Approving, rejecting or revoking a request that is no longer pending answers
`409`. With `TOOL_APPROVAL_SECOND_PERSON=true`, whoever started or resumed the
run cannot approve what it asks for (`403`). They can still reject or revoke it. The
same goes for a request made before an upgrade that does not say who asked.

**An approval is not a permission.** It says that a person agrees with this one
call. It never lets the agent do what it may not do at that moment.

## What is checked when the action happens

The checks made when the call was asked for are made again right before it is
sent: when it is approved, and before each new attempt.

| Check | Stops the action when |
|---|---|
| Tool | It no longer exists, or its configuration changed after the request |
| Arguments | They are not the ones that were approved, or no longer fit the schema |
| Grant (tools file) | The agent lost it |
| Agent policy | The agent is suspended or expired, or its grant ended or does not allow these arguments (see [agent-governance.md](agent-governance.md)) |
| Tenant | It may no longer use the tool or the agent |
| Requester | The API key that started or resumed the run was revoked or expired |
| Guardian | It finds a credential or a blocked pattern in the arguments |

Before a run goes on, its agent, its tenant, its requester and the data that the
saved conversation holds (documents, earlier messages, images) are checked as
well. A later task whose agent may no longer be given the images of the run fails
instead of getting them. The progress of one agent or tenant is never given to
another.

## Resuming a run

`POST /api/v1/runs/{id}/resume` starts a new run from a `failed` or `cancelled`
one. Tasks that succeeded are reused. A task that was calling tools goes on from
its last saved call, and its actions keep their names, so:

- what was done is not done again, and the model gets the recorded result;
- what was never sent goes through every check, and may ask for approval again;
- what is in doubt makes the new run wait for a person.

It answers `409` for a run that is not over, that completed, that stopped before
it had a plan, that was already resumed (`resumed_by`), or whose task may have
changed something and left no progress to go on from. That last case is for runs
from before progress was saved: starting them over could repeat what they did.

## After a restart

| What the server was doing when it stopped | On the next start |
|---|---|
| Nothing: the run waited for a person | It still waits |
| A task was working | The run is `failed` (`interrupted`) and can be resumed |
| An approved call had not started | It runs, after every check, unless its deadline passed |
| An action was being sent | `needs_review`, or sent again with its key when the rules above allow it |
| A call was decided and the run had not gone on | The run goes on |

An orderly shutdown (SIGTERM) waits `SHUTDOWN_GRACE_SECONDS` for work in
progress, and gives an interrupted action a moment to answer, so its outcome is
known more often. Every 30 seconds the server also expires requests that nobody
decided and goes on with runs whose calls are settled.

## Settling an action in doubt

In the [Control Center](frontend.md#executions-that-wait), choose *Say what
happened* on the action. With the API:

1. `GET /api/v1/operations?status=needs_review` lists them, with the tool, the
   arguments, the run and the time.
2. Look in the external system.
3. Say what happened:

```bash
curl -X POST localhost:8000/api/v1/operations/$OPERATION/resolve "${H[@]}" \
  -H 'Content-Type: application/json' \
  -d '{"outcome": "done", "note": "the note is on the contact"}'
```

`done` or `not_done`. **Nothing is sent**: this records what a person found, and
the run that waits goes on with it. After `not_done` the model may ask for the
action again, as a new one that goes through every check and approval.

## API

| Method | Path | Permission | Purpose |
|---|---|---|---|
| `POST` | `/api/v1/runs` | `runs:write` | Accepts `Idempotency-Key`. The same key and request answer with the first run and `Idempotent-Replayed: true`; the same key with another request answers `422`. |
| `POST` | `/api/v1/runs/{id}/resume` | `runs:write` | See [Resuming a run](#resuming-a-run). |
| `POST` | `/api/v1/approvals/{id}/approve`, `/reject` | `approvals:decide` | Decide. `409` when no longer pending. |
| `POST` | `/api/v1/approvals/{id}/revoke` | `approvals:decide` | Withdraw a pending request, with a `reason`. |
| `GET` | `/api/v1/operations` | `tools:read` | The tenant's operations, newest first. Filters: `status`, `run_id`, `limit`. |
| `GET` | `/api/v1/operations/{id}` | `tools:read` | One, with every change of state (`events`). |
| `POST` | `/api/v1/operations/{id}/resolve` | `approvals:decide` | Say what became of an action in doubt. `409` when it is not in doubt. |

Another tenant's operations and approvals answer `404`.

## Settings

| Variable | Meaning | Default |
|---|---|---|
| `TOOL_APPROVAL_SECOND_PERSON` | `true`: whoever started or resumed a run cannot approve what it asks for. Needs `AUTH_MODE=api_keys`; the backend refuses to start otherwise. | `false` |
| `TOOL_IDEMPOTENT_ATTEMPTS` | Most times one action is sent to a service that recognises keys. `1` never sends again. | `3` |
| `TOOL_APPROVAL_TTL_SECONDS` | How long a request stays open. | `86400` |
| `MEMORY_ENABLED` | `true` keeps runs and their progress in the database. Without it, a run that waits does not outlive the server, although its approvals and operations do. | `false` |

## What is recorded

- **Audit**: `run.waiting`, `run.continued`, `approval.approved`, `.rejected`,
  `.revoked`, `.expired`, `.refused`, `tool.called` (with `operation_id`),
  `operation.needs_review`, `operation.resolved`.
- **Journal**: every change of state of each operation, with the time, the
  attempt and who caused it (`tool_operation_events`, only ever added to).
- **Metrics**: `koreai_operations_in_doubt_total{tool}`. Alert on it: each one
  needs a person.

The operation keeps the arguments and the result the model saw, as approvals and
runs already do. Audit events, logs, traces and metrics hold neither.

## Upgrading and going back

For a server that ran `main` from before runs could wait
([#30](https://github.com/kauand3v/startIN/pull/30), December 2026). The
database is updated when the server starts. Tables and columns are only added.
Every statement here was checked on 25 December 2026 by hand, with the real
server of both versions on one database, and a simulated model and application.

### What changes for a client of the API

| Before | Now | What to do |
|---|---|---|
| A run ended while its approval was still open | It is `waiting` until somebody decides, or until the request expires (`TOOL_APPROVAL_TTL_SECONDS`, 24 hours) | A run is over when it is `completed`, `failed` or `cancelled`. Do not take `waiting` for an error, and do not start the run again because it takes long |
| Approving sent the action, and the run had ended without it | The same run goes on with the outcome | Do not start a second run for the next step: it would happen twice |
| An action without an answer was `failed` | The tool call is `unknown`, and the run waits with the reason `review` | Do not repeat it yourself. [Settle it](#settling-an-action-in-doubt) |
| A run could be resumed several times | Once. After that, `409` and `resumed_by` | Resume the newest run of the chain |
| `approval_requests` still named a request after it was decided | It names only those still open | Read the outcome from `tasks[].tool_calls` |

New values, for a client that checks them against a list: `waiting` for runs and
tasks, `unknown` for tool calls, `revoked` for approvals.

### Before you upgrade

1. Let the runs in progress finish. One that the upgrade interrupts, or that
   failed or was cancelled before it, can be resumed afterwards only if none of
   its tasks may have changed something. Otherwise the answer is `409`, because
   the earlier version left no progress to go on from.
2. Make a [backup](deployment.md#backups).

Approvals that were open before the upgrade can still be decided, and send their
action once. Their run had already ended and stays as it was: the outcome is on
the approval, not in the run's output.

### Going back to an earlier version

**Restore the backup you made before the upgrade.** That is the only way back
without side effects. What happened since is not in it, also not the record of
actions that were sent.

Going back on the same database works only in part, because the earlier code
does not know the new values:

| In the database | The earlier version |
|---|---|
| A `waiting` run, or an ended run with an `unknown` tool call | Answers `500` for that run **and for the list of runs** of its tenant |
| A `revoked` approval | Answers `500` for that approval **and for the list of approvals** of its tenant |
| A suspended agent, or an agent registry | Ignores both. **The agent works again** |

So if you have to: settle what is in doubt and **approve or reject** what is
open, and wait until the runs have ended. Do not cancel the waiting runs.
Cancelling revokes their approvals, and a run that failed with an open request
has revoked it too. If it does not work, start the newer version again: as long as
nobody decided anything in the earlier one, the waiting runs still wait.

## Known limitations

- **No exactly-once in external systems.** See [What is guaranteed](#what-is-guaranteed).
- **4xx means "nothing happened"** because HTTP says so. A service that acts and
  then answers 4xx breaks this.
- **One server process per database.** On start, whatever is `in_progress` is
  taken as interrupted. A second server on the same file would be wrong about
  the first one's work.
- **A run that was working when the server crashed is resumed by a person**, not
  automatically.
- **Reads can be made again** by a retry or a resumed run.
- **The same person with two identities** (an API key and a Slack account, or two
  keys) is not recognised as one by `TOOL_APPROVAL_SECOND_PERSON`.
- **Waiting runs that go on can exceed the limits of active runs** for a while.
- **Nothing is deleted automatically**: operations stay, and so does the progress
  of runs that failed. Deleting a conversation deletes the progress of its runs.
- **Runs that a shutdown stopped do not tell their Slack thread.**
- **The Control Center lists only the actions in doubt.** For every operation, with
  each change of its state, use the API.
