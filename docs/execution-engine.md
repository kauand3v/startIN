# Execution engine

What keeps a run inside its limits, and what happens when something goes wrong. The code is `backend/app/orchestration/engine.py`. For the flow of a run, see [Orchestration](orchestration.md).

- [Limits](#limits)
- [Failures and what follows](#failures-and-what-follows)
- [Automatic retries](#automatic-retries)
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
| Time per run | `RUN_TIMEOUT_SECONDS` | 600 | The run fails |
| Tokens per run | `RUN_MAX_TOKENS` | none | Tasks not yet started are skipped and the run fails |
| Tool calls per task | `TOOL_MAX_CALLS_PER_TASK` | 5 | Further calls are refused |
| Time per tool call | `TOOL_TIMEOUT_SECONDS` | 30 | The call fails, the task goes on |
| Trace spans per run | `TRACE_MAX_SPANS` | 500 | Further spans are not recorded |

The token budget is checked between steps: after planning, before each task starts, before a retry and before the review. A step that is already running finishes, so a run can end somewhat over its budget.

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
| Any task | Dependents `skipped`, other branches finish, run `failed` |
| The review | Run `failed`, output kept |
| The backend process stops | Run `failed` at the next start, with `MEMORY_ENABLED` |

A failed run is a normal `200` answer from `GET /api/v1/runs/{run_id}` with `status: "failed"` and an `error`. HTTP errors are for requests that were not admitted.

## Automatic retries

A task whose providers were all unavailable, timing out or rate limited is tried again `AGENT_TASK_RETRIES` times (1), after `AGENT_TASK_RETRY_BACKOFF_SECONDS` (2) that doubles each time.

A task is **never retried automatically** once a tool call of it ran or was held for approval. Calls that were refused do not count, because nothing happened. So automatic retries cannot repeat an action.

`tasks[].attempts` and `tasks[].retry_errors` show what happened.

## Cancel

`POST /api/v1/runs/{run_id}/cancel` stops a run in progress. Its tasks are interrupted, its status becomes `cancelled` and the request is audited. A finished run answers `409`.

A tool call that had already been sent when the cancel arrived may still take effect on the other side. startIN cannot recall it.

## Resume

`POST /api/v1/runs/{run_id}/resume` starts a **new run** from a `failed` or `cancelled` one, with the same objective and plan. The new run points back with `resumed_from`.

| Task in the old run | In the new run |
|---|---|
| `succeeded` | Reused: output, citations and model are copied (`reused: true`), and no tokens are spent |
| `failed`, `skipped`, `pending`, `running` | Starts from the beginning |

The Guardian and the tenant's permissions are checked again. A run that stopped before it had a plan cannot be resumed (`409`), and neither can one whose images are gone.

> [!WARNING]
> **Resuming can repeat an action.** A task that did not succeed starts from the beginning, even if one of its tool calls had already run or was waiting for approval. Look at `tasks[].tool_calls` of the old run first. If a call is `executed`, or its approval was granted, start a new run with a narrower objective. A durable record of operations that prevents this is [in progress](roadmap.md#agent-runtime).

## Persistence and restarts

| | `MEMORY_ENABLED=false` | `MEMORY_ENABLED=true` |
|---|---|---|
| Where runs live | Process memory, the latest 1,000 | SQLite |
| After a restart | Gone | Still there |
| Runs in progress when the process stopped | Gone | Marked `failed`, can be resumed |

A run is written when it is created and when it finishes. Progress in between lives in the process. If the process dies, the outputs of tasks that had finished during that run are lost with it, and a resume then runs every task again.

On a normal stop the engine [drains](architecture.md#startup-and-shutdown) first.

## Observing a run

- **The run itself:** poll `GET /api/v1/runs/{run_id}`. Task statuses and tool calls appear as they happen.
- **Trace:** `GET /api/v1/runs/{run_id}/trace`, spans with parents, times, statuses and attributes such as model, attempt, tokens and cost. Never prompts, outputs or tool data.
- **Metrics:** runs and tasks by status, durations, retries, limits hit, Guardian blocks.
- **Audit:** who started, cancelled or resumed it, and which tools it called.

## Known limits

- **One process.** Run state, slots and cancellation live in memory. A second backend on the same database is not supported.
- **Resume can repeat an action**, as described above.
- **No checkpoint inside a run.** A crash loses the progress of runs in flight.
- **No pause.** A run that needs an approval finishes without it.
- **No streaming**, no webhooks and no scheduling of runs.
