# startIN frontend implementation

What was built on top of `main` at `81bb73d`, what works, what does not, and what is left before
production. The state before it is in [STARTIN_FRONTEND_AUDIT.md](STARTIN_FRONTEND_AUDIT.md).

| | |
|---|---|
| **State** | Working tree only. **Nothing was committed, pushed or deployed** |
| **Runs against** | The real backend. No screen of the product holds sample data |
| **Checked by** | 315 unit and component tests, 32 browser tests against the real backend, and the backend's own suite. See [STARTIN_TEST_REPORT.md](STARTIN_TEST_REPORT.md) |
| **Not checked** | A Docker image of this version. A real model was used by hand only, before the last fixes |

## What was implemented

| Area | Result |
|---|---|
| **Foundation** | Next.js 14 → 16, React 18 → 19, TypeScript strict, own design system from the reference image, own mark and backdrops |
| **Sign-in** | An API key becomes an encrypted, `HttpOnly` cookie. The key never stays in the browser |
| **Shell** | Navigation, search (`Ctrl K`), notices, keyboard shortcuts, phone navigation |
| **Command Center** | Agents of the current execution around the objective, live activity, approvals, composer, and three views |
| **Pages** | Workspace, Orchestration, Agents, Executions, Governance, Knowledge, Integrations, System, Settings |
| **Backend** | One read-only route, `GET /api/v1/workspace` |

The routes and their controls are in [frontend/README.md](frontend/README.md), and the backend call
behind each one in [STARTIN_API_MAPPING.md](STARTIN_API_MAPPING.md).

## Fully functional

Each of these was used in a browser against the real backend, with a scripted model.

- **Objectives**: write, send, follow, cancel, resume. Sending twice gives one execution.
- **Executions**: history with status and text filters, tasks, dependencies, timeline, tool calls,
  retries, review, citations, tokens and cost. Download as text or JSON.
- **Orchestration**: the plan as a graph or a timeline, with what each task did.
- **Agents**: state from the running tasks, recent work, models and tools of each one.
- **Approvals**: the exact arguments, the agent, the risk and the time left. Approve or deny.
- **Governance**: what each role may do, and the audit log for administrators.
- **Knowledge**: add, search and delete PDF documents, with the state of their processing.
- **Conversations**: start, continue, read and delete.
- **System**: services, load, limits, use and cost, recent failures.
- **Views**: Command, Immersive and Focus share one execution and one draft, so changing the view
  loses nothing.
- **Trouble**: backend stopped, provider failing, expired or already decided approval, role not
  allowed, failed execution, empty workspace. Each says what happened and what to do.

## Partially functional

| Part | What works | What does not |
|---|---|---|
| Images in objectives | Upload, the notice before a hosted model sees them, sending | Only covered by component tests, not in the browser tests |
| Provider state | Configured or not, paused, and the outcome of the last real call | No test of a connection on request, and nothing is known until a first call |
| Agent history | Built from the latest executions | One request per execution, and no further back than 100 |
| Shared-key mode | Sign-in asks for the workspace | Only covered by component and server tests |
| Integrations | Shows providers, tools and channels, with the setting that turns each on | Nothing is added or changed here, because the backend reads its settings when it starts |
| Agent suspension | Written for the governance change | Not shown on `main`, and not tested with that change |

## Depends on the backend

None of these is simulated. The interface says what is missing, or leaves the control out.

| Missing in the backend | Effect |
|---|---|
| Event stream | Polling, so up to a second of delay in an execution |
| Model choice per execution, plan editing | Shown, not changeable |
| Time estimate, processor and memory use | Said to be unavailable |
| Paging of executions | The 100 latest |
| Users, keys and roles over the API | Keys come from the command line |
| Memory that can be listed or edited, apart from conversations | Only conversations are shown |
| Idempotent resume | The interface warns when tools that already ran would run again |

## Changes to the backend

| File | Change |
|---|---|
| `backend/app/api/routes/workspace.py` | `GET /api/v1/workspace`: caller, features, limits, agents, providers. Read-only, without secrets |
| `backend/app/core/llm/circuit.py` | Remembers whether the last call to a model answered |
| `backend/app/agents/base.py`, `llm_agent.py` | `role`, the description of an agent without its tools |
| `backend/app/main.py` | Registers the route and gives it the model router |
| `backend/tests/test_workspace_api.py` | 11 tests |
| `infrastructure/compose/*.yml` | `SESSION_SECRET` in both files, `SESSION_COOKIE_SECURE` in the production one |

No existing route changed.

## Decisions worth knowing

- **Upgrade of the stack.** Next.js 14 had open advisories, several critical, and this app now holds
  credentials. `npm audit` reports none after the upgrade.
- **Polling, not a simulated stream.** Every step on screen carries the time the server gave it.
- **One 3D scene, only on the Command Center.** It is loaded apart, stops in a hidden tab, and is
  replaced by a drawing without WebGL or with reduced motion.
- **`/dashboard` answers 404 in production.** It was kept, with its simulated-data label, for
  development. The later instruction not to use fake production data is why a production build does
  not serve it.
- **Files removed**: `frontend/src/features/status/` (five files; the System page took over its
  health check) and `frontend/.eslintrc.json` (now `eslint.config.mjs`, as ESLint 9 wants).

## Security review

| Topic | State |
|---|---|
| Credentials | Key encrypted with AES-256-GCM in an `HttpOnly`, `SameSite=Strict` cookie. Checked in the browser: neither scripts nor storage can read it |
| Permissions | Decided by the backend on every call. Tested past the interface: a member's direct call to approve is refused |
| Cross-site requests | A change needs the same origin and a header that other sites cannot send |
| Script injection | Content-Security-Policy with a nonce. Model output is shown without HTML or images, and links show where they lead |
| Uploads | Type and size are checked by the backend. Files are served with a policy that lets them run nothing |
| Approvals | One request at a time, however often it is pressed, no automatic repetition, and the backend decides each one once. Tested with two people at the same time |
| Double submission | A double click on Execute gives one execution. Tested 12 times in a row in the browser |
| Errors | The backend's own message for expected problems, never a stack trace |
| Dependencies | `npm audit`: 0 known vulnerabilities on December 24, 2026 |

Known limits: the session is not stored on a server, so signing out does not end a stolen copy of
the cookie. It ends after 12 hours or when the key is revoked. The sign-in has no limit of attempts
of its own.

## What remains before production

1. **Merge with the governance work.** Tried on a copy: `backend/app/main.py` and `backend/README.md`
   conflict, in `main.py` where both add a line in the same two places, so both lines stay. Then run
   the browser tests on top of it, and add a screen for its unresolved operations, which this
   interface does not cover.
2. **Images and Compose.** Build the images and run the smoke tests. There was no Docker here.
3. **Node.js.** CI and the images use Node.js 20, which gets no more updates. Move both to 22 or 24.
4. **CI.** Add a job for `npm run e2e`. Today CI runs lint, types, unit tests and the build.
5. **A rehearsal.** Go through the main screens over HTTPS, with `SESSION_SECRET` set and the model
   you mean to use. So far only a local model was tried, by hand.
6. **Sign-in for people.** Keys shared by hand suit a small team. More needs single sign-on, which is
   a decision about the backend.
7. **Scale.** An event stream and paging, once 100 executions or many open tabs become normal.

Later: voice input, a screen to withdraw the image consent, other languages than English.

## Documentation

### Impact review

| Document | Affected | Done |
|---|---|---|
| `frontend/README.md` | Yes, it described the first prototype | Rewritten |
| `frontend/.env.example` | Yes, new settings | Rewritten |
| `backend/README.md` | Yes, new route | Section added |
| `infrastructure/README.md` | Yes, new settings | Added |
| `STARTIN_*` reports | New | Four files |
| `README.md`, `README.pt-BR.md` | Yes, the interface is a public capability | **Not changed.** They are being rewritten in separate work, which has the facts of this one |
| `CHANGELOG.md`, `docs/roadmap.md`, `docs/frontend.md`, API reference, architecture | Yes: entries, the state of the interface, the new route, the session between browser and backend | **Not changed**, for the same reason |
| Screenshots and demos | Yes, everything visible changed | Made in separate work, from this interface running |
| Badges | The Next.js version | Goes with the README |

### Update report

| | |
|---|---|
| **Files updated** | `frontend/README.md`, `frontend/.env.example`, `backend/README.md`, `infrastructure/README.md`, `infrastructure/compose/.env.example`, and the four reports |
| **Images added** | None in the documentation. `frontend/public/` has the mark and the backdrops that the interface uses |
| **Animations added** | None |
| **Badges changed** | None |
| **Links validated** | Relative links and anchors of every Markdown file, with `backend/tests/test_docs.py` |
| **Gaps** | The rows marked "Not changed" above have to be merged together with this work, or the READMEs will describe the earlier interface |
