# Execution engine

What keeps a run inside its limits, and what happens when something goes wrong. The code is `backend/app/orchestration/engine.py`. For the flow of a run, see [Orchestration](orchestration.md). For what is guaranteed about the actions of a run, state by state, see [Execution, approvals and recovery](execution-recovery.md).

- [Limits](#limits)
- [Failures and what follows](#failures-and-what-follows)
- [Automatic retries](#automatic-retries)
- [Waiting for a person](#waiting-for-a-person)
- [Cancel](#cancel)
- [Resume](#resume)
- [Persistence and restarts](#persistence-and-restarts)
- [Observing a run](#observing-a-run)
- [Known limits](#known-limits)

## Limits

| Limit | Setting | Default | When it is reached |
|---|---|---|---|
| Runs in flight, all tenants | `RUNS_API_MAX_ACTIVE` | 10 | New runs get `429` |
| Runs in flight, one tenant | `RUNS_MAX_ACTIVE_PER_TENANT` | none | That tenant gets `429` |
| Tasks running at once, **all runs together** | `MAX_PARALLEL_AGENTS` | 5 | Further tasks wait for a slot |
| Tasks in a plan | `MAX_PLAN_TASKS` | 8 | The plan is invalid |
| Time per task attempt | `AGENT_TASK_TIMEOUT_SECONDS` | 120 | The task fails |
| Time per run, without the time spent waiting for a person | `RUN_TIMEOUT_SECONDS` | 600 | The run fails |
| Tokens per run | `RUN_MAX_TOKENS` | none | Tasks not yet started are skipped and the run fails |
| Tool calls per task | `TOOL_MAX_CALLS_PER_TASK` | 5 | Further calls are refused |
| Time per tool call | `TOOL_TIMEOUT_SECONDS` | 30 | A read fails and the task goes on. A write [may have happened](#waiting-for-a-person) |
| Trace spans per run | `TRACE_MAX_SPANS` | 500 | Further spans are not recorded |

The token budget is checked between steps: after planning, before each task starts, before a retry and before the review. A step that is already running finishes, so a run can end somewhat over its budget.

A run that waits for a person is not in flight. It holds no slot and does not count against the limits of runs.

Because task slots are shared by every run, waiting for a slot counts towards the run's time limit. Raise `MAX_PARALLEL_AGENTS` together with `RUNS_API_MAX_ACTIVE`.

A run stopped by its time or token limit is logged, counted in the metrics and audited as `run.limit_exceeded`.

## Failures and what follows

| What fails | Result |
|---|---|
| Objective blocked by the Guardian | Run `failed` before any model call |
| No valid plan after two attempts | Run `failed` |
| One model of a chain | The [next model](providers.md#fallback) is tried within the same attempt |
| Every model of a chain, for a passing reason | The task is [retried](#automatic-retries), then fails |
| Task time limit, bug in an agent, empty answer | Task `failed` |
| Output blocked by the Guardian | Task `failed`, and the output is dropped |
| An action, and nobody can tell whether it happened | It is not repeated. The run is `waiting` until [a person says](execution-recovery.md#settling-an-action-in-doubt) what happened |
| Any task | Dependents `skipped`, other branches finish, run `failed` |
| The review | Run `failed`, output kept |
| The backend process stops, with `MEMORY_ENABLED` | A run that was working is `failed` at the next start and can be resumed. One that waited for a person still waits |

A failed run is a normal `200` answer from `GET /api/v1/runs/{run_id}` with `status: "failed"` and an `error`. HTTP errors are for requests that were not admitted.

## Automatic retries

A task whose providers were all unavailable, timing out or rate limited is tried again `AGENT_TASK_RETRIES` times (1), after `AGENT_TASK_RETRY_BACKOFF_SECONDS` (2) that doubles each time.

A task that has called tools goes on from its last saved call. What the tools did is not done again: the model gets the recorded outcomes. If a task has no saved progress and one of its calls was not refused, it is not retried.

`tasks[].attempts` and `tasks[].retry_errors` show what happened.

## Waiting for a person

A task stops at a tool call that needs a person, for one of two reasons. Tasks that do not depend on it go on. When none can, the run is `waiting`, and `waiting_for` lists the calls.

| `waiting_for[].reason` | What is needed |
|---|---|
| `approval` | Somebody [approves or rejects](governance.md#human-approval) the call |
| `review` | An action was sent and its outcome is unknown. Somebody looks in the other system and [says what happened](execution-recovery.md#settling-an-action-in-doubt) |

After that the same run goes on by itself, from that call. An approval that expires or is revoked also lets it go on, with the refusal.

## Cancel

`POST /api/v1/runs/{run_id}/cancel` stops a run that is working or waiting. Its tasks are interrupted, the approvals it asked for are revoked, its status becomes `cancelled` and the request is audited. A finished run answers `409`.

A tool call that had already been sent when the cancel arrived may still take effect on the other side. startIN cannot recall it. Its [operation](execution-recovery.md#operations-and-their-states) says whether the outcome is known.

## Resume

`POST /api/v1/runs/{run_id}/resume` starts a **new run** from a `failed` or `cancelled` one, with the same objective and plan. The new run points back with `resumed_from`.

| Task in the old run | In the new run |
|---|---|
| `succeeded` | Reused: output, citations and model are copied (`reused: true`), and no tokens are spent |
| Not succeeded, and it was calling tools | Goes on from its last saved call. A finished action is not sent again, and the model gets its recorded result |
| Not succeeded, and it called none | Starts from the beginning |

The Guardian and the permissions of the tenant and the agents are checked again. An approval that was still open is asked for again.

`409` answers a run that is not over or that completed, one that was already resumed, one that stopped before it had a plan, one whose images are gone, and one from before progress was saved if a task of it may have changed something.

> [!IMPORTANT]
> **An action in doubt waits for a person.** If the old run stopped while an action was being sent, the new one does not send it again. It waits until somebody says whether it happened. The exception is a service that you [declared](execution-recovery.md#when-an-action-is-sent-again) as recognising repeated requests. This is *at most once*, not *exactly once*: see [what is guaranteed](execution-recovery.md#what-is-guaranteed).

## Persistence and restarts

| | `MEMORY_ENABLED=false` | `MEMORY_ENABLED=true` |
|---|---|---|
| Where runs live | Process memory, the latest 1,000 | SQLite |
| After a restart | Gone | Still there |
| Runs at work when the process stopped | Gone | Marked `failed`, can be resumed |
| Runs waiting for a person | Gone. Their approvals and the record of their actions stay | Still waiting |

With memory on, a run is written every time a task or its status changes, and a task that calls tools saves its progress before and after each round of calls. If the process dies, a resume reuses the tasks that had finished and goes on from the last saved call of the others. A model answer that had not arrived is asked for again.

On a normal stop the engine [drains](architecture.md#startup-and-shutdown) first.

## Observing a run

- **The run itself:** poll `GET /api/v1/runs/{run_id}`. Task statuses and tool calls appear as they happen.
- **Trace:** `GET /api/v1/runs/{run_id}/trace`, spans with parents, times, statuses and attributes such as model, attempt, tokens and cost. Never prompts, outputs or tool data.
- **Metrics:** runs and tasks by status, durations, retries, limits hit, Guardian blocks.
- **Audit:** who started, cancelled or resumed it, when it waited and went on, and which tools it called.
- **Operations:** `GET /api/v1/operations?run_id=…`, every action with each change of its state.

## Known limits

- **One process.** Slots and cancellation live in memory. A second backend on the same database is not supported.
- **At most once, not exactly once.** What can go wrong between startIN and another system is listed in [Known limitations](execution-recovery.md#known-limitations).
- **A run that was working when the process stopped is resumed by a person**, not automatically.
- **No pause on request.** A run stops for a person only when a call needs one.
- **No streaming**, no webhooks and no scheduling of runs.
