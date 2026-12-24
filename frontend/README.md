# startIN Control Center

The web interface of startIN: give an objective, follow the agents that work on it, decide what
they may do outside, and read the result. Next.js 16, React 19, TypeScript, Tailwind CSS 3.

The product is called **startIN**. The npm package and the container image still carry the earlier
name, `koreai-frontend`.

| | |
|---|---|
| **What it shows** | Only what the backend reports. What the backend cannot tell is said to be unavailable. |
| **How it connects** | The browser talks to this app's server, and that server to the backend. The API key never stays in the browser. |
| **What it needs** | A backend with `RUNS_API_ENABLED=true` and an API key. |
| **Maturity** | Pre-alpha, like the backend. |

More: [what was built and what is left](../STARTIN_FRONTEND_IMPLEMENTATION.md),
[every backend call](../STARTIN_API_MAPPING.md), [test results](../STARTIN_TEST_REPORT.md) and
[the audit it started from](../STARTIN_FRONTEND_AUDIT.md).

## Run it

```bash
# 1. The backend, in one terminal. See ../backend/README.md for the models.
cd backend
export RUNS_API_ENABLED=true AUTH_MODE=api_keys SQLITE_PATH=data/startin.db
python -m app.security keys create --tenant acme --name "Ana" --role admin   # prints the key once
uvicorn app.main:app --port 8000

# 2. The Control Center, in another.
cd frontend
npm ci
npm run dev      # http://localhost:3000
```

Open the address and sign in with the key. `MEMORY_ENABLED`, `KNOWLEDGE_ENABLED`, `TOOLS_ENABLED` and
the image flags of the backend turn on the matching parts of the interface. A part that is off says
so, with the name of its setting.

To try the interface without a model or an account anywhere, use the backend of the browser tests. It
is the real backend. Only the model, the CRM and the vector database outside it are scripted, so the
answers mean nothing:

```bash
python3 e2e/stack.py                               # keys in e2e/.stack.json
API_URL=http://127.0.0.1:8100 npm run dev
```

## Settings

All are read by the Next.js server when it runs. None reaches the browser. See
[.env.example](.env.example).

| Variable | Meaning | Without it |
|---|---|---|
| `API_URL` | Address of the backend | `NEXT_PUBLIC_API_URL`, then `http://localhost:8000` |
| `SESSION_SECRET` | Encrypts the session cookie. At least 32 characters (`openssl rand -hex 32`) | A random one per process: a restart signs everybody out |
| `SESSION_SECRET_FILE` | A file that holds it. Wins over `SESSION_SECRET` | |
| `SESSION_COOKIE_SECURE` | `true`: the cookie travels over HTTPS only | Decided per request, from `X-Forwarded-Proto` or the address |

Several instances need the same `SESSION_SECRET`. The production Compose file sets
`SESSION_COOKIE_SECURE=true`, so sign in over HTTPS, or on `localhost`.

## Screens

| Address | What it is for |
|---|---|
| `/` | Command Center. The agents of the current execution, live activity, approvals and the composer. Three views: Command, Immersive and Focus |
| `/workspace` | Conversations, with what was said in each, and stored images |
| `/orchestration` | The plan of an execution as a graph or a timeline |
| `/agents`, `/agents/<name>` | What each agent is for, does now and did lately, with its models and tools |
| `/executions`, `/executions/<id>` | History, with filters. Result, tasks, timeline, tools and cost of one |
| `/governance` | Approvals, what each role may do, and the audit log |
| `/knowledge` | Documents, search and memory |
| `/integrations` | Model providers, tools and channels, with their last known state |
| `/system` | Health of the services, load, limits, use and cost |
| `/settings` | Motion, navigation and the session |
| `/dashboard` | The first prototype, with simulated numbers. Development only: a production build answers 404 |

`?run=<id>` on `/` and `/orchestration` chooses the execution, so such a link can be shared inside the
workspace. Signed out, every address shows the sign-in and then goes on to the page.

Shortcuts: `Ctrl K` finds pages, executions and actions, `n` goes to the composer, `g` and a letter
opens a page, `m` and a letter changes the view, and `?` lists them all.

## How it is built

```
src/
├── proxy.ts          Content-Security-Policy with a nonce for every page
├── server/           Session cookie, same-origin check, the allowed backend routes
├── app/              Routes. (app)/ holds the product, api/ the server side
├── lib/api/          Zod schemas, client, and every query and change (TanStack Query)
├── lib/              Pure logic: agent states, activity, graph, formats
├── stores/           Interface state only (Zustand): view, draft, notices
├── design/           Colour and shape of each agent
├── components/       Shell, execution parts, base elements
└── features/         One folder per screen
e2e/                  Browser tests and the backend they run against
tools/                Local production server, and the script that drew the backdrops
```

- **Live data is polled.** The backend has no event stream. A run in progress is read every second
  and everything else more slowly. A hidden tab reads nothing.
- **Motion follows the data.** An agent moves when its task runs. With reduced motion, from the
  device or the settings, everything stands still and says the same.
- **Statuses are never a colour alone.** Each has a word and a shape.

## Security

- The API key is exchanged for a cookie: AES-256-GCM, `HttpOnly`, `SameSite=Strict`, 12 hours.
- The server forwards a fixed list of backend routes and nothing else. The backend checks each
  permission. What the interface hides is a courtesy, not the protection.
- A change needs a header that another site cannot send, and the same origin.
- Text written by a model is shown without HTML and without loading images.
- An approval is sent once, never retried by itself, and shown as done only when the backend says so.

Signing out deletes the cookie. A copy of it would work until it ends, so revoke the key if a
computer was compromised.

## Tests

```bash
npm run lint
npm run typecheck
npm test                       # Vitest: logic, server, components
npm run build && npm run e2e   # Playwright: the production build and the real backend
```

`npm run e2e` starts everything it needs on ports 3100, 8100 and 8101. It needs Python with the
backend installed (`pip install -e "../backend[dev]"`). `E2E_PYTHON` names another interpreter. The
first time, `npx playwright install chromium` gets the browser.

## Limits

- No event stream, so a change shows up to a second later, and up to ten for the list of executions.
- The backend returns at most 100 executions, so the history and the numbers of each agent cover those.
- No model per execution, no editing of a plan, no time estimate, no voice recording: the backend has
  no route for the first three, and the fourth is left out for now.
- The interface is in English only.
