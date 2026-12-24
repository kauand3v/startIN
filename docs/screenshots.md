# startIN screenshots

Every image here is a capture of the running application, connected to the
real backend. There are no mockups. A screen that does not exist yet is listed
as pending, without an image.

| | |
| --- | --- |
| Last capture | 2026-12-23 |
| Code | `main` at `81bb73d` (version 0.1.0) |
| Viewport | 1440 x 900, captured at 2x (images are 2880 x 1800) |
| Data | A fictional company, Aurora Coffee. Runs and answers come from real local models |
| Files | [`assets/screenshots/`](../assets/screenshots), described in the [asset inventory](../assets/INVENTORY.md) |

## Gallery

### System health

[![The Control Center overview reports the backend as healthy, with version, environment and latency](../assets/screenshots/10-system-health.webp)](../assets/screenshots/10-system-health.png)

The Control Center overview (`/`). It asks the backend for `GET /health` every
15 seconds. It reports the backend only: the database, the vector store and
the model providers are not shown on this page.

## Status of each screen

| Image | Screen | Status |
| --- | --- | --- |
| `01-command-center` | Command Center | Pending: not on `main` |
| `02-orchestration` | Orchestration | Pending: not on `main` |
| `03-agents` | Agents | Pending: not on `main` |
| `04-executions` | Executions | Pending: not on `main`. The API has it (`/api/v1/runs`) |
| `05-governance` | Governance | Pending: not on `main`. The API has the audit log (`/api/v1/audit`) |
| `06-approvals` | Approvals | Pending: not on `main`. The API has it (`/api/v1/approvals`) |
| `07-knowledge` | Knowledge | Pending: not on `main`. The API has it (`/api/v1/knowledge`) |
| `08-memory` | Memory | Pending: not on `main`. The API has conversations (`/api/v1/conversations`) |
| `09-providers` | Providers | Pending: not on `main` |
| `10-system-health` | System health | **Captured** |

The `/dashboard` page of `main` is not part of the library. Its numbers are
simulated in the browser, so an image of it would not show the product.

## Take the screenshots again

1. Start the demo environment as described in
   [demonstrations.md](demonstrations.md#demo-environment).
2. Build and start the Control Center, never the development server:

   ```bash
   cd frontend
   npm ci && npm run build
   API_URL=http://127.0.0.1:8000 npm start
   ```

3. Capture, with Node 20.11 or later, `ffmpeg`, and Playwright with its Chromium
   installed:

   ```bash
   BASE_URL=http://127.0.0.1:3000 node scripts/visual-library/capture.mjs
   ```

The script does not save an image when the page logs a console error, a request
fails, a development overlay or error page is showing, or the text looks like
a credential, an e-mail address or a private path. Look at every image as
well: a script cannot judge whether a screen is ready to be shown.
