# Frontend

The **Control Center** is the web application of startIN. Today it has one working screen: the health of the backend.

- [What works today](#what-works-today)
- [How it talks to the backend](#how-it-talks-to-the-backend)
- [Run it](#run-it)
- [Structure](#structure)
- [Tests](#tests)
- [What comes next](#what-comes-next)

## What works today

| Route | Status | What it shows |
|---|---|---|
| `/` | **Working** | Whether the backend is healthy, its version, environment, latency and the time of the last check. Refreshes every 15 seconds. |
| `/api/health` | **Working** | The server-side proxy behind that page |
| `/dashboard` | **Simulated** | A prototype from the earlier code base. Its numbers are generated in the browser and mean nothing. |

There are no screens for runs, approvals, documents, usage or audit, and no sign-in. All of that is available through the [API](api-reference.md).

![The Control Center overview, showing the backend as healthy](../assets/screenshots/10-system-health.webp)

The page still shows the product's first name, KoreAI. More about this capture is in [Screenshots](screenshots.md).

**Statuses on the overview**

| Status | When |
|---|---|
| Healthy | The backend answered `200` with `status: "ok"` |
| Degraded | It answered with another status |
| Unreachable | Network error, HTTP error, invalid answer, or no answer in 5 seconds |

The overview reads `GET /health` only. It does not show the state of the database, Qdrant or the model providers.

## How it talks to the backend

```mermaid
sequenceDiagram
    participant B as Browser
    participant N as Next.js server
    participant S as startIN backend

    loop every 15 seconds
        B->>N: GET /api/health
        N->>S: GET /health
        S-->>N: status, version, environment
        N-->>B: result and latency, never cached
    end
```

The browser never calls the backend. That keeps the backend's address out of the JavaScript bundle and removes the need for CORS. When the backend cannot be reached, the message the browser gets does not include the address.

## Run it

```bash
cd frontend
npm ci
npm run dev
```

It opens on <http://localhost:3000>. Set `API_URL` when the backend is not on `http://localhost:8000`. Node.js 20.19+, 22.13+ or 24+ is required.

```bash
npm run build && npm start      # production build
```

## Structure

```text
frontend/src/
├── app/                 Routes: /, /dashboard, /api/health
├── features/status/     Health card, polling hook
├── lib/                 Backend address, health client with response validation
├── components/          Page shell, and the prototype's charts and form
├── hooks/, store/       The prototype's simulation
└── schemas/             The prototype's form
```

Recharts, Zustand and React Hook Form are used only by the prototype.

## Tests

```bash
npm run lint
npm run typecheck
npm test
```

26 tests cover the health client, the address setting, the polling hook and the status card. `fetch` is mocked, and there are no browser tests. CI also builds the application and its image.

## What comes next

A new Control Center with screens for runs, approvals and the rest is [in progress](roadmap.md#frontend) and is not on `main`. This page describes `main`, and changes with it.
