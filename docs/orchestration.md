# Orchestration

How an objective becomes a result: planning, dependencies, passing results along, combining them and reviewing them. For limits, retries, waiting, cancel and resume, see [Execution engine](execution-engine.md).

- [From objective to result](#from-objective-to-result)
- [1. The objective is checked](#1-the-objective-is-checked)
- [2. A plan is created](#2-a-plan-is-created)
- [3. Tasks are distributed](#3-tasks-are-distributed)
- [4. Results are combined](#4-results-are-combined)
- [5. The result is reviewed](#5-the-result-is-reviewed)
- [Status of runs and tasks](#status-of-runs-and-tasks)
- [What a run records](#what-a-run-records)
- [Worked example](#worked-example)

## From objective to result

```mermaid
flowchart TD
    OBJ(["Objective"]) --> G1{"Guardian:<br/>allowed?"}:::guard
    G1 -- no --> F1(["failed, no model was called"])
    G1 -- yes --> NAMED{"Agent named<br/>in the request?"}
    NAMED -- yes --> ONE["One-task plan"]:::core
    NAMED -- no --> PLAN["Planner writes a plan"]:::core
    PLAN --> VALID{"Valid?"}
    VALID -- "no, first time" --> PLAN
    VALID -- "no, twice" --> F2(["failed, planning"])
    VALID -- yes --> READY
    ONE --> READY["Start every task whose<br/>dependencies succeeded"]:::core
    READY --> TASK["Agent works"]:::agent
    TASK -- "a call needs a person" --> WAIT["Task waits,<br/>then goes on from that call"]:::guard
    WAIT --> TASK
    TASK --> G2{"Guardian:<br/>output clean?"}:::guard
    G2 -- no --> TF["Output dropped, task failed,<br/>dependents skipped"]
    G2 -- yes --> MORE{"Tasks left?"}
    TF --> MORE
    MORE -- yes --> READY
    MORE -- "no, one failed" --> F3(["failed"])
    MORE -- "no, all succeeded" --> AGG["Combine the final tasks"]:::core
    AGG --> REV["Reviewer writes a verdict"]:::core
    REV --> DONE(["completed"])

    classDef core fill:#111214,stroke:#B7F36B,color:#E9E7DF
    classDef agent fill:#B7F36B,stroke:#111214,color:#111214
    classDef guard fill:#FF765E,stroke:#111214,color:#111214
```

## 1. The objective is checked

Before any model is called, the [Guardian](governance.md#the-guardian) refuses an objective that is longer than `GUARDIAN_MAX_OBJECTIVE_CHARS` (20,000) or matches one of `GUARDIAN_BLOCKED_PATTERNS`. The run is recorded as `failed` with the rule that matched. The matched text is never repeated.

## 2. A plan is created

**Single-agent mode.** If the request names an agent, the plan is one task for that agent with the objective as its instruction. No planning call is made.

**Planned mode.** The Planner receives the objective, recent conversation messages and the list of agents this tenant may use, with what each one is for and the tools it has. It answers with JSON:

```json
{
  "tasks": [
    {"id": "facts", "agent": "researcher", "instruction": "Find the submission deadline and the mandatory documents.", "depends_on": []},
    {"id": "risks", "agent": "analyst", "instruction": "List the risks for the bidder.", "depends_on": ["facts"]},
    {"id": "memo", "agent": "creative", "instruction": "Write a one-page memo.", "depends_on": ["facts", "risks"]}
  ]
}
```

A plan is accepted only if:

- it has between one and `MAX_PLAN_TASKS` tasks (8);
- every id is unique and every agent exists and is allowed for the tenant;
- every dependency exists, no task depends on itself and there is no cycle.

An invalid plan goes back to the model **once**, with the validation error. A second invalid plan fails the run.

## 3. Tasks are distributed

Each task waits for its dependencies. As soon as all of them have succeeded, it asks for a slot and starts. Independent tasks run at the same time.

Slots are shared: `MAX_PARALLEL_AGENTS` (5) is the number of tasks running **in the whole backend process**, across all runs and tenants.

A task receives the outputs of the tasks it depends on, their authors and their citations. It does not receive results of tasks it does not depend on.

When a task fails, the tasks that depend on it are `skipped`. Tasks on other branches continue, and the run then ends as `failed`. Their outputs stay on the run, and [resume](execution-engine.md#resume) can reuse them.

## 4. Results are combined

The result comes from the **final tasks**, the ones no other task depends on.

- One final task: its output is the result.
- Several: their outputs are joined under a heading each, `## <task id> (<agent>)`.

No extra model call merges them. A plan that needs one voice ends in one task, and the Planner is told so.

## 5. The result is reviewed

The Reviewer reads the objective, the result and the passages it cites, and answers:

```json
{"approved": false, "summary": "The deadline is missing.", "issues": ["No submission deadline is given."]}
```

**A rejected result still completes.** The verdict is attached as `review.verdict` and the caller decides. The run is not planned again. If the review itself cannot be done, the run fails and keeps its output. `REVIEW_RESULTS=false` skips this step.

When images are involved, the Reviewer gets their labels only, and `review.image_content_checked` is `false`. An approval then says nothing about what the result claims the images show.

## Status of runs and tasks

```mermaid
stateDiagram-v2
    direction LR
    [*] --> planning
    planning --> running: valid plan
    running --> waiting: no task can go on without a person
    waiting --> running: approved, refused, expired or resolved
    running --> reviewing: all tasks succeeded
    running --> completed: review off
    reviewing --> completed: verdict attached
    planning --> failed
    running --> failed
    waiting --> failed: may no longer go on
    reviewing --> failed
    planning --> cancelled
    running --> cancelled
    waiting --> cancelled
    reviewing --> cancelled
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

Tasks go from `pending` to `running`, then to `succeeded` or `failed`. A task whose tool call needs a person is `waiting`, and `running` again after the decision. A task that never starts because a dependency failed, or because the token budget ran out, is `skipped`. Transitions are checked in code, and an illegal one raises an error.

What a run waits for, and how it goes on, is in [Execution engine](execution-engine.md#waiting-for-a-person).

## What a run records

| Field | Content |
|---|---|
| `plan`, `tasks[]` | Each task with its agent, instruction, status, output, error, model, usage, tool calls, attempts and times |
| `output`, `citations` | The result and the passages it cites |
| `review` | Verdict, the model that gave it, its usage |
| `approval_requests` | Ids of the approvals that are still open |
| `waiting_for`, `waiting_since`, `waited_seconds` | The calls a run waits for and why, since when, and how long it has waited in total |
| `guardian_findings` | Rules that matched, never the text |
| `usage`, `planning_usage`, `review_usage`, `cost` | Tokens and priced cost |
| `created_by`, `requested_by` | Who started it, and everybody who asked for it, resumes included |
| `resumed_from`, `resumed_by`, `origin_run_id` | The run it continues, the run that continued it, and the first of the chain |
| `trace_id` | Its trace |

`GET /api/v1/runs/{run_id}/trace` adds the timeline: spans for planning, each task, each model attempt, each tool call, each document search and the review.

## Worked example

> *Summarise the risks in this procurement notice and draft a reply to the buyer.*

1. The Guardian finds nothing to block.
2. The Planner writes three tasks: `facts` (researcher), `risks` (analyst, after `facts`), `reply` (creative, after both).
3. `facts` searches the tenant's documents and answers with `[S1]` and `[S2]`.
4. `risks` receives those findings and keeps the labels on what it uses.
5. `reply` writes the message. Nothing depends on it, so its output is the result.
6. The Reviewer compares the reply with the objective and checks the claims marked `[S1]` and `[S2]` against their passages.
7. The run is `completed`. The caller reads the output, two citations with page numbers, a verdict, the tokens and the cost.

If `risks` had also been granted a CRM tool and asked to add a note, the note would not have been written yet. `reply` depends on `risks`, so the run would be `waiting`, with the note in `waiting_for`. After somebody approves or rejects it, `risks` finishes knowing the outcome, and steps 5 to 7 follow.
