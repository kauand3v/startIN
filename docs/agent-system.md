# Agent system

Who the agents are, what each one receives, what it may do and how they work together. For how tasks are planned and scheduled, see [Orchestration](orchestration.md).

- [The ecosystem](#the-ecosystem)
- [What each agent does](#what-each-agent-does)
- [How agents interact](#how-agents-interact)
- [The agent contract](#the-agent-contract)
- [Agents with tools](#agents-with-tools)
- [Agents with documents](#agents-with-documents)
- [The Browser agent](#the-browser-agent)
- [Which agents a run may use](#which-agents-a-run-may-use)
- [Limits](#limits)

## The ecosystem

startIN has eight built-in roles. Five do the work, and three decide what work is done and whether it is acceptable.

```mermaid
flowchart LR
    OBJ(["Objective"]) --> GUARD["Guardian"]:::guard
    GUARD --> PLAN["Planner"]:::core

    PLAN --> RES["Researcher<br/>finds and cites"]:::agent
    PLAN --> ANA["Analyst<br/>finds patterns and risks"]:::agent
    PLAN --> DEV["Developer<br/>writes and reviews code"]:::agent
    PLAN --> CRE["Creative<br/>drafts and reports"]:::agent
    PLAN --> BRO["Browser<br/>reads allowed web pages"]:::agent

    RES --> REV["Reviewer"]:::core
    ANA --> REV
    DEV --> REV
    CRE --> REV
    BRO --> REV
    REV --> OUT(["Result with verdict"])

    classDef core fill:#111214,stroke:#B7F36B,color:#E9E7DF
    classDef agent fill:#B7F36B,stroke:#111214,color:#111214
    classDef guard fill:#FF765E,stroke:#111214,color:#111214
```

## What each agent does

| Agent | Kind | Responsibility | Model route |
|---|---|---|---|
| **Planner** | Model | Turns the objective into tasks, each with an agent, an instruction and its dependencies. | `planner` |
| **Researcher** | Model | Investigates a question. With knowledge on, it searches the tenant's documents and cites them. | `researcher` |
| **Analyst** | Model | Works over data and information. Separates findings from interpretation. | `analyst` |
| **Developer** | Model | Writes, explains and reviews code. It never runs it. | `developer` |
| **Creative** | Model | Drafts, summaries and reports. | `creative` |
| **Browser** | Model with a safe fetcher | Reads the pages named in its task and extracts the data asked for. Off until domains are allowed. | `browser` |
| **Reviewer** | Model | Checks the result against the objective, and cited claims against their passages. | `reviewer` |
| **Guardian** | Rules, no model | Checks objectives, outputs, tool data and cited passages for blocked patterns and credentials. | none |

The Researcher, Analyst, Developer and Creative are the same class with different instructions and routes. Each can use a different model, because [every agent has its own route](providers.md#routes-one-chain-per-agent).

The Planner, the Reviewer and the Guardian are not agents a caller can name, and a plan cannot assign them tasks.

## How agents interact

Agents do not talk to each other. The orchestrator passes results along the dependencies of the plan. This keeps every exchange recorded, bounded and checked.

```mermaid
sequenceDiagram
    participant O as Orchestrator
    participant R as Researcher
    participant G as Guardian
    participant A as Analyst

    O->>R: objective, instruction, conversation
    R-->>O: findings with citations S1, S2
    O->>G: findings and cited passages
    G-->>O: no findings
    Note over O: S1 and S2 become run-wide labels
    O->>A: objective, instruction,<br/>findings as quoted data, their sources
    A-->>O: analysis that still cites S1, S2
```

What an agent receives:

| Input | Content |
|---|---|
| Objective | The user's words. |
| Instruction | What this agent must do. Written by the Planner, or the objective itself in single-agent mode. |
| Results of earlier tasks | Only those its task depends on, each inside a `<task_result>` element with its author. |
| Conversation | Recent messages, when the run belongs to one. |
| Images | When the run was given some and the agent's models can see them. |

Everything but the instruction is presented **as data, not as instructions**. That is a prompt-level defence. It reduces prompt injection and does not remove it.

## The agent contract

The engine knows agents only through `Agent.run(AgentTask) -> AgentResult` (`app/agents/base.py`).

| `AgentTask` | `AgentResult` |
|---|---|
| `task_id`, `run_id`, `tenant_id` | `task_id`, `agent` |
| `objective`, `instruction` | `output` |
| `inputs` from earlier tasks, with citations | `citations` used in the output |
| `history`, `images` | `model` that answered |
| `tool_calls`, filled while the agent works | `usage` in tokens |
| `progress`, where it saves its place and goes on from | |
| `requested_by`, `origin_run_id`, `may_read_documents` | |

An agent fails by raising `AgentError`, which carries the tokens already spent. An empty answer is a failure. An agent that cannot go on without a person raises `TaskSuspended`, and is run again with its saved progress after the decision.

A new agent is a class with a `name`, a `description` (the Planner chooses agents by reading it) and `run`, registered in the `AgentRegistry`. This is a code change. There is no way to add an agent through configuration or the API. The [agent registry](agent-governance.md#the-agent-registry) limits the agents that exist and does not create any.

## Agents with tools

An agent granted tools runs a bounded loop:

1. The model sees the tools this agent may use for this tenant.
2. It asks for one or more calls. Each goes through the [tool executor](governance.md#what-happens-to-a-tool-call), which may run it, refuse it or hold it for approval.
3. If a call is held, or nobody can tell whether it happened, the task saves its place and [waits](execution-engine.md#waiting-for-a-person).
4. The outcomes go back to the model, and it continues.

After `TOOL_MAX_CALLS_PER_TASK` calls (5), further calls are refused and the model is asked to answer with what it has. Every call is recorded on the task as it happens, also when the task later fails.

An agent without a grant has no tools, and its prompt says so.

## Agents with documents

With `KNOWLEDGE_ENABLED=true`, the Researcher searches before it answers. The search uses its instruction, returns the best passages of **the run's tenant**, and labels them `S1`, `S2` and so on. The model must write the label after each fact it takes.

When the task ends, its labels are translated to run-wide ones. Two agents that found different passages can then never both mean "S1". Labels that match no passage are left out of `citations`.

Only the Researcher searches documents. See [Knowledge and memory](knowledge-memory.md).

## The Browser agent

Registered only when `BROWSER_ALLOWED_DOMAINS` is set. It reads the URLs in its instruction, fetches them and extracts the answer from their text.

- `http` and `https` on default ports, allowed domains and their subdomains only.
- Hosts that resolve to private, loopback, link-local or metadata addresses are refused.
- At most three redirects, each checked again. At most `BROWSER_MAX_PAGES` pages (3).
- HTML and plain text only. **It does not run JavaScript**, so content built in the browser is invisible to it.
- When images are involved in the run, it fetches only URLs the user wrote in the objective, because a URL can carry data out.

## Which agents a run may use

| Control | Effect |
|---|---|
| `"agent": "analyst"` in the request | One task for that agent. The Planner is skipped. |
| [Tenant permissions](governance.md#tenant-permissions) | The Planner sees only the tenant's agents. Naming another one is refused. |
| [Agent registry](agent-governance.md#the-agent-registry), when there is one | Only agents in the file run, in their environments and until they expire. |
| [Suspension](agent-governance.md#suspending-an-agent) | A suspended agent is not offered to the Planner, does not start tasks, and what it returns afterwards is not used. |
| Images in the run | Only agents with a model that can see images take part. |
| `BROWSER_ALLOWED_DOMAINS` empty | The Browser agent does not exist. |

## Limits

- The five working agents are built in. Creating agents through configuration is [planned](roadmap.md#agent-runtime).
- No agent executes code by itself. `sandbox.run_python` is a [tool](governance.md#tools-and-where-they-come-from) that has to be granted.
- Agents do not keep memory of their own between runs. What persists is the [conversation and the run](knowledge-memory.md#memory).
- The Reviewer sees the result and its cited passages. It does not see whole documents, tool results or images.
- The prompts still introduce the platform to the models as "KoreAI".
