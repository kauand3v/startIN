# startIN test report

Tests of the Control Center and of the backend route it added, run on December 23 and 24, 2026 on
the working tree over `main` at `81bb73d`. **Every number here comes from a run that was made.** What
was not run is listed as such.

## Result

| Suite | Result |
|---|---|
| Frontend, unit and component (Vitest) | **315 passed**, 0 failed, 28 files |
| Browser, end to end (Playwright) | **All 32 pass, but not in one run**: the last full run had 1 failure, fixed since. See [below](#the-last-browser-run) |
| Backend (pytest) | **All passed**, 3 skipped, over two runs. See [below](#the-backend-run) |
| Types (`tsc --noEmit`) and lint (`eslint .`, and `ruff check .` in `backend/`) | No findings |
| Clean install (`npm ci`), Vitest and production build | Passed with Node.js 22, and with Node.js 20 before the last small fixes |
| Known vulnerabilities (`npm audit`) | 0 |
| Docker images, Compose, smoke tests | **Not run**: no Docker in this environment |
| With a real model | By hand only, on the version before the last fixes. See [below](#with-a-real-model) |

## How the browser tests work

`npm run e2e` starts the production build and the **real backend** with its database, sign-in,
permissions, orchestration and approvals. Nothing inside startIN is replaced. Only what is outside it
is scripted, in `frontend/e2e/stack.py`:

- a model server that speaks Ollama's API and returns fixed answers,
- a CRM that receives the notes that agents write,
- a small vector database.

So these tests show that the product works. They say nothing about the quality of a model's answers.

Every test also fails when the page logs an unexpected error.

### The twelve steps that were asked for

One test goes through them in order: the Command Center opens, an objective is sent, the backend
creates an execution, the plan appears, agents get their tasks, activity is live, a tool asks for
approval, the request is read in full, it is approved, the execution ends, the result is read, and it
is in the history. It checks in the CRM that the note was written once, and only after the approval.

### Everything else

| Case | Tests |
|---|---|
| Denying a request, and going on without the tool | 1 |
| Graph and timeline, and the three views on one execution | 2 |
| Cancelling and resuming | 1 |
| The same objective sent twice | 1 |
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

## With a real model

The screenshots and recordings of the project were made in separate work, with this interface, the
real backend and Qwen 2.5 running locally in Ollama. All ten pages and ten recorded flows worked,
without console errors or failed requests. That work found six more details, fixed since:

- The audit log cut the names of tools as if they were identifiers.
- While the plan was being written, agents read "Not needed here" instead of "Waiting for the plan".
- The text of the graph was too small with eight parts. The cards are narrower and the text larger.
- Escape in the Immersive view closed an open agent and left the view as well.
- The activity covered a label in the Immersive view.
- After Deny, the reason and its button could open out of sight in a long request.

## The last browser run

The last run of all 32 gave **31 passed and 1 failed**: the double click described above. It was a real
fault. After the fix, only the tests that use the changed code were run again, on the final build:

| Run again | Result |
|---|---|
| The double click, 12 times in a row | 12 passed |
| The other 8 tests of objectives and decisions | 7 passed at once. The one with the twelve steps failed, see below, and then passed 4 times of 4 |
| The 5 other tests that send an objective or read who may | 5 passed |

The failure in the twelve steps was in the test. The scripted Researcher worked for 0.6 seconds and the
interface asks once per second, so it could go from waiting to done without being seen at work. It
now works for two seconds in that test. A real task that short can be missed in the same way: the
interface then shows it as done, which is true.

So 14 of the 32 passed on the final build, and the other 18 on the build before the fix. The fix
touches only sending objectives, cancelling, resuming and deciding.

## The backend run

The full suite gave 1,739 passed and 3 skipped, with 9 errors and 3 failures. Two causes, neither in
the code:

- 9 errors and 2 failures came from text recognition packages missing in this environment. With the
  versions that the project pins installed, those two files gave 58 passed.
- 1 failure came from the documentation test: the audit linked to a report that was not written yet.
  With the reports in place it passes.

The 3 skipped need a running Redis and Qdrant (`REDIS_TEST_URL`, `QDRANT_TEST_URL`). The new route has
11 tests of its own: roles, tenants, both sign-in modes, flags, and no secret in the answer.

## Not covered

- Images in objectives: component tests only, not in the browser.
- The shared-key sign-in: component and server tests only.
- Suspending agents: written for a backend change that is not merged, never run against it.
- Browsers other than Chromium, screen readers, and real phones. Sizes were emulated.
- Load, many people at once, and long sessions.
- The governance backend that is not merged. Run these tests again on top of it.
- CI does not run the browser tests yet.

## Run them

```bash
cd backend && pip install -e ".[dev]" && pytest -q && ruff check .
cd ../frontend && npm ci
npm run lint && npm run typecheck && npm test
npx playwright install chromium     # once
npm run build && npm run e2e
```
