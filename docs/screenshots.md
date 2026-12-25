# startIN screenshots

Every image here is a capture of the running application, connected to the
real backend and a real model. There are no mockups. For the same screens in
use, see the [demonstrations](demonstrations.md).

| | |
| --- | --- |
| Captured | 2026-12-24 |
| Code | 0.1.0 with the Control Center of pull request [#29](https://github.com/kauand3v/startIN/pull/29) ([which version exactly](../assets/INVENTORY.md#code-version)) |
| Viewport | 1440 x 900, captured at 2x (images are 2880 x 1800) |
| Data | A fictional company, Aurora Coffee. The executions and answers come from real agents with Qwen 2.5, a small local model |
| Files | [`assets/screenshots/`](../assets/screenshots), WebP in full size. The script also writes PNG originals, which are not kept in Git |

## Command Center

[![The startIN Command Center: seven agents as geometric forms around an orbit, recent executions, pending approvals and the bar where an objective is written](../assets/screenshots/01-command-center.webp)](../assets/screenshots/01-command-center.webp)

The first page (`/`). Write an objective in the bar and the agents that work
on it light up. Recent executions and actions that wait for a person are on
the right.

## Orchestration

[![The graph of an execution: planner, researcher, analyst, creative and reviewer joined by lines, with the actions that wait for a decision](../assets/screenshots/02-orchestration.webp)](../assets/screenshots/02-orchestration.webp)

The plan of one execution (`/orchestration`): who does what, what each task
waits for, and which actions a person has to decide.

## Agents

[![The Agents page: each agent with its role, its model and its recent tasks](../assets/screenshots/03-agents.webp)](../assets/screenshots/03-agents.webp)

The agents of this server (`/agents`), with their role, model and recent work.

## Executions

[![The list of executions with their objective, state, start and duration](../assets/screenshots/04-executions.webp)](../assets/screenshots/04-executions.webp)

Every objective of the workspace (`/executions`), with its state and how long
it took. The durations are those of a local model on a CPU.

## Governance

[![The audit log: who started an execution, called a tool, approved or denied an action, and when](../assets/screenshots/05-governance.webp)](../assets/screenshots/05-governance.webp)

The audit log (`/governance?tab=audit`). The same page shows the permissions
of the signed-in key and which agent may use which tool.

## Approvals

[![A request for approval: the agent, the risk, the execution it belongs to and the exact text the tool would receive, with the buttons Deny and Approve and run](../assets/screenshots/06-approvals.webp)](../assets/screenshots/06-approvals.webp)

An action that changes something waits here (`/governance`) until a person has
read exactly what the tool would receive.

## Knowledge

[![A question to the documents, answered with passages that name their document and page](../assets/screenshots/07-knowledge.webp)](../assets/screenshots/07-knowledge.webp)

The document search the researcher uses (`/knowledge?tab=search`). Each passage
names its document and page.

## Memory

[![The Memory tab: a conversation that joins two executions, and the text that says what startIN remembers](../assets/screenshots/08-memory.webp)](../assets/screenshots/08-memory.webp)

The conversations (`/knowledge?tab=memory`). An execution remembers only the
conversation it belongs to.

## Providers

[![The model providers: Ollama connected with three models, the others not configured](../assets/screenshots/09-providers.webp)](../assets/screenshots/09-providers.webp)

The model providers of this server (`/integrations`). Only Ollama is set up in
the demo, so the others say *Not configured*. No credential is ever shown here.

## System health

[![The System page: backend, database and document index working, the models in use and the limits of the server](../assets/screenshots/10-system-health.webp)](../assets/screenshots/10-system-health.webp)

The state of the services and models, and the limits of the server (`/system`).
Processor, memory and disk use are not part of the backend's API, and the page
says so.

## Screens without an image

- `/workspace`, `/settings` and the sign-in page exist and are not in the
  library yet.
- `/dashboard` is left out on purpose: its numbers are simulated in the browser.
  It opens only in development, and a production build answers 404.

## Take the screenshots again

1. Start the [demo environment](demonstrations.md#demo-environment), with its
   interface.
2. Capture. `RUN` is the execution shown on the Orchestration screen; its id is
   in the address of its page:

   ```bash
   cd scripts/visual-library
   STARTIN_API_KEY=<the key> RUN=<execution id> node capture.mjs        # all ten
   STARTIN_API_KEY=<the key> node capture.mjs 03-agents 09-providers    # only these
   ```

   It needs Node 20.19 or later, `ffmpeg`, and Playwright with its Chromium.
3. Look at every image, then update the [inventory](../assets/INVENTORY.md).

The script does not save an image when the page logs a console error, a request
fails, an error page or a development overlay is showing, or the text looks
like a credential, an e-mail address or a private path. It cannot judge
whether a screen is ready to be shown. That is what step 3 is for.
