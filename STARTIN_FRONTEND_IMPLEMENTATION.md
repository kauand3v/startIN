# startIN frontend implementation

What was built in pull requests [#29](https://github.com/kauand3v/startIN/pull/29) and
[#31](https://github.com/kauand3v/startIN/pull/31), what works, what does not, and what is left before
production. The state before it is in [STARTIN_FRONTEND_AUDIT.md](STARTIN_FRONTEND_AUDIT.md).

| | |
|---|---|
| **State** | #29 is in `main`. #31 adapts it to the governed backend of [#30](https://github.com/kauand3v/startIN/pull/30). **Not deployed anywhere** |
| **Runs against** | The real backend. No screen of the product holds sample data |
| **Checked by** | 343 unit and component tests, 42 browser tests against the real backend, and the backend's own suite. See [STARTIN_TEST_REPORT.md](STARTIN_TEST_REPORT.md) |
| **Not checked** | A server of its own over HTTPS, real Slack, and load. A real model was used by hand only, before #30 |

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

- **Objectives**: write, send, follow, cancel, resume. A double click gives one execution. When no
  answer comes, the page says that the execution may have started anyway, and sending the same draft
  again opens that one.
- **Executions**: history with status and text filters, tasks, dependencies, timeline, tool calls,
  retries, review, citations, tokens and cost. Download as text or JSON.
- **Orchestration**: the plan as a graph or a timeline, with what each task did.
- **Agents**: state from the running tasks, recent work, models and tools of each one.
- **Approvals**: the exact arguments, the agent, the risk and the time left. Approve or deny, and the
  execution that waited goes on by itself.
- **Actions in doubt**: an action that was sent and got no answer holds its execution until a person
  says what happened.
- **Suspension**: an admin suspends and reinstates an agent, with a reason. A suspended one stays in
  the list.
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

## Changes to the backend

| File | Change |
|---|---|
| `backend/app/api/routes/workspace.py` | `GET /api/v1/workspace`: caller, features, limits, agents, providers. Read-only, without secrets. #31 lists suspended agents too, with `available` |
| `backend/app/core/llm/circuit.py` | Remembers whether the last call to a model answered |
| `backend/app/agents/base.py`, `llm_agent.py` | `role`, the description of an agent without its tools |
| `backend/app/main.py` | Registers the route and gives it the model router |
| `backend/tests/test_workspace_api.py` | 12 tests |
| `infrastructure/compose/*.yml` | `SESSION_SECRET` in both files, `SESSION_COOKIE_SECURE` in the production one |

#31 also closed two gaps that its security audit found:

| File | Change |
|---|---|
| `backend/app/core/llm/errors.py`, `backend/app/orchestration/engine.py` | A credential that a provider or a crash repeats in its error text is removed before the error is stored |
| `backend/app/tools/approvals.py` | With `TOOL_APPROVAL_SECOND_PERSON`, a request that does not say who asked for it cannot be approved |

No existing route changed its path or lost a field.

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
| Double submission | A double click on Execute gives one execution, and so does the same request sent twice. Tested in the browser, and across a restart of the backend in the Docker stack |
| Secrets in what is stored | An agent that puts a credential in a tool call gets it refused, and the value is in no table of the database. Tested in the browser suite and in the backend's |
| Errors | The backend's own message for expected problems, never a stack trace |
| Dependencies | `npm audit`: 0 known vulnerabilities on December 24, 2026 |

Known limits: the session is not stored on a server, so signing out does not end a stolen copy of
the cookie. It ends after 12 hours or when the key is revoked. The sign-in has no limit of attempts
of its own.

## What remains before production

1. **Real services.** Slack, a hosted model and a real external system have not been tried together with
   the governed backend. Every test here uses a scripted model and a scripted CRM.
2. **A second person for approvals.** Off by default. Turn on `TOOL_APPROVAL_SECOND_PERSON` when nobody
   should approve what they asked for.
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
| `README.md`, `README.pt-BR.md` | Yes, the interface is a public capability | Updated in both languages |
| `CHANGELOG.md`, `docs/roadmap.md`, `docs/frontend.md`, API reference, architecture | Yes: entries, the state of the interface, the new route, the session between browser and backend | Updated, with configuration, security, deployment and getting started |
| Screenshots and demos | Yes, everything visible changed | Ten and ten, captured from this interface running. See [the inventory](assets/INVENTORY.md) |
| Badges | The Next.js version | Updated, and one for the licence |

### Update report

| | |
|---|---|
| **Files updated** | `frontend/README.md`, `frontend/.env.example`, `backend/README.md`, `infrastructure/README.md`, `infrastructure/compose/.env.example`, the four reports, both READMEs, the changelog, the contribution guide and 13 pages of `docs/` |
| **Images added** | Ten screenshots and ten stills in `assets/`. The concept image was removed. `frontend/public/` has the mark and the backdrops that the interface uses |
| **Animations added** | Ten recordings, as MP4. Six also as GIF |
| **Badges changed** | Next.js 14 to 16. Added: MIT licence |
| **Links validated** | Relative links and anchors of every Markdown file, with `backend/tests/test_docs.py` |
| **Gaps** | No image of the workspace, settings and sign-in pages. No recording inside a Docker stack |
