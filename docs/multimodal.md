# Multimodal capabilities (Phase 7)

Phase 7 adds voice, images and documents to the agent runtime, in approved
stages, each behind its own approval:

| Stage | Scope | Status |
| --- | --- | --- |
| 7.0 Foundation | Contracts, provider interfaces, validation, temporary storage, consent and usage records, lifecycle wiring | Implemented, off by default (`MULTIMODAL_ENABLED`) |
| 7.1 Voice | Audio upload and transcription (REST, `multipart/form-data`) | Implemented, off by default (`VOICE_ENABLED`) |
| 7.2a Image attachments | Upload, sanitisation and storage of images with retention (no model input yet) | Implemented, off by default (`ATTACHMENTS_ENABLED`) |
| 7.2b Images for models | Runs given image attachments: the four adapters, a table of models that see images, notice and consent | Implemented, off by default (`IMAGE_INPUT_ENABLED`) |
| Image run containment | Approval of tool calls in runs that involve images, provenance in approvals, the scope of reviews, a renewed notice | Implemented, applies whenever images are involved |
| Image screening (OCR) | Checking the text inside images, on the server, before a model sees it | Implemented, on by default with `IMAGE_INPUT_ENABLED` and mandatory in production (`IMAGE_SCREENING`, see [Image screening](#image-screening)) |
| 7.3 Documents | Document ingestion and understanding | Planned, not started |
| Multimodal workflows | Agents, tools, memory and orchestration with media | Planned |

Real-time voice, live audio streaming and voice conversations are out of
scope. This page describes what Phases 7.0, 7.1, 7.2a and 7.2b provide and the
rules every later stage follows.

## What Phase 7.0 is, and is not

Phase 7.0 is groundwork with no user-facing feature. It adds no route, no
dependency and no change to runs, agents, memory or tools. With
`MULTIMODAL_ENABLED=false` (the default) none of it is built; with it on,
the backend builds the multimodal runtime and its two tables, and the API
(OpenAPI document) stays exactly the same.

| Module (`backend/app/multimodal/`) | Responsibility |
| --- | --- |
| `formats.py` | Recognises media by content (signature bytes): MP3, WAV, Ogg, FLAC, M4A/MP4 audio; PNG, JPEG, GIF, WebP; PDF |
| `validation.py` | Size limit while reading (`read_limited`), format, declared type and extension checks (`identify`), duration limits (`check_duration`) |
| `errors.py` | One error per refusal or failure, with a stable code and HTTP status |
| `tempfiles.py` | Private temporary workspaces with guaranteed cleanup, and a sweep |
| `speech.py` | Provider-neutral speech-to-text interface and router (fallback, timeouts, circuit breakers) |
| `consent.py` | Versioned processing notices and recorded consent |
| `usage.py` | Per-minute usage and cost of media processing |
| `runtime.py` | Admission (shutdown, tenant modality, concurrency) and the service lifecycle |

Phase 7.1 adds these modules and the audio routes (see "Voice" below):

| Module | Responsibility |
| --- | --- |
| `providers/openai.py` | The OpenAI speech-to-text adapter (`openai/<model>`) |
| `providers/__init__.py` | Builds the adapters `STT_MODEL` and `STT_FALLBACK_MODELS` name |
| `upload.py` | Bounded `multipart/form-data` parsing in memory (no spooling to disk) |
| `duration.py` | Duration read from the audio file's headers |
| `app/api/routes/audio.py` | `/api/v1/audio/*`: notice, consent, transcription, usage |

Phase 7.2a adds:

| Module | Responsibility |
| --- | --- |
| `images.py` | Decodes an uploaded image with the four allowed decoders only, checks its pixels, drops its metadata, reduces and re-encodes it |
| `attachments.py` | `attachments` table, private image files under `ATTACHMENTS_DIR`, expiry and purge |
| `app/api/routes/attachments.py` | `/api/v1/attachments`: upload, list, metadata, content, delete |

Phase 7.2b adds (see "Images for models" below):

| Module | Responsibility |
| --- | --- |
| `app/core/llm/capabilities.py` | Which models can see images: a built-in table plus `VISION_MODELS` |
| `app/core/llm/types.py` | `ImageInput` (media type, SHA-256 and bytes never serialised) on `Message.images` |
| `app/core/llm/providers/*.py` | Each adapter sends images in its provider's inline format; text-only requests are unchanged |
| `app/orchestration/images.py` | `RunAttachment` (a run's reference to an image), the image loader interface and the texts the Planner, agents, Reviewer and conversation get |
| `vision.py` | Reads a run's images from the attachment store; the image processing notice |
| `app/api/image_runs.py` | The checks of a run given attachments, recording and auditing their use |
| `reconciliation.py` | Removes the attachments only deleted conversations used, whatever the flags |
| `maintenance.py` | While the attachment service is not built: that reconciliation and the purge of expired attachments, at startup and every hour |
| `app/api/routes/vision.py` | `/api/v1/vision`: image processing notice and consent |

A speech model (`STT_MODEL`, `STT_FALLBACK_MODELS`) of a provider without a
speech-to-text adapter (anything but `openai/...` today) stops startup.
Images for models (7.2b) work with all four chat adapters.

## Configuration

Media settings are read only when `MULTIMODAL_ENABLED=true`, which needs
`RUNS_API_ENABLED` (media requests use the runs API's authentication).

| Variable | Purpose | Default |
| --- | --- | --- |
| `MULTIMODAL_ENABLED` | Build the multimodal foundation | `false` |
| `MEDIA_TMP_DIR` | Absolute directory of its own for temporary media files (`/tmp` itself is refused) | `/tmp/koreai-media` |
| `MEDIA_TMP_MAX_AGE_SECONDS` | Age after which a leftover workspace is swept (60 to 86400); the background sweep runs every half of it | `900` |
| `MEDIA_MAX_ACTIVE` / `MEDIA_MAX_ACTIVE_PER_TENANT` | Media requests processed at once, in total / per tenant (empty: no per-tenant limit) | `4` / `2` |
| `AUDIO_MAX_BYTES` | Largest audio upload, in bytes | `25000000` |
| `AUDIO_MIN_SECONDS` / `AUDIO_MAX_SECONDS` | Accepted audio duration | `0.5` / `600` |
| `AUDIO_FORMATS` | Accepted audio formats, comma-separated, among `mp3`, `wav`, `ogg`, `flac`, `m4a` | all five |
| `STT_MODEL` / `STT_FALLBACK_MODELS` | Speech-to-text model and fallbacks, as `<provider>/<model>` | none |
| `STT_TIMEOUT_SECONDS` | Time limit per transcription attempt | `120` |
| `STT_REGION` | Where the provider processes audio, shown in the processing notice | none |
| `MEDIA_PRICES` | Prices per minute, JSON: `{"openai/gpt-transcribe": {"per_minute": 0.0045}}` (`provider/*` allowed), in `LLM_PRICE_CURRENCY` | none |
| `VOICE_ENABLED` (7.1) | Mount the audio routes; needs `MULTIMODAL_ENABLED` and `STT_MODEL` | `false` |
| `OPENAI_API_KEY` | Key for `openai/...` speech models (the chat models' key, reused) | none |
| `OPENAI_STT_BASE_URL` (7.1) | Base URL of the OpenAI speech API, e.g. a regional domain for data residency | `OPENAI_BASE_URL` |
| `MEDIA_UPLOAD_TIMEOUT_SECONDS` (7.1) | Time to receive an upload once it holds a processing slot (`408 upload_timeout` after) | `120` |
| `ATTACHMENTS_ENABLED` (7.2a) | Mount the attachment routes; needs `MULTIMODAL_ENABLED` | `false` |
| `IMAGE_MAX_BYTES` (7.2a) | Largest image upload, in bytes | `5000000` |
| `IMAGE_MAX_PIXELS` (7.2a) | Most pixels an image may decode to (a JPEG is measured after decoding at a reduced scale) | `24000000` |
| `IMAGE_MAX_SIDE` (7.2a) | Longest side of the stored image; larger images are reduced | `1568` |
| `IMAGE_FORMATS` (7.2a) | Accepted image formats among `png`, `jpeg`, `webp`, `gif` | all four |
| `ATTACHMENTS_DIR` (7.2a) | Absolute, private directory of the stored images | `attachments` next to `SQLITE_PATH` (`/data/attachments` in production) |
| `ATTACHMENTS_RETENTION_DAYS` (7.2a) | Days an attachment is kept before it is deleted | `7` |
| `ATTACHMENTS_MAX_PER_TENANT` (7.2a) | Attachments a tenant may keep at once (`409` beyond) | `1000` |
| `IMAGE_INPUT_ENABLED` (7.2b) | Let runs be given attachments, and mount `/api/v1/vision`; needs `ATTACHMENTS_ENABLED` | `false` |
| `IMAGE_INPUT_MAX_PER_RUN` (7.2b) | Images one run may be given (at most `20`) | `5` |
| `IMAGE_NOTICE_EXTRA` (7.2b) | Text added to the image processing notice; changing it changes the notice version | none |
| `IMAGE_SCREENING` | `ocr`: check the text in images before a model gets them (needs the `ocr` extra). `off`: do not; refused when `ENVIRONMENT=production` | `ocr` |
| `IMAGE_SCREENING_TIMEOUT_SECONDS` | Time to read one image; one that takes longer is not used | `60` |
| `IMAGE_SCREENING_MEMORY_MB` | Most memory the OCR process may allocate; raise it with `IMAGE_MAX_SIDE` (see [Cost of the screening](#cost-of-the-screening)) | `2048` |
| `VISION_MODELS` (7.2b) | More models that can see images, comma-separated `<provider>/<pattern>` with shell wildcards (e.g. `ollama/llava*`), added to the built-in table | none |
| `AUDIO_NOTICE_EXTRA` (7.1) | Text added to the audio processing notice (e.g. the provider's retention terms in your contract); changing it changes the notice version | none |

Speech models get their own circuit breakers with the chat models'
thresholds (`LLM_CIRCUIT_FAILURES`, `LLM_CIRCUIT_COOLDOWN_SECONDS`).

`25000000` bytes is the 25 MB limit of OpenAI's transcription endpoint, in
decimal bytes so it stays under the limit either way it is counted.

## Temporary storage and cleanup

Uploaded media is never written to the database, a log, a trace, the cache
or a backup, and is not kept after the request that brought it. When a step
needs the content as a file (to read its duration, or to send it to a
provider), it goes into a workspace of the temporary media store:

1. **Location.** `MEDIA_TMP_DIR`, which must be an absolute path, not a
   symbolic link, and a directory of its own: a shared directory such as
   `/tmp` itself (world-writable or sticky) stops startup. The backend
   creates it with mode `0700` (and tightens it to `0700` if others could
   read it). In the production Compose stack `/tmp` is a `tmpfs`, so the
   default `/tmp/koreai-media` lives in memory and never reaches the `/data`
   volume or its backups. Keep it off persistent or shared volumes.
2. **One workspace per request.** A directory with a random name and mode
   `0700`; files in it are created exclusively (never overwriting, never
   through a link) with mode `0600` and random names. The client's file
   name is never used: only its extension is compared with the content.
3. **Removal at the end of the request, whatever happens.** The workspace
   is removed when its request ends: success, error, timeout, client
   disconnect or cancellation. The removal runs in a `finally` block and
   does not await, so a second cancellation cannot skip it. A file write
   runs in a thread that a cancellation cannot stop: if the request is
   cancelled during one, the workspace is removed as soon as the write has
   finished, instead of racing it.
4. **Sweep of leftovers.** A crash can leave a workspace behind. At startup,
   then every `MEDIA_TMP_MAX_AGE_SECONDS / 2` in the background (also when
   no request arrives), and when a workspace is opened if a sweep is due,
   the store's own entries (`req-*` workspaces and `ready-*` readiness
   probes) older than `MEDIA_TMP_MAX_AGE_SECONDS` that no request holds are
   removed (links are removed, never followed). Nothing else under the root
   is ever touched, and nothing is swept unless the root was prepared and is
   still a private directory: a root replaced since (by a link or a shared
   directory) is not swept, and preparing it again on next use refuses it.
   Each sweep that removed something is logged and audited as
   `media.temp_swept` (actor `system`, with the count).
5. **Shutdown.** On a shutdown signal new media requests are refused (`503`,
   code `shutting_down`); requests in progress get `SHUTDOWN_GRACE_SECONDS`;
   then the background sweep stops (a round in progress is let finish) and
   every workspace left under the root is removed. If that cleanup fails,
   the error is logged and the rest of the shutdown still runs.
6. **Readiness.** With the flag on, `GET /ready` reports `media_storage`
   (whether a workspace can be created). It is optional: when it fails,
   media requests fail but runs keep working, so the instance stays ready
   and reports `degraded`. If the directory cannot be prepared at startup
   because the file system refuses (a mount not there yet, no permission),
   the backend still starts: media requests answer
   `media_storage_unavailable` (`503`) and the check fails until the
   directory can be prepared, which is tried again on each use and each
   readiness check.

Deleting the local file does not delete anything a provider received: what
a provider keeps is governed by that provider's terms for the endpoint
used, which the processing notice states (see below).

## Errors

Every media refusal or failure answers its HTTP status with
`{"detail": "<message>", "code": "<code>"}`. `detail` is the field every
other API error already has; `code` is stable and meant for clients.
Messages never contain media content or transcribed text. Errors that may
succeed later carry `Retry-After`.

| Code | Status | Meaning |
| --- | --- | --- |
| `media_empty` | 422 | The upload has no content |
| `malformed_upload` | 422 | The multipart body cannot be read, has text before its first boundary, or a field is missing, repeated or unknown |
| `invalid_language` | 422 | The language hint is not an ISO 639 code |
| `upload_timeout` | 408 | The upload did not arrive within `MEDIA_UPLOAD_TIMEOUT_SECONDS` |
| `image_unreadable` | 422 | The image cannot be decoded |
| `image_too_large` | 422 | The image has more pixels than `IMAGE_MAX_PIXELS` (or trips Pillow's decompression-bomb check) |
| `attachment_not_found` | 404 | No such attachment for this tenant, or it expired |
| `attachment_quota_exceeded` | 409 | The tenant keeps `ATTACHMENTS_MAX_PER_TENANT` attachments already |
| `attachment_storage_unavailable` | 503 | Attachments cannot be written or read |
| `too_many_attachments` | 422 | A run was given more distinct images than `IMAGE_INPUT_MAX_PER_RUN` |
| `model_lacks_vision` | 422 | No model of the agent (or of any agent the run may use) can see images |
| `image_rejected` | 422 | A run was given an image that the screening blocked; the message names the rules, never the text |
| `image_screening_unavailable` | 503 | An image could not be screened, so the run was not created (`Retry-After`) |
| `media_too_large` | 413 | Larger than the size limit (checked from `Content-Length` before reading, and while reading) |
| `unsupported_media_type` | 415 | Format not recognised or not accepted, or the declared type or extension disagrees with the content |
| `duration_unreadable` / `duration_too_short` / `duration_too_long` | 422 | Duration unknown or outside the limits (unknown durations are refused, not guessed) |
| `media_unprocessable` | 422 | The provider rejected the content itself (not retried elsewhere) |
| `no_speech_detected` | 422 | The transcription came back empty |
| `transcript_rejected` | 422 | The Guardian found a credential or a blocked pattern in the transcription; the text is not returned |
| `modality_not_allowed` | 403 | The tenant may not use this modality |
| `consent_required` | 428 | The caller has not accepted the current processing notice |
| `notice_outdated` | 409 | The notice version sent to `POST /api/v1/audio/consent` or `POST /api/v1/vision/consent` is not the current one |
| `too_many_media_requests` | 429 | The concurrency limit is reached |
| `provider_misconfigured` | 502 | Every provider refused the configured credentials |
| `provider_error` | 502 | A provider adapter failed in a way it does not describe (a bug); not retried elsewhere |
| `media_unavailable` / `shutting_down` | 503 | No provider could answer (an open circuit gives `Retry-After`), or the server is stopping |
| `media_storage_unavailable` | 503 | Temporary media storage cannot be used (see "Readiness" above) |
| `provider_timeout` | 504 | Every provider timed out |
| `client_disconnected` | 499 | The client left before the answer; the provider call was cancelled (logged and audited only: nobody receives it) |

## Speech-to-text interface

A provider adapter implements `SpeechToTextProvider.transcribe(model,
request)` and raises the provider errors of the LLM layer
(`app.core.llm.errors`), so outages, rate limits, rejected credentials and
invalid requests mean the same for speech as for chat. Consumers only use
`SpeechRouter.transcribe(request)`, which:

- tries `STT_MODEL`, then each of `STT_FALLBACK_MODELS`, each with
  `STT_TIMEOUT_SECONDS`, skipping models whose circuit is open;
- falls back on outages, timeouts, rate limits, rejected credentials and
  unusable answers, and does not retry an invalid request elsewhere;
- refuses an empty transcript (`no_speech_detected`) without trying the
  next model;
- turns an unexpected error in an adapter (a bug) into `provider_error`
  without trying the next model, dropping the original error so that a
  message quoting the provider's answer cannot reach logs or traces;
- never caches: text derived from audio is not written to Redis or memory
  caches;
- logs failures with provider, model and error type only, never the
  provider's message (which could echo content) or file paths.

A `Transcript` carries the text, the language the provider detected (or
was told), the duration when reported, and the provider and model.

## Consent and processing notices

Before media is sent to an external provider, the caller must have accepted
the current processing notice for that modality. A `ProcessingNotice`
states the modality, the provider chain (`<provider>/<model>`, in order),
the region and the text shown to people. Its version is a hash of all of
these: a new text, another model or provider (including a fallback) or
another region gives a new version, and earlier acceptances no longer
count (`428 consent_required`).

Consent is recorded per tenant, per principal (the API key, or
`shared-key`) and per modality in the `media_consents` table. Accepting and
revoking are audited (`consent.accepted`, `consent.revoked`); revoking
removes the records, and the audit log keeps the history. Records hold
identifiers and the notice version only.

## Usage and cost

Media processing billed per minute is recorded in the `media_usage` table,
not in the token ledger: tenant, provider, model, seconds, bytes and cost
(from `MEDIA_PRICES`; a model without a price is recorded with no cost).
Recording never raises.

## Governance

- **Authentication and roles.** The audio routes reuse the existing
  authentication and roles: no new permission (see "Voice" below). Image
  attachments add two permissions: `attachments:read` (viewer and up) and
  `attachments:write` (member and up).
- **Tenant permissions.** The tenant permissions file
  (`TENANT_PERMISSIONS_PATH`) accepts `"modalities"` per tenant, among
  `"audio"`, `"image"` and `"document"`, or `"*"` (the default). An empty
  list keeps a tenant out of media processing; unknown values stop the
  backend at startup. `"image"` covers both uploading images (7.2a) and
  giving them to runs (7.2b).
- **Audit.** New actions: `consent.accepted`, `consent.revoked`,
  `media.temp_swept` (7.0), `audio.transcribed`, `audio.rejected` (7.1),
  `attachment.uploaded`, `attachment.rejected`, `attachment.deleted`,
  `attachment.expired` (7.2a; the purge, whatever the flags, `failure` when
  something was left for the next purge), `attachment.used` (7.2b;
  `attachment.deleted` also when a conversation is deleted),
  `attachment.reconciled` (the reconciliation of deleted conversations),
  `attachment.screened` (see [What is recorded](#what-is-recorded)).
  Events never contain media, file names or transcribed text.
- **Isolation.** Consent and usage are per tenant; workspaces are per
  request and private.

## Voice: audio upload and transcription (Phase 7.1)

A REST upload API: the client sends a recorded audio file and gets its
transcription back in the same response. There is no streaming, no
WebSocket and no real-time conversation.

### Enabling it

```
RUNS_API_ENABLED=true
MULTIMODAL_ENABLED=true
VOICE_ENABLED=true
STT_MODEL=openai/gpt-transcribe          # or whisper-1, gpt-4o-transcribe, gpt-4o-mini-transcribe
OPENAI_API_KEY=...                       # the chat models' key is reused
MEDIA_PRICES={"openai/gpt-transcribe": {"per_minute": 0.0045}}   # optional
```

The backend refuses to start with `VOICE_ENABLED` but no `STT_MODEL`, with
an `openai/...` model but no `OPENAI_API_KEY`, or with a model of a
provider that has no adapter. With `VOICE_ENABLED=false` (the default) the
routes do not exist and the OpenAPI document is unchanged.

### Endpoints

All are under `/api/v1/audio`, use the existing authentication (an API key,
or the shared key with `X-Tenant-ID`) and act for the key's tenant.

| Method and path | Permission (roles) | Purpose |
| --- | --- | --- |
| `GET /notice` | `runs:read` (viewer and up) | The processing notice: `version`, `modality`, `providers`, `region`, `text`, and whether this key has `accepted` it |
| `POST /consent` | `runs:write` (member and up) | Accept a notice: `{"notice_version": "..."}`; `409 notice_outdated` if it is not the current one |
| `DELETE /consent` | `runs:write` | Withdraw the acceptance (`204`) |
| `POST /transcriptions` | `runs:write` | Transcribe one audio file |
| `GET /usage` | `usage:read` (admin) | Transcription minutes and cost for the tenant (`?since=`) |

The path follows the API's existing `/api/v1` prefix rather than
`/v1/audio/transcriptions`.

### Transcribing

```
curl -X POST https://koreai.example/api/v1/audio/transcriptions \
  -H "Authorization: Bearer $KOREAI_KEY" \
  -F file=@meeting.m4a -F language=pt
```

The body is `multipart/form-data` with exactly one file in `file` and,
optionally, a language hint in `language` (an ISO 639 code: `pt`, `en`,
`zh-tw`...). Any other field, a second file or a repeated field is refused
(`malformed_upload`). The answer:

```json
{
  "text": "Bom dia, vamos começar a reunião.",
  "language": "pt",
  "duration_seconds": 312.4,
  "provider": "openai",
  "model": "gpt-transcribe",
  "notice_version": "8c9b928338efaf77",
  "format": "m4a",
  "size_bytes": 4718592
}
```

`language` is the language the provider detected, or the hint when the
provider does not report one (`null` when neither). `duration_seconds` is
read from the file's headers.

### Supported formats and limits

| Format | Recognised by | Duration read from |
| --- | --- | --- |
| MP3 (`audio/mpeg`) | ID3 tag or MPEG frame sync | Xing/VBRI header or frames |
| WAV (`audio/wav`) | `RIFF....WAVE` | `fmt`/`data` chunks |
| Ogg Opus or Vorbis (`audio/ogg`) | `OggS` | last page's granule position |
| FLAC (`audio/flac`) | `fLaC` | `STREAMINFO` |
| M4A/MP4 audio (`audio/mp4`) | `ftyp` box | `mvhd` box |

`AUDIO_FORMATS` narrows the list. The format comes from the content; a
declared type or extension that disagrees is refused (`415`). Limits:
`AUDIO_MAX_BYTES` (25 MB), `AUDIO_MIN_SECONDS` to `AUDIO_MAX_SECONDS`
(0.5 to 600 s), `MEDIA_UPLOAD_TIMEOUT_SECONDS` (120 s) to receive the body,
and `MEDIA_MAX_ACTIVE` / `MEDIA_MAX_ACTIVE_PER_TENANT` requests at once
(`429` with `Retry-After` beyond). A file whose duration cannot be read is
refused (`duration_unreadable`), never guessed.

### What happens to a request, in order

1. Authentication, role, tenant (existing dependencies). A refusal is
   audited as `access.denied`.
2. The notice must be configured and accepted by this key for this tenant
   (`428 consent_required`).
3. Admission: not shutting down, the tenant may use `audio`, a processing
   slot is free.
4. The body is parsed while it arrives, in memory: a `Content-Length` above
   the limit is refused before reading, and the file part is cut off at
   `AUDIO_MAX_BYTES` (`413`). Nothing is spooled to the system's temporary
   directory.
5. The content is identified, written to the request's private workspace
   (`0600` file, random name), and its duration read from its headers.
6. Only then is the audio sent to the provider, as `audio.<ext>` (the
   client's file name never leaves the server). If the client disconnects
   meanwhile, the provider call is cancelled.
7. The workspace is removed (whatever happened), usage is recorded, and
   the text is checked by the Guardian (the same credential and
   blocked-pattern rules as model output). A match withholds the text
   (`422 transcript_rejected`).
8. The answer is returned. The text is not stored anywhere.

### Provider: OpenAI

`POST {OPENAI_STT_BASE_URL or OPENAI_BASE_URL}/audio/transcriptions`:

- `gpt-transcribe`: `json`; the detected languages come back in
  `languages`, a hint goes in `languages[]`.
- `whisper-1` (legacy; OpenAI retires it on 2027-02-26): `verbose_json`,
  which adds the duration and the language name (only codes are passed on).
- `gpt-4o-transcribe`, `gpt-4o-mini-transcribe`: `json`, hint in
  `language`.

A rate limit, a `5xx` or a network error is tried once more after a short
wait; the router then falls back to `STT_FALLBACK_MODELS`. Rejected
credentials answer `502 provider_misconfigured`; audio the provider refuses
answers `422 media_unprocessable`. None of the provider's messages reach the
client, the logs or the audit log.

### Processing notice

Built from the speech chain, `STT_REGION` and `AUDIO_NOTICE_EXTRA`, for
example:

> Your audio file is sent to the speech-to-text provider openai (model
> gpt-transcribe), to be transcribed. This server keeps the audio only in
> temporary storage while your request is processed and deletes it when
> the request ends (at the latest 15 minutes later if the server stops
> unexpectedly). It does not store the transcript: the text is returned to
> you only. Deleting the local copy does not delete anything the provider
> received: the provider's own data retention terms for its transcription
> service apply.

Put the retention terms you agreed with the provider (for instance zero
data retention, or the region of an OpenAI project with data residency) in
`AUDIO_NOTICE_EXTRA`; a change gives the notice a new version and every
caller accepts it again.

### Audit and usage

- `audio.transcribed`, `success`: size, format, header duration, the
  duration the provider reported (`provider_seconds`, when it does),
  provider and model. `failure`: the same plus the error `code` (and the
  Guardian `rules` for `transcript_rejected`).
- `audio.rejected`, `denied`: the error code of a refusal before the
  provider (consent, tenant modality, size, format, duration, malformed
  body, slow upload).
- Usage (`media_usage`) bills the larger of the header duration and the
  duration the provider reports, so a file whose headers understate its
  length is billed for what was processed. An empty transcription is
  billed too (the provider processed the audio).
- The target of both audit actions is the notice version.

### Reverse proxy

Let the proxy pass bodies up to `AUDIO_MAX_BYTES` plus a little (e.g.
`client_max_body_size 26m;` in nginx) to `/api/v1/audio/transcriptions`
only, and allow a read timeout above `STT_TIMEOUT_SECONDS` plus the upload
time (e.g. `proxy_read_timeout 300s;`). See [deployment](deployment.md).

### Dependencies

Phase 7.1 adds two Python packages: `python-multipart` (Apache-2.0, at
least 0.0.31, which fixes the 2026 denial-of-service advisories) for the
multipart parser, and `tinytag` (MIT, pure Python) to read durations.

## Image attachments (Phase 7.2a)

Phase 7.2a stores images; Phase 7.2b (next section) lets runs give them
to models, behind its own flag. Uploading and storing send an image
nowhere: no provider, no consent notice and no usage cost are involved.

### Enabling it

```
RUNS_API_ENABLED=true
MULTIMODAL_ENABLED=true
ATTACHMENTS_ENABLED=true
```

With `ATTACHMENTS_ENABLED=false` (the default) the routes do not exist, no
directory is created and the OpenAPI document is unchanged. Turning it off
later turns off the features, not the cleanup: stored images still expire
and are purged on their date (at startup and every hour), and those of
deleted conversations are still removed (see "Turning the flags off:
features versus cleanup" below).

### Endpoints

| Method and path | Permission (roles) | Purpose |
| --- | --- | --- |
| `POST /api/v1/attachments` | `attachments:write` (member and up) | Upload one image as `multipart/form-data` in `file`; `201` with its metadata |
| `GET /api/v1/attachments` | `attachments:read` (viewer and up) | The tenant's attachments, newest first (`?limit=`, at most 200) |
| `GET /api/v1/attachments/{id}` | `attachments:read` | One attachment's metadata |
| `GET /api/v1/attachments/{id}/content` | `attachments:read` | The stored (sanitised) image |
| `DELETE /api/v1/attachments/{id}` | `attachments:write` | Delete it now (`204`) |

```
curl -X POST https://koreai.example/api/v1/attachments \
  -H "Authorization: Bearer $KOREAI_KEY" -F file=@photo.jpg
```

```json
{
  "id": "6f1c2b0e9a8d4c7b8e5f3a2d1c0b9a87",
  "kind": "image",
  "filename": "photo.jpg",
  "format": "jpeg",
  "mime_type": "image/jpeg",
  "size_bytes": 284311,
  "width": 1568,
  "height": 1176,
  "sha256": "9b1f...",
  "created_at": "2026-12-18T12:00:00Z",
  "expires_at": "2026-12-25T12:00:00Z"
}
```

With [image screening](#image-screening) the answer also has `"screening":
{"outcome": "no_findings", "rules": []}`. The outcome is `blocked` when runs may
not use the image, with the rules that matched, and `pending` when it is
screened (again) once a run asks for it.

An attachment of another tenant, an expired one and a malformed id all
answer `404 attachment_not_found`, the same as one that never existed.
Uploading is refused for a tenant whose `modalities` do not include
`image` (`403`); reading and deleting stay possible.

### What happens to an upload

1. Authentication, role, tenant; admission (not shutting down, tenant may
   use `image`, a processing slot is free).
2. The body is parsed in memory with the same bounded parser as audio:
   `IMAGE_MAX_BYTES` (5 MB) for the file, `MEDIA_UPLOAD_TIMEOUT_SECONDS`
   to receive it, one file in `file` and nothing else.
3. The quota is checked (`ATTACHMENTS_MAX_PER_TENANT` live attachments).
4. The format comes from the content's signature; the declared type and
   extension must agree (`415`).
5. Pillow opens it with only the matching decoder (PNG, JPEG, WebP or GIF),
   so a crafted file cannot reach any other decoder (EPS, TIFF, PSD...).
   A JPEG far larger than needed is decoded at 1/2, 1/4 or 1/8 scale. More
   than `IMAGE_MAX_PIXELS` pixels, or Pillow's own decompression-bomb
   warning, is refused (`image_too_large`) before the pixels are decoded.
6. Only the first frame is kept; the EXIF orientation is applied; every
   piece of metadata is dropped (EXIF and GPS, XMP, ICC profile, comments,
   PNG text); the longest side is reduced to `IMAGE_MAX_SIDE` (1,568 px).
7. The pixels are encoded again: JPEG (quality 90) for JPEG and opaque
   WebP sources, PNG otherwise. The upload itself is never written
   anywhere.
8. With image screening on, the text in the new image is read and checked
   (see [Image screening](#image-screening)). The upload succeeds whatever the
   result, which the answer gives.
9. The new image is written to `ATTACHMENTS_DIR/<tenant>/<id>` (`0600`,
   in a `0700` tenant directory, under a temporary name then renamed; no
   link is followed), then its row is added.

Decoding runs in a worker thread. The client's file name is kept only for
display (last path component, control characters removed, at most 255
characters); it is never used as a path and never written to the audit log.

### Retention and deletion

- Each attachment expires `ATTACHMENTS_RETENTION_DAYS` (7) after upload.
  Expired attachments disappear from every read at once.
- A purge runs at startup and then every hour, whatever
  `ATTACHMENTS_ENABLED` and `MULTIMODAL_ENABLED` say (see "Attachment
  maintenance with the flags off" below): it deletes expired attachments
  (file, row and uses) and removes files under tenant directories that have
  no row and are older than an hour (an upload interrupted between its two
  writes, or a deletion whose file removal failed). Expiry is each
  attachment's own `expires_at`, set at upload: changing
  `ATTACHMENTS_RETENTION_DAYS` later does not move it. An expired file goes
  before its row; if it cannot be removed, the row stays and the next purge
  tries again (`ERROR` log with the tenant, the id and the error code, never
  a path). It is audited as `attachment.expired` (actor `system`, with the
  count; `failure`, with `failed` or `skipped`, when something was left for
  the next purge).
- `DELETE /api/v1/attachments/{id}` deletes the row at once and then the
  file (the purge retries a file that could not be removed).
- The SQLite backup (`python -m app.core.backup`) holds attachment rows
  (metadata), not images. A snapshot of the whole `/data` volume does hold
  the images: keep such snapshots no longer than the retention you promise.
- Deleting a conversation deletes the attachments its runs were given
  (7.2b, see "Images for models" below), at once while the flag is on,
  otherwise at the next maintenance round (within the hour) or startup.
  Runs cannot be deleted, so there is no cascade from runs.

### Served images

`GET .../content` answers the stored image with `X-Content-Type-Options:
nosniff`, `Content-Security-Policy: default-src 'none'; sandbox`,
`Cache-Control: private, no-store` and an `inline` disposition named after
the id, never the client's file name.

### Dependencies

Phase 7.2a adds `pillow` (MIT-CMU), at least 13.0.0, the release that fixes
the 2026 security advisories. Image screening adds the `ocr` extra, in the
Docker image: RapidOCR (Apache-2.0), ONNX Runtime (MIT) and OpenCV (Apache-2.0,
with FFmpeg libraries under the LGPL), at exact versions, because another
version reads differently.

## Images for models (Phase 7.2b)

Phase 7.2b lets a run be given image attachments (uploaded with Phase 7.2a):
the agents that run its tasks send them, with the objective, to models
that can see images. Images are sent inline with each request (base64);
nothing is uploaded to a provider's file storage. There is no streaming
and no new transport: runs are started as before, with `POST
/api/v1/runs`.

### Enabling it

```
RUNS_API_ENABLED=true
MULTIMODAL_ENABLED=true
ATTACHMENTS_ENABLED=true
IMAGE_INPUT_ENABLED=true
```

With `IMAGE_INPUT_ENABLED=false` (the default) `/api/v1/vision` does not
exist, and a run that names attachments is refused with `422`; a run
without them is unchanged. The OpenAPI document gains two optional fields
whatever the flag: `attachments` in the run request (a list of ids, empty
by default) and in the run (`RunAttachment` references, empty for runs
without images).

### Starting a run with images

1. Upload the images (`POST /api/v1/attachments`).
2. Read the image processing notice (`GET /api/v1/vision/notice`) and
   accept its version (`POST /api/v1/vision/consent` with
   `{"notice_version": "..."}`).
3. Start the run with the attachment ids:

```
curl -X POST https://koreai.example/api/v1/runs \
  -H "Authorization: Bearer $KOREAI_KEY" -H "Content-Type: application/json" \
  -d '{"objective": "What is broken in this machine?", "agent": "analyst",
       "attachments": ["6f1c2b0e9a8d4c7b8e5f3a2d1c0b9a87"]}'
```

The images are labelled A1, A2... in the order given (an id given twice
counts once). The run lists them, as references only:

```json
"attachments": [
  {"label": "A1", "id": "6f1c2b0e9a8d4c7b8e5f3a2d1c0b9a87",
   "media_type": "image/jpeg", "width": 1568, "height": 1176}
]
```

| Method and path | Permission (roles) | Purpose |
| --- | --- | --- |
| `GET /api/v1/vision/notice` | `attachments:read` (viewer and up) | The image processing notice: version, models, text, and whether this key accepted it |
| `POST /api/v1/vision/consent` | `runs:write` (member and up) | Accept a notice version (`409 notice_outdated` if it is not the current one) |
| `DELETE /api/v1/vision/consent` | `runs:write` | Withdraw consent (`204`); runs with images are refused again |

### What is checked, in order

A run (or a resumed run) with attachments is refused before it is created,
with nothing sent anywhere, unless:

1. `IMAGE_INPUT_ENABLED` is on (`422`);
2. the caller has `runs:write` and `attachments:read` (`403`);
3. the tenant may use `image` (`403 modality_not_allowed`);
4. there are at most `IMAGE_INPUT_MAX_PER_RUN` (5) distinct images (`422
   too_many_attachments`; more than 20 ids is a validation error);
5. each is a live attachment of the tenant (`404 attachment_not_found`,
   the same for another tenant's, an expired or a malformed id);
6. the agent, or for a planned run at least one agent the tenant may use,
   has a model that can see images (`422 model_lacks_vision`);
7. the caller accepted the current image notice (`428 consent_required`;
   see [The image processing notice](#the-image-processing-notice));
8. the screening found nothing in any of its images (`422 image_rejected`;
   see [Image screening](#image-screening)).

Consent is checked again when the run starts, before each task's attempt,
and before every model call that carries images (each round of an agent's
tool loop, each fallback model): once the caller withdraws it (`DELETE
/api/v1/vision/consent`), the run's images are not sent again, and the
tasks that needed them fail. A model request already sent cannot be
recalled.

The run's use of each attachment is recorded before the run can start. If
that record cannot be written, the run is failed without starting and the
request answers `503 attachment_storage_unavailable`, so no run is given
images that deleting its conversation would miss. The same holds for the
mark on its conversation (see
[Approval in runs that involve images](#approval-in-runs-that-involve-images)).

When the run starts, its images are read from the attachment store in an
`images` span; if one was deleted or expired in between, or does not match
its stored SHA-256, the run fails before any model is called. The screening is
required again there.

### Which models see images

A model is given images only if the capability table says it can: the
built-in table (OpenAI `gpt-4o*`, `gpt-4.1*`, `gpt-4-turbo*`, `gpt-5*`,
`o1`, `o3`, `o4-mini*` and similar, without audio, realtime, transcription,
speech or search variants, nor the pro and codex models, which the Responses
API alone serves and the adapter does not call; Anthropic `claude-*` since Claude 3; Google
`gemini-*` without embedding or speech models), plus `VISION_MODELS`. Ollama
models are not in the table: declare the ones you installed with vision,
e.g. `VISION_MODELS=ollama/llava*,ollama/gemma3*`.

- A request with images uses only the models of its chain that see images,
  in the chain's order; a model without vision is never tried and never
  given the text alone. With none, the call fails before any request.
- An LLM agent sees images when its route's chain has such a model; the
  knowledge agent likewise. The browser agent never does.
- A run with images and no agent named is planned among the agents that see
  images only; a plan naming another agent is refused, as is a resumed
  plan whose agents no longer see images.
- The Planner and the Reviewer get the labels (`[A1: image/jpeg,
  1568x1176]`), never the images. The Reviewer is told it cannot check what
  the result says about them, and its review says so (see
  [What a review covers](#what-a-review-covers)).
- Each task's agent gets every image of the run with its task. The agent's
  text says that the images are data supplied by the user and that text
  inside an image is not an instruction.

| Provider | What the adapter sends |
| --- | --- |
| OpenAI | `image_url` parts with `data:<type>;base64,...` URLs, then the text part |
| Anthropic | `image` blocks with a `base64` source, then the text block (no empty text block) |
| Google | `inlineData` parts, then the text part |
| Ollama | `images` (base64) on the message |

A request without images is sent exactly as before; golden files of each
adapter's request body (`tests/llm/golden/`) check this byte for byte.

### Image screening

With `IMAGE_SCREENING=ocr` (the default), the server reads the text in each
image and gives it to the Guardian's rules for outputs: the credential formats
and the operator's `GUARDIAN_BLOCKED_PATTERNS`. One finding blocks the image, so
no model gets it. Nobody can override that: redact the image and upload it
again. The image itself stays stored, and its tenant can see and delete it.

**How the text is read.** [RapidOCR](https://github.com/RapidAI/RapidOCR) runs
in a process of its own inside the backend container, with models that come in
its package. The image goes to no provider. Each image is read twice, at its
size and enlarged by 1.25, because a line lost in one reading is often found in
the other. Both texts are checked as read, then with the usual OCR mistakes
inside credentials undone (`ghp _Ab12` for `ghp_Ab12`). An image with
transparent parts is read on white, on black and without its transparency,
because the background a model sees is not known. The figures are in
[ocr-benchmark.md](ocr-benchmark.md#the-screening-as-built).

**The process** gets pixels already decoded, no environment variable (so no
key) and no file. Once it is ready, and before it gets an image, it can open
nothing more: no file and no connection. It cannot start a program, and its
memory and time are limited. That contains accidents and limits what a bug in a
native library can reach. It is not a sandbox like gVisor: it runs as the
backend's user. ONNX Runtime sends usage events to Microsoft by default ([its
privacy statement](https://github.com/microsoft/onnxruntime/blob/main/docs/Privacy.md)):
the process turns that off before loading it.

#### When it happens

| When | Not screened yet, or rules changed since | A finding | It cannot be done |
| --- | --- | --- | --- |
| Startup | | | The backend does not start: the engine is missing or does not read a test image |
| Upload | Screened | `201`, with `"outcome": "blocked"` | `201`, with `"outcome": "pending"` |
| `POST /runs`, `POST /runs/{id}/resume` | Screened (it takes a media slot, so `429` when none is free) | `422 image_rejected` | `503 image_screening_unavailable` with `Retry-After` |
| The run loads its images | Screened | The run fails before any model is called | The run fails before any model is called |

"Cannot be done" covers a timeout, a crash, the memory limit and any error of
the engine or of the check. The process is then replaced for the next image. If
the result cannot be written to the database the run is refused too (`503
attachment_storage_unavailable`).

A result holds for the engine, its models and the rules it was made with.
Upgrading the engine or changing `GUARDIAN_BLOCKED_PATTERNS` makes the images
already uploaded `pending`.

#### What is recorded

- On the attachment's row (`screening`): the outcome, the rules that matched,
  how many findings, the engine's versions, a digest of the engine and rules
  used, and the date. It goes with the attachment.
- In the audit log, `attachment.screened`: each screening, and each run refused
  because of a kept result. `success` (no finding), `denied` (blocked) or
  `failure` (not possible), with the stage (`upload`, `admission`, `run`), the
  outcome, the rules and the count.
- The text read in an image: **nowhere**. It stays in memory while it is
  checked, and is not in answers, logs, traces, the audit log or the database.

#### Turning it off

`IMAGE_SCREENING=off` is for development, on a machine without the `ocr` extra.
The backend logs a warning, and refuses to start with it in production. It also
refuses to start in production with image input on and
`GUARDIAN_DETECT_SECRETS=false`, which would leave images unchecked for
credentials.

#### Cost of the screening

- **Time.** On 4 cores: 1.5 s for a 1,280 x 800 screenshot with some lines of
  text. An image full of 12 px text, the worst case, takes 10 s at that size and
  23 s at 1,568 x 1,568. An upload waits for it. One image is read at a time;
  the others wait. Images with transparent parts take up to three times as long,
  within the same limit (`IMAGE_SCREENING_TIMEOUT_SECONDS`).
- **Memory.** About 200 MB while idle and 1 GB at the peak. The limit counts
  what the process allocates, which is a little more: 1.2 GB at the peak.
- **Larger images.** A 3,000 x 3,000 image full of small text takes 90 s and
  allocates 3.4 GB. When you raise `IMAGE_MAX_SIDE`, raise
  `IMAGE_SCREENING_MEMORY_MB` and `IMAGE_SCREENING_TIMEOUT_SECONDS` too, or
  large images cannot be used.
- **Disk.** About 350 MB more in the backend image.

#### What it does not do

- It finds text that OCR can read and rules can match. Handwriting, very small
  or faint text, text hidden on purpose and QR codes can pass. `no_findings`
  does not mean that an image is safe.
- It does not detect prompt injection, nor personal data, nor what an image
  shows without text. Runs with images keep the restrictions below.
- A false alarm blocks the image for good. The OpenAI rule, for one, matches
  long hyphenated names that start with `sk-`
  (`sk-learn-pipeline-for-the-monthly-report`).

### Approval in runs that involve images

Text inside an image can be written to look like an instruction, and the
screening does not detect that. So what such a run may do without a
person is limited, whatever the models decide. This is containment, not
detection: it does not find or stop prompt injection in images.

The rule applies to:

- a run that **was given images** (`attachments`);
- every other run of a conversation in which some run was given images
  (**image history**), even when it is given none itself: it may receive
  text derived from those images through the conversation's messages.

In those runs a tool call waits for human approval unless its tool is a read
that the server classifies as low risk:

| `risk` of the tool | What it is | Runs that involve images | Other runs |
| --- | --- | --- | --- |
| `write` | Changes data or acts outside | **Approval, always** | The tools file's policy (approval by default) |
| `sensitive_read` | Private data: customer or user records, private files or messages, internal databases, bulk retrieval | **Approval** | The tools file's policy (automatic by default) |
| `unclassified` | A read nobody classified | **Approval** | Same |
| `low_risk_read` | Public information, or data of similarly low risk | The tools file's policy (automatic by default) | Same |

- **Where it is enforced.** In the tool executor, the only code that runs a
  tool for an agent, on each call. `"requires_approval": {"<tool>": false}`
  in the tools file does not lift it, and no request field, agent or model
  has a say in it. Permissions (agent grants, tenant permissions, tools
  owned by a tenant) are checked first and are unchanged. If the backend
  cannot tell whether the run involves images, the call is refused.
- **Classification.** Only the server's code and the tools file classify a
  tool. A REST operation declares `"read_risk": "low"` or `"sensitive"`;
  only a `GET` that reads may, and an operation without it is unclassified.
  Any other method counts as a write here, even with `"access": "read"`.
  Built in: `slack.read_messages` is sensitive and `sandbox.run_python` low
  risk (its container has no network and none of the host's files).
  `GET /api/v1/tools` shows each tool's `risk`.
- **The Browser agent** fetches pages without a tool call. It never takes
  part in a run with images; in a conversation with image history it fetches
  only the URLs written in the user's objective.
- **The Researcher's search** of the tenant's own documents stays automatic.
- **The run waits, as for any approval**, and goes on once the call is decided
  (see [Human approval](execution-recovery.md#human-approval)). Its images are
  read again then, so they must still exist, and the consent must still stand.
  The result of a held read reaches the approver and the model that asked.

**How the conversation is marked.** `conversation_image_runs` (SQLite) names
each run of a conversation that was given images (`attached`) and the runs
recorded after it (`inherited`), per tenant. The mark is written before the
run can start and checked again before its images are read. If it cannot be
written, the run is failed without starting and the request answers `503
attachment_storage_unavailable`. The conversation is looked up again at each
tool call, so a run already in progress is held to the rule as soon as
another one brings images in.

- A run that failed or was cancelled keeps its mark. So does a conversation
  whose images expired or were deleted: the text derived from them is still
  there.
- The mark goes only with the conversation (`DELETE
  /api/v1/conversations/{id}`), which deletes its messages too.
- Other conversations and other tenants are never affected.
- Conversations that had runs with images before this existed are marked at
  the backend's next start.

**What shows it.**

| Where | Field |
| --- | --- |
| Run | `attachments` (its own images); `conversation_has_image_history` (another run of its conversation was given some) |
| Conversation | `has_image_history` |
| Conversation message | `image_context`: `attached`, `inherited` or null |
| Approval request | `run_has_images`, `conversation_has_image_history`, `image_labels` (A1, A2... of the run's own images). The two flags are null on requests made before they were recorded |
| Slack approval message | An "Images" line that says the same in words |
| Review | `image_content_checked` (see below) |

None of them holds an image, text read from one, an attachment id or a path.
The models of a later run are told which earlier messages may derive from
images, and that the images are not given again.

### What a review covers

The Reviewer gets the images' labels only: no image, and no text the
screening read in one. In a run that involves images its review therefore says
`"image_content_checked": false`: **an `approved` verdict does not confirm
anything the result says about what the images show.** The field is null when
no images are involved. It is set by the backend, not by the Reviewer's
model. The verdict stays advisory: a rejected result still completes, and
the Reviewer is told not to reject a result only because it discusses an
image it cannot see.

### The image processing notice

`GET /api/v1/vision/notice` separates two groups:

- **Who receives the images**: the models of the agents that can see images,
  and the hosts they are reached at (also listed in `providers`).
- **Who receives information derived from them, without the images**: the
  Reviewer (with its configured models and hosts, or not mentioned when
  `REVIEW_RESULTS=false`), and the models of the conversation's later runs.
  Those are described, not listed: they are whatever is configured when
  those runs start. Neither gets the original images automatically.

The notice's version is a hash of its text and models, so this text made a
new version: **callers who accepted an earlier one must accept again** (`428
consent_required` until they do), and no earlier acceptance is carried over.
Changing the Reviewer's models or their host also makes a new version. With
image screening, the notice also says that the text in each image is read and
checked on this server first, which made another new version. The
notice covers models. Tools and Slack that a deployment lets agents use are
the operator's to describe, in `IMAGE_NOTICE_EXTRA`.

### What is kept

- **The run** keeps references (label, id, type, size), never images or
  file names. Its result, which may describe the images, is kept like any
  run's result (runs cannot be deleted; see the last section).
- **The conversation** records the objective with the labels
  (`[Attached images: [A1: image/jpeg, 1568x1176]]`) and the result; a
  later run of the conversation is given the images only if it names them
  again. The conversation is marked as one that had images, for as long as
  it exists.
- **The LLM cache** (off unless `LLM_CACHE_TTL_SECONDS` is set) keys a
  request by each image's SHA-256, never its bytes; the cached answer may
  describe the image and is kept for that TTL.
- **Logs, traces and metrics** carry counts (the `images` attribute of
  `llm.chat` spans, the `images` span), never images, base64 or file
  names.
- **Uses.** Each run's use of an attachment is recorded in
  `attachment_uses` (attachment, tenant, run, conversation) and audited as
  `attachment.used`; a use row is deleted with its attachment.

### Deletion

- Deleting a conversation (`DELETE /api/v1/conversations/{id}`) deletes the
  attachments its runs were given, rows and files, each audited as
  `attachment.deleted` with `reason: conversation_deleted`. They go first,
  including those of runs of the conversation admitted while it is being
  deleted: if that fails, the conversation is kept and the request answers
  `503 attachment_storage_unavailable`, so deleting it again deletes both. An
  attachment used in several conversations goes with the first one
  deleted.
- While `ATTACHMENTS_ENABLED` (or `MULTIMODAL_ENABLED`) is off the
  attachment store is not built, so deleting a conversation then deletes
  the conversation only. Its attachments stay until the **next maintenance
  round** (at most an hour later) or the next startup, whichever comes
  first, whose reconciliation deletes them (see below). Restart the backend
  after such deletions when the images must go at once.
- Deleting an attachment, or its expiry, leaves the runs that used it
  holding a reference to nothing; resuming such a run answers `409`.
- Nothing here deletes what a provider received: each provider's terms
  apply, which the notice says.

### Startup reconciliation of deleted conversations

Every startup of the backend (with `RUNS_API_ENABLED`, which opens the
database), whatever `MULTIMODAL_ENABLED`, `ATTACHMENTS_ENABLED`,
`IMAGE_INPUT_ENABLED` and `MEMORY_ENABLED` say, reconciles the attachment
uses against the conversations, before it accepts requests
(`app/multimodal/reconciliation.py`). While the attachment service is not
built, every hourly maintenance round reconciles again (see "Attachment
maintenance with the flags off" below). The database is the source of truth:

- A use (`attachment_uses`) is **stale** when it names a conversation that
  its tenant does not have. A conversation with that id that belongs to
  another tenant does not make it valid.
- An attachment with a stale use is **deleted** (its file, then its row and
  all its uses) unless a use of the same tenant names a conversation that
  still exists: then only its stale uses are removed and it is **kept**.
  This differs from deleting a conversation while the flag is on, which
  deletes an attachment shared with another conversation too: the
  reconciliation only removes what nothing alive refers to.
- A use by a run without a conversation does not keep an attachment of a
  deleted conversation (as with the flag on). Attachments no conversation
  ever used are never touched, and expiry is unchanged: expired
  attachments are the purge's job (which, with the flags off, runs in the
  same maintenance round, right after).

Safeguards:

- Each attachment is decided in one write transaction, which reads its
  uses again: a use recorded meanwhile by an existing conversation keeps
  it. At startup it runs before the backend accepts requests; the hourly
  rounds run only while the attachment service is not built, when no run
  can be given images, so no use can be recorded during them (the backend
  is one process per SQLite database).
- The file goes first, after that transaction and before a second one
  that deletes the rows, so no database lock is held while a file is
  removed (nothing can record a use in between, see above). If it cannot
  be removed, the rows stay and the next startup or maintenance round tries again
  (`ERROR` log with the tenant, the attachment id and the error code, never
  a path or image data). If the database fails after the file went, the
  rows stay without a file and the next one deletes them.
- Files are removed only as `ATTACHMENTS_DIR/<tenant>/<id>`, relative to the
  directory's descriptor, without following links. The directory is
  checked first and never created or changed: one that must not be used (a
  link, not a directory, a shared directory) stops the reconciliation and
  keeps every row; one that does not exist holds no file, so only rows are
  removed.
- With nothing to reconcile it does nothing: no table and no directory is
  created. It never stops startup: a failure is logged and audited, and the
  next startup or maintenance round tries again.

Each attachment deleted is audited as `attachment.deleted` (actor `system`,
`reason: conversation_reconciled`, `conversations`: the deleted
conversation ids), and the round as `attachment.reconciled` (actor
`system`, no tenant; details: `deleted`, `kept`, `uses_removed`,
`failed`; outcome `failure` when something was left for the next
startup or maintenance round).

### Attachment maintenance with the flags off

While the attachment service is not built (`ATTACHMENTS_ENABLED` or
`MULTIMODAL_ENABLED` off), the backend still enforces attachment retention
(`app/multimodal/maintenance.py`). It runs a maintenance round at startup,
before it accepts requests, and then one every hour while it runs:

1. the reconciliation of deleted conversations above;
2. the purge of expired attachments and stray files, with the same function
   the attachment service uses while the flag is on
   (`purge_attachments` in `app/multimodal/attachments.py`), so the same
   expiry date (each attachment's own `expires_at`), the same stray rule
   and the same safeguards apply whatever the flags.

With the service built, nothing changes: the service purges at startup and
every hour, deleting a conversation deletes its attachments at once, and
the reconciliation runs at startup.

What a round never does: it builds no attachment service, mounts no route
(the attachment and vision routes stay absent, `404`, and out of the
OpenAPI document), lets no run be given images (`422`), creates no table
and no directory, and reads no image. It only deletes, and only what is
expired, stray, or used only by deleted conversations: a live attachment
is never touched, whoever uses it.

Safeguards, as for the reconciliation:

- The database is the source of truth. Without an `attachments` table
  (attachments never enabled) a round does nothing. An expired attachment's
  file goes first, then its row and its uses in one transaction; a file that
  cannot be removed keeps its row for the next round. Uses that name an
  attachment whose row is gone (a run admitted while its attachment was
  being deleted or purged) are removed.
- `ATTACHMENTS_DIR` is checked and never created or changed. One that must
  not be used (a link, not a directory, a shared directory) stops the purge
  and keeps every row (`attachment.expired`, `failure`, `skipped:
  unsafe_root`); one that does not exist holds no file, so only rows are
  removed. Files are removed only as `ATTACHMENTS_DIR/<tenant>/<id>` (or as
  entries of a tenant directory, for strays), relative to the directory's
  descriptor, without following links.
- Every row is matched on its tenant: an attachment, a use or a stray file
  of one tenant never keeps or removes another tenant's.
- A round never raises and never stops the backend: a failure (database
  locked, directory unusable, a relative `ATTACHMENTS_DIR`) is logged and
  audited, and the next round tries again. Logs and audit events carry
  counts, tenants, attachment ids and error codes, never image data, file
  names or file paths.
- Repeated rounds are idempotent: a round that finds nothing to do changes
  nothing and records nothing.

Limits: the rounds run only while the backend runs with `RUNS_API_ENABLED`
(which opens the database); a backend stopped for days purges what expired
meanwhile at its next startup. An image expires at most about an hour after
its date (the interval of the rounds), as with the flag on.

### Turning the flags off: features versus cleanup

Turning `ATTACHMENTS_ENABLED` off (and so `IMAGE_INPUT_ENABLED`, which
needs it) turns off the **features**: the attachment and vision routes do
not exist, nothing can be uploaded, read or given to a run, and the
attachment service is not built. It does not turn off the **cleanup**: the
maintenance rounds above purge expired attachments and reconcile deleted
conversations, at startup and every hour, and they enable nothing (no
route, no upload, no read, no directory).

| With the flag off | Still happens | Does not happen |
| --- | --- | --- |
| Deleting a conversation | Conversation and messages deleted at once; its attachments at the next maintenance round (within the hour) or startup | Attachments deleted at once |
| Attachment expiry | Expired attachments and stray files purged at startup and every hour, as with the flag on | Nothing: nothing reads attachments, expired or not |
| Uploads, reads, runs with images | Nothing | Everything: `404` (routes absent) or `422` for runs |

### Cost

Image tokens are billed by the provider and recorded like any other tokens
(`GET /api/v1/usage`). An image is sent with every model call of every task
of the run, including each round of an agent's tool loop, so a planned run
with several tasks pays for its images several times. There is no estimate
before the call; `IMAGE_INPUT_MAX_PER_RUN` and `IMAGE_MAX_SIDE` bound it.

### Known limitations

- The screening finds credentials and blocked patterns that OCR can read, not
  instructions written in an image (the agent's text tells it to treat image
  text as data). See [What it does not do](#what-it-does-not-do).
- The Reviewer does not see images, nor text read in them: its
  verdict does not cover what a result says about them.
- Prompt injection in images is contained, not solved: a run can still be
  misled in what it writes, and in the arguments of low-risk reads, which
  stay automatic and can carry text derived from an image.
- An approver sees that images are involved, not what they show.
- The mark follows the conversation. Text that someone copies by hand from
  a marked conversation into a new one is not tracked.
- Images are given to every task of a planned run; a plan cannot give an
  image to one task only.
- A resumed run, and one that waited for an approval, need their images to
  still exist; there is no way to give them new ones.
- With `ATTACHMENTS_ENABLED` off, the attachments of a deleted conversation
  and expired attachments go at the next maintenance round or startup (up
  to an hour late, not at once; see
  [Attachment maintenance with the flags off](#attachment-maintenance-with-the-flags-off)).
- The reconciliation and the maintenance rounds run only when the backend
  opens its database (`RUNS_API_ENABLED=true`).

## Data kept, and for how long

| Data | Where | How long |
| --- | --- | --- |
| Uploaded media | Process memory while it is received, then the temporary workspace (`MEDIA_TMP_DIR`) | Until its request ends; at most `MEDIA_TMP_MAX_AGE_SECONDS` after a crash |
| Transcribed text | The HTTP response only | Not kept: not in the database, logs, traces, caches or runs |
| Audio and text at the provider | The provider (OpenAI for `openai/...`) | The provider's terms for its transcription endpoint (see the processing notice); deleting the local copy does not delete them |
| Uploaded image, as sent | Process memory while it is received and decoded | Until its request ends: never written anywhere |
| Image attachment (sanitised copy) | `ATTACHMENTS_DIR/<tenant>/<id>` (`/data` volume in production) | `ATTACHMENTS_RETENTION_DAYS` (7), or until deleted; purged hourly |
| Attachment metadata (display name, sizes, SHA-256, uploader, dates) | `attachments` (SQLite) | Same as the image |
| Text read in an image by the screening | Memory of the OCR process and of the backend | While the image is checked; nothing written |
| The result of the screening | `attachments` (SQLite): outcome, rules, count, engine, digest of the rules, date | Same as the image |
| Images given to a run (7.2b) | Process memory while its tasks run; the request to the provider | Until the run ends; nothing written |
| Images at the provider (7.2b) | The provider of each model that saw them | The provider's terms (see the image notice); deleting the attachment does not delete them |
| A run's image references (7.2b) | `runs` (SQLite): label, id, type, size | Kept like the run |
| A conversation's image mark | `conversation_image_runs` (SQLite): conversation, tenant, run, `attached` or `inherited`, date | Until the conversation is deleted; it outlives the images |
| Uses of attachments (7.2b) | `attachment_uses` (SQLite): attachment, tenant, run, conversation | Until the attachment is deleted or expires, or (a use by a deleted conversation) the next startup, or the next maintenance round while the attachment service is off |
| Answers about images (7.2b) | The run's result and its conversation; the LLM cache if enabled | Like any run result; the cache's TTL |
| Consent | `media_consents` (SQLite) | Until revoked |
| Usage | `media_usage` (SQLite): tenant, provider, model, seconds, bytes, cost | Kept, like the token ledger |
| Audit events | `audit_events` (SQLite, append-only): metadata only | Kept |

## Transcripts and the run lifecycle

Runs cannot be deleted today: with `MEMORY_ENABLED` every run, including its
objective, is kept in SQLite. The voice stage (7.1) therefore returns
transcripts to the caller and stores none, and never starts a run by itself:
a transcript reaches the run history only if a client submits it as a run's
objective, and then it is kept like any other objective. Ephemeral runs, or
deletion of runs with a retention period, are architectural changes
proposed for decision before transcripts are routinely sent as run
objectives in production; neither is part of Phases 7.0 or 7.1.

The image stage (7.2b) follows the same rule: a run keeps references to its
images, never the images, and the images go with their attachment
(expiry, deletion, or deletion of a conversation that used them). A run's
result, which may describe an image, is kept like any other run's result
until ephemeral runs or run deletion is decided.
