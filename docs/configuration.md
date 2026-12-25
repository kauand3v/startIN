# Configuration

Every setting of startIN, with its default. A setting is an environment variable.

- [Where to set them](#where-to-set-them)
- [Four starting points](#four-starting-points)
- [Core](#core)
- [Feature switches](#feature-switches)
- [API access](#api-access)
- [Models](#models)
- [Agent runtime](#agent-runtime)
- [Guardian and Browser agent](#guardian-and-browser-agent)
- [Knowledge](#knowledge)
- [Memory](#memory)
- [Tools and approvals](#tools-and-approvals)
- [Slack](#slack)
- [Code sandbox](#code-sandbox)
- [Cache](#cache)
- [Multimodal](#multimodal)
- [Control Center](#control-center)
- [Secrets from files](#secrets-from-files)
- [Compose files](#compose-files)

## Where to set them

| You run | Put them in |
|---|---|
| The development stack | `infrastructure/compose/.env`, from `.env.example` |
| The production stack | `infrastructure/compose/production.env`, from `production.env.example`, and secret files in `infrastructure/compose/secrets/` |
| The backend by hand | The shell, or a file passed with `uvicorn app.main:app --env-file .env` |

An empty value means the default. An invalid value stops the backend at startup with the name of the setting.

> [!IMPORTANT]
> **Two cases where a setting is ignored without a message:**
>
> 1. **A `.env` next to the backend, without `--env-file`.** The backend finds that file by itself, but takes only the settings under [Core](#core) and [Feature switches](#feature-switches), and `AUTH_MODE`, `RUNS_API_KEY`, `METRICS_TOKEN` and the two run limits from it. `DEFAULT_MODEL`, provider keys and everything else in it are ignored. Pass the file with `--env-file` and all of them count.
> 2. **The development stack.** From its `.env` it passes only the variables listed in `docker-compose.yml`. Not listed: everything under [Multimodal](#multimodal), `VISION_MODELS`, the `BROWSER_*` limits, the `SANDBOX_*` limits, `KNOWLEDGE_MAX_CHUNKS`, `KNOWLEDGE_MAX_ACTIVE_INGESTIONS`, `QDRANT_TIMEOUT_SECONDS`, `SLACK_TIMEOUT_SECONDS`, `APP_NAME` and `SERVICE_NAME`. Put these in `infrastructure/compose/connectors.env`, which reaches the backend whole. The production stack passes `production.env` whole and does not have this limit.

## Four starting points

**Try agents locally**

```bash
RUNS_API_ENABLED=true
RUNS_API_KEY=<at least 32 characters: openssl rand -hex 32>
DEFAULT_MODEL=ollama/llama3.1
```

**Ask documents, with memory**: the above, and

```bash
MEMORY_ENABLED=true
KNOWLEDGE_ENABLED=true
EMBEDDING_MODEL=ollama/nomic-embed-text
```

**Act on business systems, with approval**: the above, and

```bash
TOOLS_ENABLED=true
TOOLS_CONFIG_PATH=/config/tools.json
CRM_API_TOKEN=<read by the connector that names it>
```

**Serve more than one person**

```bash
AUTH_MODE=api_keys
TENANT_PERMISSIONS_PATH=/config/tenants.json
RUNS_MAX_ACTIVE_PER_TENANT=3
RUN_MAX_TOKENS=100000
```

## Core

| Variable | Purpose | Default |
|---|---|---|
| `ENVIRONMENT` | `development`, `test` or `production` | `development` |
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` | `INFO` |
| `APP_NAME` / `SERVICE_NAME` | Title of the OpenAPI page / `service` in `/health` | `KoreAI` / `koreai-backend` |
| `APP_VERSION` | Version that `/health` and the OpenAPI page report. Leave it alone | version of the package |
| `SQLITE_PATH` | Database file | `data/koreai.db` |
| `SHUTDOWN_GRACE_SECONDS` | Time for work in progress to finish on shutdown | `20` |

With `ENVIRONMENT=production` the backend refuses the shared key and refuses to turn image screening off. With image input on, it also refuses `GUARDIAN_DETECT_SECRETS=false`.

## Feature switches

All off by default. The backend does not start when a flag is on without the ones it needs.

| Variable | Turns on | Needs |
|---|---|---|
| `RUNS_API_ENABLED` | Agent runs, agents, audit, usage and Slack endpoints | A key, see [API access](#api-access) |
| `MEMORY_ENABLED` | Conversations and persistent runs | `RUNS_API_ENABLED` |
| `KNOWLEDGE_ENABLED` | Documents, search, citations | `RUNS_API_ENABLED`, Qdrant, an embedding model |
| `TOOLS_ENABLED` | Tools, approvals and the record of operations | `RUNS_API_ENABLED`, a tools file |
| `METRICS_ENABLED` | `/metrics` | `METRICS_TOKEN` |
| `MULTIMODAL_ENABLED` | The base for the three below. No route by itself | `RUNS_API_ENABLED` |
| `VOICE_ENABLED` | Audio transcription | `MULTIMODAL_ENABLED`, `STT_MODEL` |
| `ATTACHMENTS_ENABLED` | Image attachments | `MULTIMODAL_ENABLED` |
| `IMAGE_INPUT_ENABLED` | Images as input to agents | `ATTACHMENTS_ENABLED` |

## API access

| Variable | Purpose | Default |
|---|---|---|
| `AUTH_MODE` | `shared_key` for development, `api_keys` for everything else | `shared_key` |
| `RUNS_API_KEY` | The shared key, 32 characters or more | none |
| `RUNS_API_MAX_ACTIVE` | Runs in flight, all tenants. Runs that wait for a person do not count | `10` |
| `RUNS_MAX_ACTIVE_PER_TENANT` | Runs in flight, one tenant | none |
| `TENANT_PERMISSIONS_PATH` | [Tenant permissions](governance.md#tenant-permissions) file | none, everything allowed |
| `AGENT_REGISTRY_PATH` | [Agent registry](agent-governance.md#the-agent-registry) file | none, all built-in agents run |
| `METRICS_TOKEN` | Bearer token of `/metrics`, 32 characters or more | none |

## Models

| Variable | Purpose | Default |
|---|---|---|
| `DEFAULT_MODEL` | Main model, `<provider>/<model>` | `ollama/llama3.1` |
| `FALLBACK_MODEL` | Models tried after it, separated by commas | none |
| `MODEL_ROUTES` | Chain per agent, as JSON. See [Routes](providers.md#routes-one-chain-per-agent) | none |
| `OLLAMA_BASE_URL` | Ollama server | `http://localhost:11434` |
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` | OpenAI or a compatible server | none / `https://api.openai.com/v1` |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_BASE_URL` | Anthropic | none / `https://api.anthropic.com/v1` |
| `ANTHROPIC_MAX_TOKENS` | Longest Anthropic answer | `4096` |
| `GOOGLE_API_KEY` / `GOOGLE_BASE_URL` | Google Gemini | none / `https://generativelanguage.googleapis.com/v1beta` |
| `LLM_TIMEOUT_SECONDS` | Time limit per request | `60` |
| `LLM_CIRCUIT_FAILURES` / `LLM_CIRCUIT_COOLDOWN_SECONDS` | [Circuit breaker](providers.md#circuit-breakers). `0` failures turns it off | `5` / `30` |
| `LLM_PRICES` / `LLM_PRICE_CURRENCY` | [Prices](providers.md#tokens-and-cost) per million tokens, as JSON / currency label | none / `USD` |
| `VISION_MODELS` | More models that can see images, such as `ollama/llava*` | none |

## Agent runtime

| Variable | Purpose | Default |
|---|---|---|
| `MAX_PARALLEL_AGENTS` | Tasks running at once in the whole process | `5` |
| `MAX_PLAN_TASKS` | Tasks in a plan | `8` |
| `AGENT_TASK_TIMEOUT_SECONDS` | Time limit per task attempt | `120` |
| `AGENT_TASK_RETRIES` / `AGENT_TASK_RETRY_BACKOFF_SECONDS` | Retries after a provider outage / first wait, doubled each time | `1` / `2` |
| `RUN_TIMEOUT_SECONDS` | Time limit per run, without the time it waits for a person | `600` |
| `RUN_MAX_TOKENS` | Token budget per run | none |
| `REVIEW_RESULTS` | Let the Reviewer check results | `true` |
| `TRACE_MAX_SPANS` | Trace spans kept per run | `500` |

## Guardian and Browser agent

| Variable | Purpose | Default |
|---|---|---|
| `GUARDIAN_MAX_OBJECTIVE_CHARS` | Longest objective | `20000` |
| `GUARDIAN_BLOCKED_PATTERNS` | JSON list of regular expressions, matched without case | none |
| `GUARDIAN_DETECT_SECRETS` | Block credentials in outputs and tool data | `true` |
| `BROWSER_ALLOWED_DOMAINS` | Domains the Browser agent may read, separated by commas. Empty keeps the agent off | none |
| `BROWSER_MAX_PAGES` / `BROWSER_MAX_BYTES` / `BROWSER_MAX_CHARS_PER_PAGE` | Pages per task / bytes per page / characters given to the model | `3` / `1000000` / `20000` |
| `BROWSER_TIMEOUT_SECONDS` | Time limit per page | `15` |

## Knowledge

| Variable | Purpose | Default |
|---|---|---|
| `EMBEDDING_MODEL` | `ollama/<model>` or `openai/<model>` | `ollama/nomic-embed-text` |
| `EMBEDDING_BATCH_SIZE` | Texts per request | `32` |
| `QDRANT_URL` / `QDRANT_API_KEY` | Qdrant server | `http://localhost:6333` / none |
| `QDRANT_COLLECTION` / `QDRANT_TIMEOUT_SECONDS` | Collection / time limit | `koreai_chunks` / `10` |
| `KNOWLEDGE_CHUNK_SIZE` / `KNOWLEDGE_CHUNK_OVERLAP` | Passage length / overlap, in characters | `1000` / `150` |
| `KNOWLEDGE_MAX_UPLOAD_BYTES` | Largest PDF | `20971520` |
| `KNOWLEDGE_MAX_PAGES` / `KNOWLEDGE_MAX_CHUNKS` | Per document | `500` / `5000` |
| `KNOWLEDGE_MAX_ACTIVE_INGESTIONS` | Documents processed at once | `2` |
| `KNOWLEDGE_TOP_K` / `KNOWLEDGE_MIN_SCORE` | Passages per search / lowest score kept | `5` / none |

## Memory

| Variable | Purpose | Default |
|---|---|---|
| `MEMORY_HISTORY_MESSAGES` / `MEMORY_HISTORY_MAX_CHARS` | Conversation given to a run | `10` / `12000` |

## Tools and approvals

| Variable | Purpose | Default |
|---|---|---|
| `TOOLS_CONFIG_PATH` | [Tools file](governance.md#tools-and-where-they-come-from) | `tools.json` |
| `TOOL_TIMEOUT_SECONDS` | Time limit per call | `30` |
| `TOOL_MAX_CALLS_PER_TASK` | Calls per task, 1 to 50 | `5` |
| `TOOL_MAX_RESULT_CHARS` | Longest result given to the model | `8000` |
| `TOOL_APPROVAL_TTL_SECONDS` | Life of an approval request | `86400` |
| `TOOL_APPROVAL_SECOND_PERSON` | `true`: whoever started or resumed a run cannot approve what it asks for. Needs `AUTH_MODE=api_keys` | `false` |
| `TOOL_IDEMPOTENT_ATTEMPTS` | Most times one action is sent to a service [declared](execution-recovery.md#when-an-action-is-sent-again) as recognising repeats. `1` never sends again | `3` |

Each connector also reads the variable its `secret_env` names.

## Slack

| Variable | Purpose | Default |
|---|---|---|
| `SLACK_BOT_TOKEN` / `SLACK_SIGNING_SECRET` | Credentials of the Slack app | none |
| `SLACK_ALLOWED_CHANNELS` | Channel ids agents may use, optionally `id:name` | none |
| `SLACK_TENANT_ID` | Tenant the workspace belongs to | none |
| `SLACK_EVENTS_ENABLED` | Mentions start runs | `false` |
| `SLACK_APPROVALS_CHANNEL` / `SLACK_APPROVER_IDS` | Where approval buttons go / who may press them | none |
| `SLACK_TIMEOUT_SECONDS` | Time limit per call | `10` |

Setup is in [`integrations/slack/README.md`](../integrations/slack/README.md).

## Code sandbox

Needs Docker with the gVisor `runsc` runtime on the backend's host. The backend containers of both Compose stacks do not have it.

| Variable | Purpose | Default |
|---|---|---|
| `SANDBOX_ENABLED` | Offer `sandbox.run_python` when tools are on | `true`, and `false` in the development stack |
| `SANDBOX_RUNTIME` / `SANDBOX_IMAGE` | Container runtime / image | `runsc` / `python:3.12-slim` |
| `SANDBOX_TIMEOUT_SECONDS` / `SANDBOX_MEMORY_MB` / `SANDBOX_CPUS` / `SANDBOX_PIDS_LIMIT` | Limits per run | `10` / `256` / `1` / `64` |
| `SANDBOX_MAX_CODE_CHARS` / `SANDBOX_MAX_OUTPUT_CHARS` | Code / output size | `20000` / `8000` |
| `SANDBOX_MAX_CONCURRENT` | Runs at once | `2` |

## Cache

| Variable | Purpose | Default |
|---|---|---|
| `CACHE_BACKEND` | `none`, `memory` or `redis` | `none`, and `redis` in the development stack |
| `REDIS_URL` | Needed with `redis` | none |
| `EMBEDDING_CACHE_TTL_SECONDS` | Life of cached embeddings | `604800` |
| `LLM_CACHE_TTL_SECONDS` | Life of [cached answers](providers.md#answer-cache). `0` is off | `0` |
| `CACHE_TIMEOUT_SECONDS` | A slower cache counts as a miss | `0.5` |
| `CACHE_KEY_PREFIX` / `CACHE_MEMORY_MAX_ENTRIES` | Key prefix / size of the in-memory cache | `koreai` / `10000` |

## Multimodal

Read only with `MULTIMODAL_ENABLED=true`. The behaviour behind each one is in [Multimodal](multimodal.md#configuration).

| Variable | Purpose | Default |
|---|---|---|
| `MEDIA_TMP_DIR` / `MEDIA_TMP_MAX_AGE_SECONDS` | Private directory for temporary media / age at which leftovers are swept | `/tmp/koreai-media` / `900` |
| `MEDIA_MAX_ACTIVE` / `MEDIA_MAX_ACTIVE_PER_TENANT` | Media requests at once, all tenants / one tenant | `4` / `2` |
| `MEDIA_UPLOAD_TIMEOUT_SECONDS` | Time to receive an upload | `120` |
| `MEDIA_PRICES` | Price per minute of audio, as JSON | none |
| `STT_MODEL` / `STT_FALLBACK_MODELS` | Speech-to-text models, `openai/<model>` | none |
| `STT_TIMEOUT_SECONDS` | Time limit per transcription attempt | `120` |
| `STT_REGION` | Where audio is processed, shown in the notice | none |
| `OPENAI_STT_BASE_URL` | Speech endpoint, when it differs from `OPENAI_BASE_URL` | none |
| `AUDIO_FORMATS` | Accepted formats | `mp3,wav,ogg,flac,m4a` |
| `AUDIO_MAX_BYTES` | Largest audio file | `25000000` |
| `AUDIO_MIN_SECONDS` / `AUDIO_MAX_SECONDS` | Accepted duration | `0.5` / `600` |
| `IMAGE_FORMATS` | Accepted formats | `png,jpeg,webp,gif` |
| `IMAGE_MAX_BYTES` / `IMAGE_MAX_PIXELS` / `IMAGE_MAX_SIDE` | Upload size / decoded pixels / longest side stored | `5000000` / `24000000` / `1568` |
| `ATTACHMENTS_DIR` | Where images are kept | `attachments`, next to `SQLITE_PATH` |
| `ATTACHMENTS_RETENTION_DAYS` / `ATTACHMENTS_MAX_PER_TENANT` | Days kept / images per tenant | `7` / `1000` |
| `IMAGE_INPUT_MAX_PER_RUN` | Images per run, 20 at most | `5` |
| `IMAGE_SCREENING` | `ocr` reads the text in images before a model does. `off` is refused in production | `ocr` |
| `IMAGE_SCREENING_TIMEOUT_SECONDS` / `IMAGE_SCREENING_MEMORY_MB` | Time per image / memory of the OCR process | `60` / `2048` |
| `AUDIO_NOTICE_EXTRA` / `IMAGE_NOTICE_EXTRA` | Text added to a processing notice. Changing it asks for consent again | none |

## Control Center

| Variable | Purpose | Default |
|---|---|---|
| `API_URL` | Backend address, read by the Next.js server while it runs | `http://localhost:8000` |
| `NEXT_PUBLIC_API_URL` | Used when `API_URL` is not set | none |
| `SESSION_SECRET` | Encrypts the sign-in cookie. At least 32 characters: `openssl rand -hex 32`. Several instances need the same one | A random one per process, so a restart signs everybody out |
| `SESSION_SECRET_FILE` | A file that holds it. Wins over `SESSION_SECRET` | none |
| `SESSION_COOKIE_SECURE` | `true` sends the cookie over HTTPS only | Decided per request. `true` in the production stack |

Compose reads `SESSION_SECRET` from the shell or from the `.env` file next to the Compose files.

## Secrets from files

Any secret can come from a file: `<NAME>_FILE=/run/secrets/name`. Setting both `<NAME>` and `<NAME>_FILE` is an error in the backend.

It works for `RUNS_API_KEY`, `METRICS_TOKEN`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `QDRANT_API_KEY`, `REDIS_URL`, `SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET` and every `secret_env` of a connector.

## Compose files

These are read by Docker Compose and not by the application: `BACKEND_PORT`, `FRONTEND_PORT`, `QDRANT_PORT`, `POSTGRES_PORT`, `REDIS_PORT` and `OLLAMA_PORT` change the ports of the development stack. The production stack has its own, described in [Deployment](deployment.md).

Never commit `.env`, `production.env`, `connectors.env`, `config/tools.json` or anything in `infrastructure/compose/secrets/`. They are in `.gitignore`.
