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

- `tenants.json` (optional): the agents and tools each tenant may use, read
  when `TENANT_PERMISSIONS_PATH=/config/tenants.json`. Start from the example:

  ```bash
  cp backend/tenants.example.json infrastructure/compose/config/tenants.json
  ```

See "Tools and integrations" and "Tenant permissions" in `backend/README.md`
for the file formats.
