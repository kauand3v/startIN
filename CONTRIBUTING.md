# Contributing to startIN

Thank you for looking into it. This page says how to set up, what a change needs and how it is reviewed.

> [!NOTE]
> startIN Community Edition, the code in this repository, is under the [MIT License](LICENSE). Contributions come in under the same licence. Open an issue before you write a larger change, so that its direction is clear first.

- [Report a problem or suggest something](#report-a-problem-or-suggest-something)
- [Set up](#set-up)
- [Run the checks](#run-the-checks)
- [Make a change](#make-a-change)
- [What a change needs](#what-a-change-needs)
- [Pull requests](#pull-requests)
- [Where things are](#where-things-are)

## Report a problem or suggest something

[Open an issue](https://github.com/kauand3v/startIN/issues) with what you did, what you expected and what happened. The `X-Request-ID` of the response and the log lines that carry it help. Remove keys, prompts and documents first.

**Not for vulnerabilities.** Read [SECURITY.md](SECURITY.md).

## Set up

You need Python 3.11 or newer and Node.js 20.19+, 22.13+ or 24+. Docker is needed only for the stacks.

```bash
git clone https://github.com/kauand3v/startIN.git
cd startIN

cd backend
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

cd ../frontend
npm ci
```

[Getting started](docs/getting-started.md) shows how to run the application.

## Run the checks

These are the checks CI runs. All must pass.

```bash
# in backend/
ruff check .
ruff format --check .
pytest

# in frontend/
npm run lint
npm run typecheck
npm test
npm run build
```

Tests need no network, no key and no model. Providers, Slack, connectors and Docker are simulated. Three tests are skipped unless Qdrant and Redis are running, as they are in CI:

```bash
docker run -d -p 6333:6333 qdrant/qdrant:v1.20.4
docker run -d -p 6379:6379 redis:8.12-alpine
QDRANT_TEST_URL=http://localhost:6333 REDIS_TEST_URL=redis://localhost:6379/0 pytest
```

Changes to the Control Center also have browser tests. They start the production build and the real backend, with a scripted model, and do not run in CI yet:

```bash
# in frontend/, once: npx playwright install chromium
npm run build && npm run e2e
```

With Docker, you can also test the stacks. Each script builds, starts, checks and removes its own copy:

```bash
infrastructure/compose/smoke-test.sh
infrastructure/compose/prod-smoke-test.sh
```

CI tests the backend on Python 3.11 and 3.12.

## Make a change

1. For anything larger than a fix, open an issue first and agree on the approach.
2. Branch from `main`. Use a short name that says what it is, such as `fix/attachment-purge` or `docs/restore-runbook`.
3. Keep one purpose per pull request.
4. Write the test first when you fix a bug, and check that it fails without the fix.

## What a change needs

| | |
|---|---|
| **Tests** | For the behaviour, including what must be refused. No real network calls. |
| **Off by default** | A new capability that spends money, opens a route or reaches another system sits behind a flag. |
| **Strict startup** | A setting that makes no sense stops the backend with a message that names it. |
| **A permission** | Every new route declares one. A test fails otherwise. |
| **Tenant** | Data belongs to a tenant, and another tenant's data answers `404`. |
| **No secrets or content in logs** | Log ids, names and counts. Never prompts, outputs, arguments or keys. |
| **Documentation** | Follow the [documentation policy](docs/DOCUMENTATION_MAINTENANCE.md). Its impact review is part of the change, not a follow-up. |

Code style is what Ruff and ESLint enforce. Comments explain why, not what.

## Pull requests

Describe what changes and why, what you tested and how, and what you did **not** test. If the change alters defaults, stored data or an API response, say so at the top and add it to "Before you upgrade" in the [changelog](CHANGELOG.md).

Say what is true. If a part is incomplete, write that it is.

## Where things are

| I want to change | Look in |
|---|---|
| An agent or its prompt | `backend/app/agents/` |
| Planning or execution | `backend/app/orchestration/` |
| A model provider | `backend/app/core/llm/`, with [this guide](docs/providers.md#add-a-provider) |
| Tools, grants, approvals | `backend/app/tools/` |
| A route | `backend/app/api/routes/`, and [the API reference](docs/api-reference.md) |
| The Control Center | `frontend/src/` |
| Containers and stacks | `infrastructure/compose/` |

`prototypes/` is old code that the product does not use. Please do not build on it.
