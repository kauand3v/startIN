# startIN test report

Tests of the Control Center and of the backend route it added, run on December 23 and 24, 2026. The
last browser run and CI are on the code of pull request
[#29](https://github.com/kauand3v/startIN/pull/29), over `main` at `cd0f09a`. **Every number here comes from a run that was made.** What
was not run is listed as such.

## Result

| Suite | Result |
|---|---|
| Frontend, unit and component (Vitest) | **323 passed**, 0 failed, 28 files |
| Browser, end to end (Playwright) | **33 passed**, 0 failed, in one run. Run by hand. See [below](#the-last-browser-run) |
| Backend (pytest) | **1,782 passed**, 0 skipped, in CI with Python 3.11 and 3.12. See [below](#the-backend-run) |
| Types (`tsc --noEmit`) and lint (`eslint .`, and `ruff check .` in `backend/`) | No findings |
| Clean install (`npm ci`), Vitest and production build | Passed with Node.js 20 in CI, and with Node.js 22 by hand |
| Known vulnerabilities (`npm audit`) | 0 |
| Docker images, Compose, smoke tests | **Passed in CI**. What that covers is [below](#docker) |
| With a real model | By hand only. See [below](#with-a-real-model) |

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
| An answer that is lost after the backend took the objective | 1 |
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

## What the automatic review found

Proofline reviewed the pull request and raised four points. All four were right, and are fixed with tests
that fail on the earlier code:

| Fault | Fix |
|---|---|
| These documents said that sending again after a lost answer finds the same execution. The backend on `main` does not read the key for that. The tests only checked that the key was sent | The interface says that the execution may have started, and links to the list. The documents are corrected |
| Before a resume, the warning left out held calls that somebody approved since, and calls that failed on the way | It names them, with the reason |
| Changing the view during an upload forgot it, so the image could join the next objective | What is in progress belongs to the draft and not to the view |
| Text written while an objective was being sent was lost | The field waits. What is chosen meanwhile stays for the next objective |

## With a real model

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

All 33 ran together after the fixes of the automatic review, and **all passed**. Before the review, the
32 tests of that time also passed in one run.

The first full run on the finished code gave 31 passed and 1 failed: the double click described above, a
real fault. After the fix it passed 12 times in a row. The repeated runs also showed a mistake in a test. The
scripted Researcher worked for 0.6 seconds and the interface asks once per second, so it could go from
waiting to done without being seen at work. It now works for two seconds in that test. A real task that
short can be missed in the same way: the interface then shows it as done, which is true.

## Docker

There is no Docker where this was built, so these ran on GitHub, on the pull request. CI built both
images and started the development and the production stack. In the production stack it checked that
the Control Center answers and opens its first page. **It did not sign in to it there**: every page
behind the sign-in was tested outside Docker.

## The backend run

The full suite runs in CI with a real Redis and Qdrant. By hand, before the pull request, it gave 1,739
passed and 3 skipped, with 9 errors and 3 failures. None were in the code: text recognition packages
were missing there, and the audit linked to a report that was not written yet. The new route has 11 tests
of its own: roles, tenants, both sign-in modes, flags, and no secret in the answer.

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
