# Backend configuration files

Mounted read-only at `/config` in the backend container.

- `tools.json`: the tools file read when `TOOLS_ENABLED=true` (connectors,
  per-agent permissions, approval overrides). Start from the example:

  ```bash
  cp backend/tools.example.json infrastructure/compose/config/tools.json
  ```

  It is not committed (`.gitignore`). It holds no secrets: connectors name the
  environment variable of their credentials, set in `../connectors.env`.
  Give each `GET` operation a `read_risk` (`low` or `sensitive`): without it,
  its calls wait for approval in runs that involve images.
  Declare `idempotency` only on operations whose service documents that it
  recognises a repeated key: it lets the backend send an action again when it
  cannot tell whether it happened (see
  [When an action is sent again](../../../docs/execution-recovery.md#when-an-action-is-sent-again)).

- `tenants.json` (optional): the agents and tools each tenant may use, read
  when `TENANT_PERMISSIONS_PATH=/config/tenants.json`. Start from the example:

  ```bash
  cp backend/tenants.example.json infrastructure/compose/config/tenants.json
  ```

- `agents.json` (optional): the agent registry (owner, version, environments,
  data scope, tool grants and expiry of each agent), read when
  `AGENT_REGISTRY_PATH=/config/agents.json`. Start from the example, which fits
  `tools.example.json`:

  ```bash
  cp backend/agents.example.json infrastructure/compose/config/agents.json
  ```

  With this file, an agent that is not in it cannot run. It is not committed and
  holds no secrets: a file with something that looks like a credential is refused.

The backend reads these files when it starts: restart it after a change.

See "Tools and integrations" and "Tenant permissions" in `backend/README.md`,
and `docs/agent-governance.md`, for the file formats.
