# startIN — Control Center (frontend)

> Next.js 14 · React 18 · TypeScript · TailwindCSS.
> The Control Center is a companion app to the startIN backend.
> Current scope: a status overview that reports backend health.

**Naming note:** the product name is **startIN**. The npm package
(`koreai-frontend`), the container image (`ghcr.io/kauand3v/koreai-frontend`) and
the Slack app manifest still use `KoreAI`. This document does not rename them.
The GitHub repository itself is now `kauand3v/startIN` (renamed from
`kauand3v/KoreAI`).

## At a glance

| | |
|---|---|
| **What it is** | The Control Center web app for startIN. Currently it shows the backend health status. |
| **Scope (this phase)** | `/` overview (health poll) and `/api/health` server-side proxy. `/dashboard` is an earlier prototype, not wired to the backend. |
| **Not in scope yet** | Runs, documents, approvals, usage, audit — all of those are planned (see top-level README, "Planned"). |
| **Backend contract** | Calls `GET {API_URL}/health`. Never contacts the backend from the browser — all traffic goes through the Next.js server. |
| **Maturity** | Phase 1 scope. Pre-alpha, same as the backend. |

## Table of contents

- [Routes](#routes)
- [What is implemented](#what-is-implemented)
- [Prototype carried over](#prototype-carried-over)
- [Configuration](#configuration)
- [Scripts](#scripts)
- [Structure](#structure)
- [Security notes](#security-notes)
- [Testing](#testing)
- [Known limits](#known-limits)
- [Planned](#planned)

## Routes

| Route | Status | Purpose |
|---|---|---|
| `/` | Functional | Overview: backend health (Healthy / Degraded / Unreachable), version, service, environment, latency, last check time. |
| `/api/health` | Functional | Server-side proxy that calls `GET {API_URL}/health` on the backend. The browser never calls the backend directly. |
| `/dashboard` | Experimental | Earlier prototype dashboard (charts, policy form, telemetry store). Simulated data, not connected to the backend. Kept unchanged apart from a "simulated" label. |

## What is implemented

- **`/` Overview**
  - Polls the backend health every **15 s**.
  - Statuses:
    - **Healthy** — backend answered `200` with `status: "ok"`.
    - **Degraded** — backend answered with a status other than `ok`.
    - **Unreachable** — network error, timeout after **5 s**, HTTP error, or invalid payload.
  - Shows: version, service, environment, latency, last check time.
- **`/api/health` proxy**
  - Server-side route; browser never sees the backend URL.
  - Error messages sent to the browser do not include the backend URL.
  - Backend needs no CORS configuration (only the Next.js server talks to it).

## Prototype carried over

- **`/dashboard`** — earlier experimental dashboard with charts, a policy form and a
  simulated telemetry store. Data is fabricated and it is **not** connected to the
  backend. Kept for reference with a visible label. Nothing in this phase wires it
  to real endpoints; the planned Control Center screens (runs, documents,
  approvals, usage) are a separate piece of work.

## Configuration

| Variable | Purpose | Default |
|---|---|---|
| `API_URL` | Backend base URL, read by the Next.js server at runtime | `http://localhost:8000` |
| `NEXT_PUBLIC_API_URL` | Fallback if `API_URL` is unset | — |

Both are server-side. Nothing in the browser bundle should ever embed the
backend URL.

## Scripts

```bash
npm ci               # install from the lockfile
npm run dev          # http://localhost:3000
npm run lint
npm run typecheck
npm test             # vitest: health client, config, status card
npm run build        # standalone output for Docker
```

`npm run build` produces a standalone Next.js output, so the Docker image can
run it without the full `node_modules` tree.

## Structure

```
src/
├── app/              # routes: /, /dashboard, /api/health
├── components/       # shared UI (dashboard shell, prototype widgets)
├── features/status/  # backend health card + polling hook
├── hooks/            # prototype telemetry simulation
└── lib/              # config (API_URL) and API clients
```

## Security notes

- **No direct browser → backend traffic.** All backend calls go through
  `/api/health` on the Next.js server. This means the backend needs no CORS
  headers, and its internal URL is never part of the JavaScript bundle.
- **Errors don't leak the backend URL.** The proxy strips it from any error
  returned to the browser.
- **No authentication in the frontend.** The Control Center does not hold API
  keys; the `/health` endpoint is unauthenticated by design. Any future route
  that requires a key must proxy through the server, not call the backend from
  the browser.

## Testing

```bash
npm test
```

Vitest + Testing Library cover:
- the health client (parsing, error paths, timeout behavior),
- the config loader (`API_URL` resolution, fallback to `NEXT_PUBLIC_API_URL`),
- the status card (Healthy / Degraded / Unreachable rendering).

No test calls the real backend; `fetch` is mocked.

## Known limits

- **Health only.** No run, document, approval or usage screens yet — those are
  the planned Control Center features (see the top-level README, "Roadmap").
- **No streaming.** The overview polls every 15 s. There is no SSE or WebSocket.
- **No auth.** The overview is unauthenticated and shows only non-sensitive
  fields (`status`, `service`, `version`, `environment`, `timestamp`).
- **`/dashboard` is a prototype.** Data is simulated; do not treat it as a live
  view of anything.
- **No SSR data fetching.** All backend calls are made from the Next.js server
  at request time. The health card is a client component that polls the proxy.

## Planned

- **Run screens** — list of runs, run detail (tasks, citations, review, usage,
  cost), trace viewer.
- **Document screens** — upload, status, list, delete; search.
- **Approval screens** — pending approvals, approve/reject with compare-and-set
  guarantee on the backend.
- **Usage & audit** — per-tenant usage grouped by model/day/run; audit log view.
- **Auth** — proxy a bearer token from the browser to the backend, keep the key
  server-side where possible.
- **Streaming** — SSE or WebSocket once the backend adds it (currently
  poll-based).

Each planned item depends on a matching backend capability. Nothing in this
list should be read as available until it is merged and tested.

## Further documentation

| Document | Contents |
|---|---|
| `../README.md` | Top-level startIN README: positioning, architecture, roadmap, limitations. |
| `../backend/README.md` | Backend reference: config, agents, knowledge, tools, security. |
| `../infrastructure/README.md` | Compose stacks (development and production). |
| `../docs/deployment.md` | Production runbook. |
```
