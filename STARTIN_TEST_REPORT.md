# startIN test report

Tests of the Control Center together with the governed backend, run on December 25, 2026, on the code of
pull request [#31](https://github.com/kauand3v/startIN/pull/31), over `main` at `f850de5`. **Every number
here comes from a run that was made.** What was not run is listed as such.

## Result

| Suite | Result |
|---|---|
| Frontend, unit and component (Vitest) | **343 passed**, 0 failed, 28 files |
| Browser, end to end (Playwright) | **42 passed**, 0 failed, 0 skipped, in one run. Run by hand. See [below](#the-last-browser-run) |
| Backend (pytest) | **2,172 passed**, 0 failed, 3 skipped, by hand. The three need Redis and Qdrant. See [below](#the-backend-run) |
| Types (`tsc --noEmit`) and lint (`eslint .`, and `ruff check .` in `backend/`) | No findings |
| Clean install (`npm ci`), Vitest and production build | Passed with Node.js 20 in CI, on the first commit of #31. The production build also passed by hand with Node.js 22 |
| Known vulnerabilities (`npm audit`) | 0 |
| Docker images, both stacks, upgrade from the version before | **Passed**, by hand and in CI. What that covers is [below](#docker) |
| With a real model | By hand only. See [below](#with-a-real-model) |

## How the browser tests work

`npm run e2e` starts the production build and the **real backend** with its database, sign-in,
permissions, orchestration and approvals. Nothing inside startIN is replaced. Only what is outside it
is scripted, in `frontend/e2e/stack.py`:

- a model server that speaks Ollama's API and returns fixed answers,
- a CRM that receives the notes that agents write, and can lose its answer or refuse,
- a small vector database.

So these tests show that the product works. They say nothing about the quality of a model's answers.

Every test also fails when the page logs an unexpected error.

### The twelve steps that were asked for

One test goes through them in order: the Command Center opens, an objective is sent, the backend
creates an execution, the plan appears, agents get their tasks, activity is live, a tool asks for
approval and the execution waits, the request is read in full, it is approved, the same execution goes on
and ends, the result is read, and it is in the history. It checks in the CRM that the note was written once, and only after the approval.

### The governed backend

| Case | Tests |
|---|---|
| An action whose answer is lost holds the execution. A person says that it happened, or that it did not. It is never sent again | 2 |
| A suspended agent does nothing, not even what was approved before. After it is reinstated, new work reaches it | 1 |
| The backend is killed while an execution waits. The decision made afterwards counts once | 1 |
| The backend is killed in the middle of a task. The execution can be resumed | 1 |
| A failed execution goes on without doing again what was done | 1 |
| A credential in a tool call: the call is refused, and the value is not in the database | 1 |
| The same request with the same key is one execution. Another request with that key is refused | 1 |
| Another workspace finds nothing of this one, and can decide nothing in it | 1 |

### Everything else

| Case | Tests |
|---|---|
| Denying a request, and going on without the tool | 1 |
| Graph and timeline, and the three views on one execution | 2 |
| Cancelling and resuming | 1 |
| The same objective sent twice by the interface | 1 |
| An answer that is lost after the backend took the objective. Sending it again opens the execution that did start | 1 |
| Two people deciding at the same time | 1 |
| Expired approval | 1 |
| Permission denied, in the interface and past it | 2 |
| Failed execution | 1 |
| Provider unavailable, and no provider connected | 1 |
| Backend stopped, and back again | 1 |
| Invalid input | 1 |
| Empty workspace, seeing nothing of another one | 1 |
| Address that does not exist | 1 |
| Document added, searched, cited and deleted | 1 |
| Conversation kept, continued and deleted | 1 |
| Every page, view and dialog against WCAG 2.2 A and AA with axe | 2 |
| Phone, tablet and laptop without sideways scrolling | 3 |
| Keyboard only | 1 |
| Reduced motion | 1 |
| Sign-in, sign-out, the cookie, other sites, allowed routes, script policy, `/dashboard` | 7 |

"No provider connected" is tested as no provider answering. The backend does not start when the
provider of its default model has no key.

## What the browser tests found

The first full run had 9 failures of 31. Some were mistakes in the tests. These were faults of the
interface, found in that run and the later ones, and are fixed:

| Fault | Fix |
|---|---|
| Leaving a page while an answer arrived was reported as a wrong answer of the server | It counts as given up |
| A provider with every model failing read "Partly working" | "Disconnected" |
| Some buttons had a spoken name without their visible words | The name comes from the words |
| The page could not be scrolled with the keyboard alone | The main area takes the focus |
| An open menu hid controls that could still take the focus | Menus no longer do |
| The second of two people who decided lost the message that somebody was faster | It stays |
| A very fast double click on Execute could start two executions, when the first answer came between the two clicks | The second click is ignored until half a second after the answer. Approving, denying, cancelling and resuming also send one request at a time |

The nine new tests and the ones that were changed found one more, between the interface and the
governed backend:

| Fault | Fix |
|---|---|
| A suspended agent was missing from the list of agents, so nobody could reinstate it in the interface | `GET /workspace` lists it, with `available: false` |

## What the automatic review found

This is about #29.

Proofline reviewed the pull request and raised four points. All four were right, and are fixed with tests
that fail on the earlier code:

| Fault | Fix |
|---|---|
| These documents said that sending again after a lost answer finds the same execution. The backend of that time did not read the key for that | The documents were corrected. Since #30 the backend reads the key, and a browser test checks it |
| Before a resume, the warning left out held calls that somebody approved since, and calls that failed on the way | It named them. Since #30 the backend repeats no action that was done, so the warning is gone |
| Changing the view during an upload forgot it, so the image could join the next objective | What is in progress belongs to the draft and not to the view |
| Text written while an objective was being sent was lost | The field waits. What is chosen meanwhile stays for the next objective |

## With a real model

**Before #30, and not again since.**

The screenshots and recordings of the project were made in separate work, with this interface, the
real backend and Qwen 2.5 running locally in Ollama. All ten pages and ten recorded flows worked,
without console errors or failed requests. They were made again after the last fix. The first round
found six more details, all fixed:

- The audit log cut the names of tools as if they were identifiers.
- While the plan was being written, agents read "Not needed here" instead of "Waiting for the plan".
- The text of the graph was too small with eight parts. The cards are narrower and the text larger.
- Escape in the Immersive view closed an open agent and left the view as well.
- The activity covered a label in the Immersive view.
- After Deny, the reason and its button could open out of sight in a long request.

## The last browser run

All 42 ran together and **all passed**, in 305 seconds. Nothing was skipped and nothing was tried twice.
After that run one sentence on the page of a suspended agent changed. The tests of that page and the browser
test of suspension passed again on it.

## The same design as before

The production builds of `main` at `f850de5` and of #31 ran side by side on the same backend and the same
data. Twelve pages were photographed at the size of a desktop and of a phone. The 24 pairs differ in at
most 0.012% of their pixels: a response time that is measured live, and the smoothing of letters in the top
bar. Two pictures of the same build differ in the same way. No style, theme, image or package changed.

## Docker

Run by hand on a Docker daemon of its own, with real containers:

| What | Result |
|---|---|
| Production stack: secrets in files, Redis and Qdrant with keys, health and readiness, a failing dependency, backup and restore, a damaged backup, graceful stop | Passed |
| Development stack | Passed |
| Upgrade from `cd0f09a` on the same volume: an old execution can be read, and a request opened before the upgrade is approved and acts once | Passed |
| Sign-in through the interface in the production stack, the flags of its cookie, a sign-in from another site | Passed |
| The backend killed with `SIGKILL` while an execution waits, then approved: the same execution ends, and the CRM has one note | Passed |
| The interface restarted: the session goes on with the same `SESSION_SECRET` and is refused with another. A short secret stops it from starting | Passed |
| No key, token or password in any container's log | Passed |

**One difference from the Dockerfiles in the repository**: this machine reaches the internet through a proxy
with its own certificate, so the images were built with one more line that trusts it. CI builds the unchanged
files, and starts both stacks with them.

## The backend run

By hand, the full suite gave 2,172 passed and 3 skipped in 181 seconds. Two of the three need Redis and
passed apart, on `main` at `fc5584a`, with a real one. The third needs Qdrant. CI runs all three with real
services.

The security audit of #30 added tests for what no test covered: credentials in the errors of tools, model
providers and crashes, looked for in the whole database, and approvals of requests that do not say who asked.

## Not covered

- Real Slack, a real external system, and a hosted model. A real local model only before #30.
- Images in objectives: component tests only, not in the browser.
- The shared-key sign-in: component and server tests only.
- Browsers other than Chromium, screen readers, and real phones. Sizes were emulated.
- Load, many people at once, and long sessions.
- A server of its own, over HTTPS. The stacks ran on one machine.
- CI does not run the browser tests yet.

## Run them

```bash
cd backend && pip install -e ".[dev]" && pytest -q && ruff check .
cd ../frontend && npm ci
npm run lint && npm run typecheck && npm test
npx playwright install chromium     # once
npm run build && npm run e2e
```
