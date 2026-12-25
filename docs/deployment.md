# Deploying startIN

How to release startIN, run it on a server with Docker Compose, upgrade it, back
it up and restore it. The code keeps its original technical names (`koreai-*`
images, `KOREAI_*` variables, `koreai.db`); this runbook uses them as they are.
Local development uses
[`infrastructure/compose/docker-compose.yml`](../infrastructure/compose/docker-compose.yml)
instead; see [infrastructure/README.md](../infrastructure/README.md).

## What gets deployed

| Piece | Where it comes from |
| --- | --- |
| `ghcr.io/kauand3v/koreai-backend:<version>` | FastAPI backend, built by the release workflow |
| `ghcr.io/kauand3v/koreai-frontend:<version>` | Control Center (Next.js), built by the release workflow |
| [`docker-compose.prod.yml`](../infrastructure/compose/docker-compose.prod.yml) | Backend, Control Center, Redis (cache) and, with `--profile knowledge`, Qdrant |
| `production.env` | Backend settings, from [`production.env.example`](../infrastructure/compose/production.env.example) |
| Secret files | One file per secret, see [`secrets/README.md`](../infrastructure/compose/secrets/README.md) |

The server needs Docker Engine with Docker Compose 2.24 or newer, and a reverse
proxy that terminates TLS: the stack listens on `127.0.0.1` only (backend on
8000, Control Center on 3000).

## Releasing

Releases are Git tags. Pushing a tag `vX.Y.Z` runs
[`.github/workflows/release.yml`](../.github/workflows/release.yml), which runs
the whole CI first and then publishes both images:

```bash
git tag v0.6.0
git push origin v0.6.0
```

| Tag pushed | Image tags published |
| --- | --- |
| `v0.6.0` | `0.6.0`, `sha-<short sha>` |
| `v0.6.0-rc.1` | `0.6.0-rc.1`, `sha-<short sha>` |
| manual run of the workflow on a branch | `sha-<short sha>` |

There is no `latest` or `0.6` tag: deploy an exact version (`KOREAI_VERSION`),
so the backend and the Control Center always come from the same release.

Each image carries an SBOM and a build provenance attestation:

```bash
docker buildx imagetools inspect ghcr.io/kauand3v/koreai-backend:0.6.0 --format '{{ json .Provenance }}'
docker buildx imagetools inspect ghcr.io/kauand3v/koreai-backend:0.6.0 --format '{{ json .SBOM }}'
```

New GHCR packages are private. Either make them public in the package
settings, or log the server in with a token that can read packages:
`docker login ghcr.io -u <user>` (token with `read:packages`).

## First deployment

On the server, from a checkout of the repository at the release tag (only
`infrastructure/compose/` is used):

```bash
cd infrastructure/compose
cp production.env.example production.env      # then edit it
# Create the secret files: see secrets/README.md. For example:
export KOREAI_SECRETS_DIR=/etc/koreai/secrets
export KOREAI_VERSION=0.6.0
export SESSION_SECRET="$(openssl rand -hex 32)"   # keep it: see below
docker compose -f docker-compose.prod.yml up -d --wait
# With document knowledge (Qdrant): KNOWLEDGE_ENABLED=true, QDRANT_API_KEY_FILE
# and EMBEDDING_MODEL (e.g. openai/text-embedding-3-small; the default needs an
# Ollama server, which this stack does not run) in production.env, then add
# --profile knowledge.
```

`--wait` returns once every service is up and healthy: Redis answers with its
password and the backend answers `GET /ready` with 200 (`ready`, or `degraded`
when an optional dependency fails). If it fails instead, see
[`up --wait` fails](#up---wait-fails-with-container--is-unhealthy). Then
create the first admin key and keep it somewhere safe:

```bash
docker compose -f docker-compose.prod.yml exec backend \
  python -m app.security keys create --tenant acme --name "ops admin" --role admin
```

What the production stack fixes, whatever `production.env` says:
`ENVIRONMENT=production`, `AUTH_MODE=api_keys`, the SQLite path in the
`backend_data` volume, the tools file in `config/`, and the Redis cache. The
backend runs as an unprivileged user on a read-only filesystem (only `/data`
and `/tmp` are writable). Redis requires a password and keeps nothing on disk;
Qdrant requires an API key; both refuse to start if their secret file is
empty. Neither is published outside the stack's network.

Keep `KOREAI_VERSION`, `KOREAI_SECRETS_DIR` and `SESSION_SECRET` in the
environment of whoever runs `docker compose` (for example in a `.env` file next
to the compose file, which Compose reads by itself), so every later command uses
the same values.

People sign in to the Control Center with their API key, which it keeps in an
encrypted cookie. `SESSION_SECRET` encrypts that cookie: without it, everybody
is signed out at each restart. The browser accepts the cookie over HTTPS only,
so put the Control Center behind the TLS proxy before anybody signs in. See
[Security](security.md#control-center-sessions) for what the session protects.

## Health checks

| Endpoint | Answers | Use it for |
| --- | --- | --- |
| `GET /health` | 200 while the process runs | Liveness: restart the container when it fails |
| `GET /ready` | 200 `ready`, or 200 `degraded` when an optional dependency (cache, Qdrant, temporary media storage) fails; 503 `starting`, `draining` or `not_ready` (database unreachable) | Readiness: send traffic only on 200 |

`/ready` lists each check as `ok` or `error` and never includes error details.
A failing cache or Qdrant does not stop the backend: a cache failure counts as
a miss, and document search reports its own errors. Compose starts the backend
once Redis has started, without waiting for it to be healthy, so a Redis outage
never keeps the backend from starting or restarting.

### Backend readiness and Redis health are two different signals

| Signal | How to read it | What it says |
| --- | --- | --- |
| Backend readiness | `curl -s http://127.0.0.1:8000/ready` (adjust the port if you set `BACKEND_PORT`) | Whether the backend can serve. `"cache": "error"` with status `degraded` means the backend cannot use Redis right now; it still serves, and cache operations count as misses. |
| Redis container health | `docker inspect -f '{{.State.Health.Status}}' "$(docker compose -f docker-compose.prod.yml ps -q redis)"` | Docker's own healthcheck of Redis (`redis-cli ping` with the password, every 5 s): `starting`, `healthy` or `unhealthy` (after 10 failed probes in a row). |

The two can disagree. When Redis breaks, `/ready` reports the cache `error`
at once, while Docker keeps Redis `healthy` until 10 probes in a row have
failed (about 50 seconds). After the problem is fixed, `/ready` reports the
cache `ok` as soon as the backend reconnects, but Docker keeps Redis marked
`unhealthy` until its next probe passes, up to 5 seconds later. A backend that
is `ready` therefore does not prove that Docker sees Redis as `healthy`.

This matters for `docker compose up --wait`. It goes by Docker's status, not
by `/ready`, and it exits with an error at once (`container
koreai-prod-redis-1 is unhealthy`) when a container it waits for is marked
`unhealthy`, even though it has started the backend. `up --wait backend` waits
for Redis too, because Redis is a dependency of the backend. When a step needs
`up --wait`, first wait for Docker itself to report Redis healthy, with a
bound, using [`wait-for-health.sh`](../infrastructure/compose/wait-for-health.sh)
from `infrastructure/compose`:

```bash
./wait-for-health.sh "$(docker compose -f docker-compose.prod.yml ps -q redis)" healthy 60
```

It polls Docker once per second and returns as soon as Redis is `healthy`,
normally within one healthcheck interval. After 60 seconds (twelve
healthcheck intervals) it stops, prints the status, the failing streak and the
last healthcheck probes, and exits 1: see
[`up --wait` fails](#up---wait-fails-with-container--is-unhealthy). The probe
output holds no secret (for example `WRONGPASS invalid username-password
pair`). CI runs the same script in the production smoke test.

## Voice uploads (optional, Phase 7.1)

With `MULTIMODAL_ENABLED=true` and `VOICE_ENABLED=true` in `production.env`
(plus `STT_MODEL`, e.g. `openai/gpt-transcribe`; the OpenAI key file is
reused), the backend accepts audio uploads at
`POST /api/v1/audio/transcriptions`. See
[multimodal.md](multimodal.md#voice-audio-upload-and-transcription-phase-71).
The reverse proxy then needs, for that path only:

- a request body limit just above `AUDIO_MAX_BYTES` (25 MB by default), for
  example `client_max_body_size 26m;` in nginx or `request_body { max_size
  26MB }` in Caddy; other paths keep the proxy's default;
- a read timeout above the upload time plus `STT_TIMEOUT_SECONDS` (120 s by
  default), for example `proxy_read_timeout 300s;`;
- a client body timeout of its own (nginx `client_body_timeout`), on top of
  the backend's `MEDIA_UPLOAD_TIMEOUT_SECONDS`.

Uploaded audio stays in memory and in `MEDIA_TMP_DIR` (the `/tmp` `tmpfs` of
the backend container) only while its request runs: nothing reaches the
`/data` volume or its backups.

## Image attachments (optional, Phase 7.2a)

With `MULTIMODAL_ENABLED=true` and `ATTACHMENTS_ENABLED=true`, uploaded
images are kept, sanitised, under `/data/attachments` (next to
`SQLITE_PATH`) for `ATTACHMENTS_RETENTION_DAYS` (7 by default) and purged
hourly, whatever the flags later say. See
[multimodal.md](multimodal.md#image-attachments-phase-72a).

- Let the proxy pass bodies a little above `IMAGE_MAX_BYTES` (5 MB by
  default) to `POST /api/v1/attachments`.
- The SQLite backup does not contain the images, only their metadata. A
  snapshot of the whole `backend_data` volume does: keep such snapshots no
  longer than the attachment retention you promise.
- Plan disk space for up to `ATTACHMENTS_MAX_PER_TENANT` images per tenant
  (a stored image is usually a few hundred KB).
- Turning `ATTACHMENTS_ENABLED` (or `MULTIMODAL_ENABLED`) off removes the
  attachment routes, uploads and reads, not the cleanup: at startup and
  every hour the backend still purges expired images and stray files
  (audited as `attachment.expired`) and deletes the images that only
  deleted conversations used (audited as `attachment.reconciled`), whatever
  the flags. A conversation deleted while the flag is off keeps its images
  until the next round (at most an hour) or startup, so restart the backend
  when they must go at once. Keep `ATTACHMENTS_DIR` pointing at the same
  directory after turning the flag off: the cleanup never creates it, takes
  a directory that does not exist to hold no image (it then removes only
  database rows), and refuses (keeping the rows, logging an error, auditing
  a `failure`) one that is a link or a shared directory. See
  [multimodal.md](multimodal.md#attachment-maintenance-with-the-flags-off).

## Images for models (optional, Phase 7.2b)

With `IMAGE_INPUT_ENABLED=true` as well, runs may be given attachments,
which are sent to the models of the agents' chains that can see images. See
[multimodal.md](multimodal.md#images-for-models-phase-72b).

- At least one agent's chain needs a model that sees images (built-in:
  OpenAI `gpt-4o`/`gpt-4.1`/`gpt-5` families, Claude, Gemini; Ollama models
  through `VISION_MODELS`). Otherwise the backend logs a warning at startup
  and refuses runs with images (`422 model_lacks_vision`).
- **Image screening is mandatory.** The text in each image is read on the
  server (OCR) and checked for credentials and `GUARDIAN_BLOCKED_PATTERNS`
  before a model gets the image. The released image contains what it needs. The
  backend does not start with `IMAGE_SCREENING=off` or
  `GUARDIAN_DETECT_SECRETS=false`, nor if the engine does not work.
  - Give the backend container about 1.5 GB more memory. Each image takes CPU
    time: on 4 cores, 1.5 s for a usual screenshot and up to 23 s for one full of
    small text. If such images fail with `503 image_screening_unavailable`, raise
    `IMAGE_SCREENING_TIMEOUT_SECONDS` (60). Raise that and
    `IMAGE_SCREENING_MEMORY_MB` (2048) along with `IMAGE_MAX_SIDE`.
  - An upload answers after the screening: let the proxy wait at least as long
    as that timeout for `POST /api/v1/attachments` and `POST /api/v1/runs`.
  - Changing the blocked patterns, or upgrading to another OCR version, has
    each stored image screened again before its next use.
  - See [multimodal.md](multimodal.md#image-screening).
- Callers accept the image processing notice first
  (`POST /api/v1/vision/consent`). Adding a model with vision to a chain,
  changing the Reviewer's models, or changing `IMAGE_NOTICE_EXTRA`, makes a
  new notice version that callers must accept again. So does upgrading to a
  version whose notice says more (the Reviewer and later runs, then the
  screening): runs with images answer `428 consent_required` until each caller
  accepts it.
- In a run with images, and in every later run of its conversation, tool
  calls wait for approval even when the tools file says `false`, except
  reads declared with `"read_risk": "low"`. Before turning the flag on (or
  upgrading with it on), classify the `GET` operations of the tools file:
  those without `read_risk` are held too. See
  [multimodal.md](multimodal.md#approval-in-runs-that-involve-images).
- Requests carrying images are larger (base64): check the providers'
  request size limits against `IMAGE_INPUT_MAX_PER_RUN` and
  `IMAGE_MAX_SIDE`.

## Upgrading

Read "Before you upgrade" in the [changelog](../CHANGELOG.md#before-you-upgrade-a-running-copy)
first. The backend and the Control Center have to be of the same release: the
Control Center signs people in through a route that earlier backends do not have.

```bash
docker compose -f docker-compose.prod.yml exec backend \
  python -m app.core.backup /data/backups/before-0.7.0.db     # see Backups
export KOREAI_VERSION=0.7.0
docker compose -f docker-compose.prod.yml pull
docker compose -f docker-compose.prod.yml up -d --wait
```

If `up -d --wait` fails with `container koreai-prod-redis-1 is unhealthy`, the
new backend has still been started: see
[`up --wait` fails](#up---wait-fails-with-container--is-unhealthy).

When the old backend gets the stop signal, it refuses new runs and document
uploads at once (503 over HTTP, the busy reply in Slack), finishes the HTTP
requests already open (up to 10 seconds), and gives runs and ingestion in
progress `SHUTDOWN_GRACE_SECONDS` (default 20) to finish. Runs
still going after that are cancelled; at the next start they are marked failed
("interrupted"), and `POST /api/v1/runs/{id}/resume` goes on from where they
stopped, without repeating an action. Runs that wait for an approval still
wait. See [After a restart](execution-recovery.md#after-a-restart). Compose waits up to 40 seconds
(`stop_grace_period`) before it kills the container: keep
`SHUTDOWN_GRACE_SECONDS` at 30 or less.

## Rolling back

Set `KOREAI_VERSION` back to the previous release and run `up -d --wait` again
(the same note on Redis health applies).
The backend only adds tables and columns, never drops them, but a release may
write data an older one cannot read: if the older backend fails to start or misbehaves,
restore the backup taken before the upgrade. That is the case for a version from
before runs could wait: it cannot read a waiting run or a revoked approval, and it
**ignores suspended agents**. See
[Going back to an earlier version](execution-recovery.md#going-back-to-an-earlier-version).

## Backups

**SQLite** holds everything that cannot be rebuilt: API keys, the audit log,
runs, conversations, approvals, usage and the documents registry. Back it up
while the backend runs, with SQLite's online backup (consistent even during
writes; the copy is checked with `PRAGMA integrity_check`):

```bash
docker compose -f docker-compose.prod.yml exec backend \
  python -m app.core.backup /data/backups/koreai-$(date +%F).db
docker compose -f docker-compose.prod.yml cp \
  backend:/data/backups/koreai-$(date +%F).db ./koreai-$(date +%F).db
```

The command refuses to overwrite an existing file, and a failed backup leaves
no file behind (the copy is checked under a temporary name first). The file is
readable by its owner only (mode 600), also once copied out. Copy backups off the server
and delete old ones from `/data/backups`; they contain API key hashes, audit
data and conversations, so store them as you store the database.

**Qdrant** holds document vectors. They can be rebuilt by uploading the
documents again; to keep them, use Qdrant's snapshot API with its API key.
**Redis** is a cache and needs no backup.

## Restoring

A restore replaces the whole SQLite database with a backup. Run every command
from `infrastructure/compose`, with the same `KOREAI_VERSION`,
`KOREAI_SECRETS_DIR` and options (`--profile knowledge` if the stack uses it)
as the running stack. The backup below is `koreai-2026-12-01.db`, copied out
as in [Backups](#backups).

**1. Check the backup before touching anything.** The backup command checked
the copy when it wrote it; check it again here, after it has travelled:

```bash
docker compose -f docker-compose.prod.yml run --rm --no-deps --user root \
  -v "$PWD/koreai-2026-12-01.db:/restore/koreai.db:ro" backend \
  python -c 'import sqlite3, sys; db = sqlite3.connect("file:/restore/koreai.db?mode=ro&immutable=1", uri=True); result = db.execute("PRAGMA integrity_check").fetchone()[0]; print("integrity_check:", result); sys.exit(result != "ok")'
```

Go on only if it prints `integrity_check: ok` and exits 0. Anything else (a
list of problems, or an error such as `database disk image is malformed` or
`file is not a database`) means this file must not be restored; the running
backend is untouched so far.

**2. Keep the current database**, if the backend still runs, so the restore
can be undone:

```bash
docker compose -f docker-compose.prod.yml exec backend \
  python -m app.core.backup /data/backups/before-restore-$(date +%F-%H%M).db
```

**3. Stop the backend and replace the database:**

```bash
docker compose -f docker-compose.prod.yml stop backend
docker compose -f docker-compose.prod.yml run --rm --no-deps --user root \
  -v "$PWD/koreai-2026-12-01.db:/restore/koreai.db:ro" backend \
  sh -c 'cp /restore/koreai.db /data/koreai.db && chown 10001:10001 /data/koreai.db && rm -f /data/koreai.db-wal /data/koreai.db-shm'
```

The copy is root's step: the backup you copied out is yours and private (mode
600), so the backend's user (uid 10001) could not read it, and the restored
database is then given back to that user.

**4. Wait until Docker reports Redis healthy**, for at most 60 seconds (see
[Backend readiness and Redis health](#backend-readiness-and-redis-health-are-two-different-signals)):

```bash
./wait-for-health.sh "$(docker compose -f docker-compose.prod.yml ps -q redis)" healthy 60
```

**5. Start the backend and wait for it**, for at most 120 seconds (its
healthcheck allows a 20 s start period, then probes every 15 s):

```bash
docker compose -f docker-compose.prod.yml up -d --wait --wait-timeout 120 backend
```

**6. Check readiness and the restored data:**

```bash
curl -s http://127.0.0.1:8000/ready
docker compose -f docker-compose.prod.yml exec backend \
  python -m app.security keys list
```

`/ready` must answer `ready`, or `degraded` with `"database": "ok"`. In a
`degraded` answer, the check marked `error` names the optional dependency that
fails: `cache` (Redis), `vector_store` (Qdrant) or `media_storage` (the
temporary media directory). The database is restored either way. The keys
listed are those of the backup.

**If Redis does not become healthy in step 4**, look at the diagnostics the
script printed and at [`up --wait`
fails](#up---wait-fails-with-container--is-unhealthy). Redis is only a cache:
to bring the backend back while Redis is being fixed, start it without
`--wait` and wait on `/ready` instead, accepting `degraded` with
`"cache": "error"`:

```bash
docker compose -f docker-compose.prod.yml up -d backend
deadline=$((SECONDS + 120))
until curl -sf http://127.0.0.1:8000/ready; do
  if [ "$SECONDS" -ge "$deadline" ]; then
    echo "backend not ready after 120 s" >&2
    docker compose -f docker-compose.prod.yml logs --tail 50 backend
    break
  fi
  sleep 2
done
```

`curl -sf` succeeds only on HTTP 200 (`ready` or `degraded`); `starting`,
`not_ready` and `draining` answer 503.

### What a restore brings back, and what it does not

Everything written since the backup is undone, including governance state:

- API keys created since the backup are gone, and **keys revoked since the
  backup work again**: revoke them again.
- Processing-notice consents withdrawn since the backup (audio or images)
  count again: withdraw them again before runs with media resume.
- Conversations deleted since the backup come back.
- The audit events written since the backup are gone from the database. They
  were also written as JSON lines to the `koreai.audit` logger, so the
  container logs (rotated at 5 files of 10 MB) or your log collector still
  hold them: use them to find what to revoke or withdraw again.
- Runs that were active in the backup are marked failed ("interrupted") at
  start, like after any restart.

Image attachments (Phase 7.2a) are files under `/data/attachments`, outside
the database, and the backup holds only their rows. The restore neither
brings back nor removes a file:

- A row of the backup whose file was deleted since (deleted, expired, or its
  conversation deleted) has no image: reading it answers `404
  attachment_not_found`, and a run given it fails before any model is
  called. The row goes when it expires, as usual.
- An image uploaded after the backup has a file but no row. The attachment
  purge removes such files an hour after they were written; it runs at startup
  and hourly, whatever the multimodal flags, while the runs API is on
  ([retention](multimodal.md#retention-and-deletion)).

## Rotating a secret

Write the new value to its file (with the same permissions, see
[secrets/README.md](../infrastructure/compose/secrets/README.md)) and recreate
the services that read it, as secrets are read at startup:

| Secret | Command |
| --- | --- |
| a provider key, `metrics_token`, Slack secrets | `docker compose -f docker-compose.prod.yml up -d --force-recreate backend` |
| `redis_password` (update `redis_url` too) | `docker compose -f docker-compose.prod.yml up -d --force-recreate redis backend` |
| `qdrant_api_key` | `docker compose -f docker-compose.prod.yml --profile knowledge up -d --force-recreate qdrant backend` |

Qdrant reads its API key only when it starts: recreating the backend alone
would leave the old key valid and the backend unable to reach it.

## Monitoring

With `METRICS_ENABLED=true`, `GET /metrics` (behind
`Authorization: Bearer <METRICS_TOKEN>`) serves Prometheus metrics. Phase 6
adds:

| Metric | Meaning |
| --- | --- |
| `koreai_llm_circuit_state{provider,model}` | 0 closed, 1 half open, 2 open |
| `koreai_llm_skipped_total{provider,model}` | Calls that skipped a model because its circuit was open |
| `koreai_cache_operations_total{cache,result}` | Cache hits, misses, stores and errors, for `llm` and `embedding` |

Logs go to Docker's `json-file` driver, rotated at 5 files of 10 MB per
container.

## Scaling

Run **one backend container per SQLite database**. Run state, cancellation,
recovery at startup and metrics live in the backend process, and SQLite takes
one writer at a time, so a second replica on the same data would mark the
first one's runs as interrupted and split cancellations and metrics between
processes.

Within one container, raise `RUNS_API_MAX_ACTIVE`, `RUNS_MAX_ACTIVE_PER_TENANT`
and `MAX_PARALLEL_AGENTS` as the host and the model providers allow. The Redis
cache already works across processes, so it carries over unchanged.

Several replicas need PostgreSQL persistence (planned) and run coordination
outside the process; neither is part of Phase 6.

## Troubleshooting

### `up --wait` fails with `container ... is unhealthy`

`docker compose up --wait` exits 1 as soon as a container it waits for is
marked `unhealthy`. When that container is Redis, the backend has usually
started anyway (Redis is a dependency with `condition: service_started`), and
`/ready` tells you whether it serves. Look at both signals, and at the logs:

```bash
docker compose -f docker-compose.prod.yml ps
curl -s http://127.0.0.1:8000/ready
docker inspect -f '{{.State.Health.Status}} (failing streak {{.State.Health.FailingStreak}}){{range .State.Health.Log}}{{"\n"}}  {{.Start}} exit {{.ExitCode}}: {{.Output}}{{end}}' \
  "$(docker compose -f docker-compose.prod.yml ps -q redis)"
docker compose -f docker-compose.prod.yml logs --tail 50 redis
docker compose -f docker-compose.prod.yml logs --tail 50 backend
```

| What you see | Meaning | What to do |
| --- | --- | --- |
| Redis `unhealthy`, but its last probe passed (exit 0) | Redis has recovered; Docker updates the status at the next probe | Wait with `./wait-for-health.sh ... healthy 60`, then run the `up --wait` command again |
| Probes fail with `WRONGPASS` or `NOAUTH` | Redis's password differs from `redis_password` (for example during a rotation) | Check `redis_password` and `redis_url`, then recreate both: see [Rotating a secret](#rotating-a-secret) |
| `/ready` is `degraded` with `"cache": "error"` | The backend serves without the cache | Fix Redis; the backend reconnects by itself, no restart needed |
| `/ready` answers 503 `not_ready` | The backend cannot read its database | Check the `backend_data` volume and the backend logs; this is not a Redis problem |
| Redis is not listed by `ps` | Redis is not running | `docker compose -f docker-compose.prod.yml up -d redis`, then wait for it as above |

Use the `-f` template above rather than a plain `docker inspect` when you
share the output: the full output includes the container's configuration and
environment.
