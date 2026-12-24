# Frontend

The **Control Center** is the web application of startIN. You write an objective, follow the agents, decide what they may do outside and read the result. It works on the same [API](api-reference.md) that everything else uses. How to develop it is in [`frontend/README.md`](../frontend/README.md).

- [Pages](#pages)
- [Sign in](#sign-in)
- [How it talks to the backend](#how-it-talks-to-the-backend)
- [What it needs](#what-it-needs)
- [Limits](#limits)
- [What has been tested](#what-has-been-tested)
- [Structure](#structure)

[![The startIN Command Center: seven agents as geometric forms around an orbit, recent executions, pending approvals and the bar where an objective is written](../assets/screenshots/01-command-center.webp)](screenshots.md)

All ten screens are in [Screenshots](screenshots.md), and ten recordings of them in use in [Demonstrations](demonstrations.md).

> [!NOTE]
> The interface calls a run an **execution**. Both words mean the same thing.

## Pages

| Address | What you do there |
|---|---|
| `/` | **Command Center.** Write an objective, attach images, and see the agents of the current execution, its activity and what waits for a decision. Three views: Command, Immersive and Focus |
| `/executions`, `/executions/<id>` | The history with filters, and the result, tasks, timeline, tools and cost of one. Cancel, resume, download |
| `/orchestration` | The plan of an execution as a graph or a timeline |
| `/agents`, `/agents/<name>` | What each agent is for, does now and did lately, with its models and tools |
| `/governance` | Approve or deny with the exact arguments in view. What each role may do, and the audit log |
| `/knowledge` | Add, search and delete documents. Memory |
| `/workspace` | Conversations and stored images |
| `/integrations` | Model providers, tools and channels, with their last known state |
| `/system` | Services, load, limits, use and cost |
| `/settings` | Motion, navigation and the session |

`/dashboard` is a prototype from the earlier code base, and its numbers are simulated. It opens only in development. A production build answers `404`.

## Sign in

You sign in with an API key. With [`AUTH_MODE`](configuration.md#api-access)`=shared_key`, the page also asks for the workspace, which is the tenant.

- The server of the Control Center checks the key with the backend and puts it into a cookie, encrypted with AES-256-GCM. The cookie is `HttpOnly` and `SameSite=Strict`, and lasts 12 hours.
- Scripts on the page cannot read the key again.
- The [role](governance.md#roles) of the key decides what works. The interface hides or explains what the role may not do, and the backend checks every call.

Set `SESSION_SECRET`, or a restart signs everybody out. [Configuration](configuration.md#control-center) has the three settings, and [Security](security.md#control-center-sessions) what the session does not protect against.

## How it talks to the backend

```mermaid
sequenceDiagram
    participant B as Browser
    participant N as Next.js server
    participant S as startIN backend

    B->>N: sign in with an API key
    N->>S: GET /api/v1/workspace
    S-->>N: role, features, agents, providers
    N-->>B: encrypted cookie
    loop while the page is visible
        B->>N: /api/backend/...
        N->>S: /api/v1/... with the key
        S-->>N: answer
        N-->>B: the same answer
    end
```

- The browser never calls the backend. The Next.js server forwards a fixed list of routes and refuses the rest.
- A change needs the same origin and a header that another site cannot send.
- **Changes are never repeated automatically.** A double click sends one objective. When no answer comes back, nobody knows whether the execution started: the page says so and asks you to look before you send it again. The backend cannot recognise a repeated objective yet, so sending it again starts another execution.
- **Nothing is made up.** What the backend cannot tell is shown as unavailable.

Every route behind every screen is in [STARTIN_API_MAPPING.md](../STARTIN_API_MAPPING.md).

## What it needs

`RUNS_API_ENABLED=true` in the backend. The other parts follow its [feature switches](configuration.md#feature-switches): `MEMORY_ENABLED` for conversations, `KNOWLEDGE_ENABLED` for documents, `TOOLS_ENABLED` for tools and approvals, and the image switches for attachments. A part that is off names the setting that turns it on.

With the [development stack](getting-started.md#2-start-it) it is at <http://localhost:3000>. To run it from the source:

```bash
cd frontend
npm ci
npm run dev
```

Set `API_URL` when the backend is not on `http://localhost:8000`. Node.js 20.19+, 22.13+ or 24+ is required.

## Limits

- **No event stream.** An execution in progress is read every second, and the list of executions every 2.5 to 10 seconds.
- **The 100 latest executions.** The history and the numbers of each agent go no further back.
- **An approval does not continue the execution**, as [everywhere in startIN](governance.md#approvals-and-the-run). The outcome is on the approval.
- Providers, tools and keys are shown and not changed here. The backend reads them when it starts.
- No choice of model for one execution, no editing of a plan, no time estimate and no use of processor or memory: the backend has no route for them.
- No voice input. In English only.

## What has been tested

| How | What |
|---|---|
| In CI | Lint, types, 323 unit and component tests, the production build and the image |
| By hand, with a simulated model | 33 browser tests (`npm run e2e`) in Chromium with the real backend: the main flow from objective to result, approvals by two people at once, failures, a lost answer, roles, phone sizes, keyboard, and WCAG 2.2 A and AA with axe |
| By hand, with a real model | The screens and recordings, with Qwen 2.5 in Ollama |
| Not tested | Other browsers, screen readers, real phones, many people at once. Images in objectives have component tests only. So has the shared-key sign-in, which was also tried once by hand, with the real backend |

The [test report](../STARTIN_TEST_REPORT.md) has the details of these runs.

## Structure

```text
frontend/
├── src/proxy.ts          Content-Security-Policy for every page
├── src/server/           Session cookie, same-origin check, the allowed backend routes
├── src/app/              Pages and the server side
├── src/lib/api/          Schemas, client, every query and change
├── src/features/         One folder per screen
├── src/components/       Shell, parts of an execution, base elements
├── src/design/           Colour and shape of each agent
└── e2e/                  Browser tests and the backend they run against
```
