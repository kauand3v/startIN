# Security

How startIN protects data, limits what agents can do and keeps secrets, and what it does not protect against. To report a vulnerability, see [SECURITY.md](../SECURITY.md).

- [Trust boundaries](#trust-boundaries)
- [API keys](#api-keys)
- [Authorisation](#authorisation)
- [Control Center sessions](#control-center-sessions)
- [Tenant isolation](#tenant-isolation)
- [Secrets](#secrets)
- [Outbound traffic](#outbound-traffic)
- [Code sandbox](#code-sandbox)
- [Media and consent](#media-and-consent)
- [Limits against abuse](#limits-against-abuse)
- [Production stack](#production-stack)
- [Checklist before you expose it](#checklist-before-you-expose-it)
- [Known gaps](#known-gaps)

## Trust boundaries

```mermaid
flowchart LR
    CL["Clients and Slack<br/>untrusted"]:::ext --> G1["Key or signature,<br/>tenant, role"]:::guard
    G1 --> RT["Backend"]:::core
    MO["Model output<br/>untrusted"]:::agent --> G2["Grants, schemas,<br/>Guardian, approval"]:::guard
    DO["Documents, web pages,<br/>tool results, images<br/>untrusted"]:::data --> G3["Quoted as data,<br/>Guardian, screening"]:::guard
    G2 --> RT
    G3 --> RT
    RT --> G4["Allowlists, public<br/>addresses only"]:::guard --> EX["Outside systems"]:::ext

    classDef core fill:#111214,stroke:#B7F36B,color:#E9E7DF
    classDef agent fill:#B7F36B,stroke:#111214,color:#111214
    classDef guard fill:#FF765E,stroke:#111214,color:#111214
    classDef data fill:#E9E7DF,stroke:#111214,color:#111214
    classDef ext fill:#7774E8,stroke:#111214,color:#111214
```

The design assumes a model **can** be talked into asking for the wrong thing. So what a model wants never decides what happens. Configuration, code and people do.

## API keys

With `AUTH_MODE=api_keys`, each person or service has its own key, which belongs to one tenant and has one role.

```bash
python -m app.security keys create --tenant acme --name "crm sync" --role member --expires-in-days 90
python -m app.security keys list --tenant acme
python -m app.security keys revoke <key id>
```

In a Compose stack, put `docker compose … exec backend` in front.

- A key looks like `kai_<id>_<secret>` and is shown once. Only its SHA-256 hash is stored.
- Keys can expire and can be revoked. Both take effect on the next request.
- There is no endpoint to manage keys. Creating one needs access to the server.
- A wrong key answers `401` and is audited as `auth.failed`.

`AUTH_MODE=shared_key` has one key with full rights over **every** tenant. It exists for development, and the backend refuses to start with it when `ENVIRONMENT=production`.

## Authorisation

Four fixed [roles](governance.md#roles) decide what a key can do. Every route declares its permission, and a test fails if one does not. What agents can do is a separate question, answered by [grants, tenant permissions and approvals](governance.md).

## Control Center sessions

Whoever signs in to the [Control Center](frontend.md#sign-in) hands it their API key. Its server keeps the key inside an encrypted, `HttpOnly`, `SameSite=Strict` cookie for 12 hours and sends it to the backend with each call.

- It forwards a fixed list of backend routes. The backend checks the permission of every call.
- Changes need the same origin and a header that other sites cannot send. Pages carry a Content-Security-Policy with a nonce.
- Text written by a model is shown without HTML and without loading images.
- **Signing out deletes the cookie and nothing else.** A stolen copy works until it ends. Revoke the key.
- **Attempts to sign in are not limited.** Put a limit in your reverse proxy.

## Tenant isolation

- Each run, trace, conversation, document, approval, operation, attachment, consent, audit event and usage record belongs to a tenant. Reading another tenant's answers `404` or leaves it out of the list.
- Vector searches filter on the tenant, and results are checked again in code.
- Slack tools belong to `SLACK_TENANT_ID` and are invisible to the runs of others.
- Cache keys include the tenant.
- `RUNS_MAX_ACTIVE_PER_TENANT` keeps one tenant from taking every slot.

Isolation is logical. Tenants share one process, one database and one vector collection. If you need physical separation, run one deployment per tenant.

## Secrets

- Every secret can come from a file, with [`<NAME>_FILE`](configuration.md#secrets-from-files).
- Secret values known to the backend, and anything shaped like a credential, are replaced with `[REDACTED]` in logs, exception text included.
- The Guardian blocks credentials in agent outputs, tool arguments and tool results.
- A tools file that contains a credential is refused. Connectors name a variable.
- Prompts, outputs and tool arguments are never written to logs or to the audit log. They are stored in the run.

## Outbound traffic

| From | Rules |
|---|---|
| **REST connectors** | Fixed host, method and path. Public addresses only, unless `allow_private_network`. Credentials only over `https`, unless `allow_insecure_http`. No redirects. Response size and time are capped. |
| **Browser agent** | Allowed domains only, default ports, public addresses, three redirects at most and each one checked, HTML and text only, size capped. |
| **Slack** | Allowed channels only. Text is escaped, so it cannot ping `@channel` or hide a link. |
| **Model providers** | The configured endpoints. What you send is subject to the provider's terms. |

Requests from Slack must carry a valid signature that is less than five minutes old.

## Code sandbox

`sandbox.run_python` runs code an agent wrote, in a new container for each call, under gVisor. It has no network, a read-only file system, an unprivileged user without capabilities, and limits on memory, CPU, processes, time and output. It gets none of the backend's environment. There is no other way to run code.

It needs Docker and `runsc` on the backend's host. Validate that installation yourself: startIN does not check that gVisor isolates as it should.

## Media and consent

Off by default. Before audio or images go to an external provider, the caller accepts a versioned notice that names it. Changing the models asks again. Uploaded images are decoded and written again without metadata. The text in an image is read locally and checked by the Guardian before a model gets the image. See [Multimodal](multimodal.md).

## Limits against abuse

There is **no rate limiting** by requests per second. What exists limits work in progress: runs overall and per tenant, ingestions, media requests, sandbox containers, tool calls per task, time per task and run, and tokens per run. Put a rate limit in your reverse proxy.

## Production stack

`docker-compose.prod.yml` sets what matters, whatever is in `production.env`:

- `ENVIRONMENT=production` and `AUTH_MODE=api_keys`.
- An unprivileged user, a read-only file system and `no-new-privileges` for the backend.
- Backend and Control Center on `127.0.0.1` only. You provide the reverse proxy with TLS.
- Redis with a password and Qdrant with an API key, both reachable only inside the stack.
- Secrets mounted as files, and rotated container logs.

CI starts this stack and checks it with `prod-smoke-test.sh`. It has not been through an external security review.

## Checklist before you expose it

- [ ] `AUTH_MODE=api_keys`, with one key per person or service, the smallest role that works, and an expiry.
- [ ] TLS and a rate limit in front.
- [ ] `/docs` and `/openapi.json` blocked in the proxy, if you do not want the schema public.
- [ ] A tenants file with a restrictive `default`.
- [ ] No `requires_approval: false` on a write that you would not let run at 3 in the morning.
- [ ] `TOOL_APPROVAL_SECOND_PERSON=true`, if nobody should approve what they asked for themselves.
- [ ] An [agent registry](agent-governance.md), if somebody has to answer for each agent.
- [ ] An alert on `koreai_operations_in_doubt_total`. Each one needs a person.
- [ ] `RUN_MAX_TOKENS` and `RUNS_MAX_ACTIVE_PER_TENANT` set.
- [ ] `koreai.audit` log lines shipped somewhere the server cannot change.
- [ ] Backups copied off the host, and a [restore](deployment.md#restoring) tried once.

## Known gaps

- **Prompt injection is reduced, not solved.** Data is quoted as data and actions need approval. An agent can still be misled in what it writes.
- **The Guardian matches patterns.** A secret in a format it does not know passes.
- **What people type is stored as they typed it.** An objective is checked for its length and for blocked patterns, and not for credentials: a key written in one reaches the model and the database. The reason of a decision and the note on an action in doubt are stored too. The reason is checked before a model sees it.
- **DNS rebinding** between the address check and the connection is not prevented. The domain allowlist is the main control.
- **PDF and image parsing** runs inside the backend process, with limits. The OCR process is separate and restricted, and it is not a gVisor sandbox.
- **Text OCR misses** reaches the model, and an instruction written in an image is not detected. Mandatory approval limits the consequences.
- **The Reviewer does not see images.**
- **Data at rest is not encrypted** by startIN. Use disk encryption.
- **Runs, audit events and usage** have no retention limit and cannot be deleted through the API.
- **Actions are sent at most once, not exactly once.** When a connection drops at the wrong moment, a person has to find out what happened. See [What is guaranteed](execution-recovery.md#what-is-guaranteed).
- **Requests are not rate limited**, sign-in attempts included. Work in progress is.
- **A copied session cookie** of the Control Center works for up to 12 hours, or until its key is revoked.
- **Slack users** are not linked to API keys or roles, so the rule that asks for a second person cannot tell that a key and a Slack account are the same one.
- **`/docs` and `/openapi.json`** need no key, in production too.
