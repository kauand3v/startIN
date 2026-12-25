# Getting started

From a clone to a first run, and then documents, tools and approvals. Everything here runs on your machine.

- [What you need](#what-you-need)
- [1. Get the code](#1-get-the-code)
- [2. Start it](#2-start-it)
- [3. Your first run](#3-your-first-run)
- [4. Ask a document](#4-ask-a-document)
- [5. Let an agent act](#5-let-an-agent-act)
- [6. Use keys and roles](#6-use-keys-and-roles)
- [Without Docker](#without-docker)
- [When something does not work](#when-something-does-not-work)

## What you need

| | |
|---|---|
| Docker with Compose v2 | For the stack below. [Without Docker](#without-docker) also works. |
| A model | Ollama, included as an option, or a key for OpenAI, Anthropic or Google. |
| A browser or `curl` | The Control Center and the API do the same work. The examples here use the API. |

Local models need memory: `llama3.1` is a download of several gigabytes.

CI starts the stacks but calls no model in them, so this path has not been recorded from end to end yet. [What has been tested](../README.md#what-has-been-tested-and-how) has the details.

## 1. Get the code

```bash
git clone https://github.com/kauand3v/startIN.git
cd startIN
```

## 2. Start it

Create the settings file, turn the runs API on and give it a key:

```bash
cp infrastructure/compose/.env.example infrastructure/compose/.env
export RUNS_API_KEY=$(openssl rand -hex 32)
sed -i.bak -e "s/^RUNS_API_ENABLED=.*/RUNS_API_ENABLED=true/" \
           -e "s/^RUNS_API_KEY=.*/RUNS_API_KEY=$RUNS_API_KEY/" infrastructure/compose/.env
```

**With a local model**

```bash
alias dc="docker compose -f infrastructure/compose/docker-compose.yml --profile ollama"
dc up -d --build
dc exec ollama ollama pull llama3.1
```

**With a hosted model**, set these in `infrastructure/compose/.env` and leave the profile out:

```bash
OPENAI_API_KEY=<your key>
DEFAULT_MODEL=openai/gpt-4o-mini
```

```bash
alias dc="docker compose -f infrastructure/compose/docker-compose.yml"
dc up -d --build
```

Check it:

```bash
curl localhost:8000/health
curl localhost:8000/ready
```

| Address | What |
|---|---|
| <http://localhost:8000/docs> | Interactive API |
| <http://localhost:3000> | Control Center. Sign in with `$RUNS_API_KEY` and a workspace, for example `acme` |
| <http://localhost:6333> | Qdrant |

## 3. Your first run

```bash
H=(-H "X-API-Key: $RUNS_API_KEY" -H "X-Tenant-ID: acme")

curl -X POST localhost:8000/api/v1/runs "${H[@]}" -H 'Content-Type: application/json' \
  -d '{"objective": "Compare fixed-price and time-and-materials contracts for a six-month project."}'
```

The answer has an `id` and `status: "planning"`. Poll it until the status is `completed`:

```bash
RUN=<the id>
curl localhost:8000/api/v1/runs/$RUN "${H[@]}"
curl localhost:8000/api/v1/runs/$RUN/trace "${H[@]}"
```

Read `output` for the result, `review` for the Reviewer's verdict and `tasks` for who did what. To skip planning and use one agent, add `"agent": "analyst"`.

## 4. Ask a document

Turn on memory and knowledge in `infrastructure/compose/.env`:

```bash
MEMORY_ENABLED=true
KNOWLEDGE_ENABLED=true
```

```bash
dc exec ollama ollama pull nomic-embed-text      # or set EMBEDDING_MODEL=openai/text-embedding-3-small
dc up -d backend
```

Upload a PDF that has a text layer, wait for `ready`, and ask:

```bash
curl -X POST "localhost:8000/api/v1/knowledge/documents?filename=notice.pdf" "${H[@]}" \
  -H "Content-Type: application/pdf" --data-binary @notice.pdf
curl localhost:8000/api/v1/knowledge/documents "${H[@]}"

curl -X POST localhost:8000/api/v1/runs "${H[@]}" -H 'Content-Type: application/json' \
  -d '{"objective": "What is the submission deadline?"}'
```

The output cites passages as `[S1]`, and `citations` gives the file, page and excerpt.

## 5. Let an agent act

Tools come from a file. Start from the example, then set your application's address, its operations and which agents may use them:

```bash
cp backend/tools.example.json infrastructure/compose/config/tools.json
cp infrastructure/compose/connectors.env.example infrastructure/compose/connectors.env     # credentials go here
```

Set `TOOLS_ENABLED=true` in `infrastructure/compose/.env`, then:

```bash
dc up -d backend
curl localhost:8000/api/v1/tools "${H[@]}"

curl -X POST localhost:8000/api/v1/runs "${H[@]}" -H 'Content-Type: application/json' \
  -d '{"objective": "Add a note to the Acme contact: proposal sent today"}'
```

The note is not written yet. The run is `waiting`, for you:

```bash
curl "localhost:8000/api/v1/approvals?status=pending" "${H[@]}"
curl -X POST localhost:8000/api/v1/approvals/<approval id>/approve "${H[@]}"
```

The note is written, and the run goes on to its result. [Governance](governance.md) explains the rules. Slack can do the same with buttons: see [`integrations/slack/README.md`](../integrations/slack/README.md).

## 6. Use keys and roles

The shared key can do everything for every tenant. For more than one person, set `AUTH_MODE=api_keys` in `infrastructure/compose/.env` and create keys:

```bash
dc up -d backend
dc exec backend python -m app.security keys create --tenant acme --name "ana" --role approver
H=(-H "Authorization: Bearer <the key>")
```

The tenant now comes from the key. [Roles](governance.md#roles) lists what each one can do.

To put it on a server, follow [Deployment](deployment.md).

## Without Docker

Backend, with Python 3.11 or newer. Save this as `backend/.env`:

```bash
RUNS_API_ENABLED=true
RUNS_API_KEY=<at least 32 characters>
DEFAULT_MODEL=ollama/llama3.1
MEMORY_ENABLED=true
```

```bash
cd backend
python -m venv .venv
source .venv/bin/activate             # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000 --env-file .env
```

> [!NOTE]
> Keep `--env-file .env`. Without it the backend reads only part of the file, and `DEFAULT_MODEL` is ignored. [Configuration](configuration.md#where-to-set-them) explains why.

Control Center, in another terminal, with Node.js 20.19+, 22.13+ or 24+:

```bash
cd frontend
npm ci
npm run dev
```

Documents need a Qdrant server: `docker run -p 6333:6333 qdrant/qdrant:v1.20.4`.

## When something does not work

| What you see | Why, and what to do |
|---|---|
| The backend exits at once | It refuses an invalid setting. The last lines of `dc logs backend` name it. |
| `404` on `/api/v1/runs` | `RUNS_API_ENABLED` is off, or the backend was not restarted after the change. |
| `401` | Wrong key. With `api_keys`, the shared key no longer works. |
| `422 … X-Tenant-ID` | With the shared key, send the tenant header. |
| A run fails with `all models failed` | The model is not reachable or not pulled. The `error` names the address it tried. |
| A task times out | A local model is slow. Raise `AGENT_TASK_TIMEOUT_SECONDS`, `LLM_TIMEOUT_SECONDS` and `RUN_TIMEOUT_SECONDS`. |
| The plan is invalid | Small models may not answer with valid JSON. Name an `agent` to skip planning, or use a stronger model for the `planner` [route](providers.md#routes-one-chain-per-agent). |
| A document is `failed` | Read its `error`. Scans without text and protected PDFs are not supported. |
| A tool was not called | Check `GET /api/v1/tools`: is it granted to that agent? |

Stop everything with `dc down`, or `dc down -v` to delete the data too.
