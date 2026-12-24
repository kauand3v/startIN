# startIN demonstrations

Recordings of the running application. A demonstration is only made when the
feature exists in the interface and works against the real backend.

**There are no recordings yet.** On `main` (`81bb73d`) the interface has the
backend health overview and a page with simulated data. None of the features
below can be used from it.

## Status

| Recording | Shows | Status |
| --- | --- | --- |
| `01-objective-submission` | An objective is written and sent | Pending: no screen on `main` |
| `02-agent-orchestration` | A plan with several agents | Pending: no screen on `main` |
| `03-agent-task-delegation` | Tasks passing from one agent to the next | Pending: no screen on `main` |
| `04-execution-monitoring` | A run followed until it ends | Pending: no screen on `main` |
| `05-human-approval` | A write action held, inspected and approved | Pending: no screen on `main` |
| `06-governance-workflow` | Approvals, permissions and audit log | Pending: no screen on `main` |
| `07-knowledge-retrieval` | A search in the documents, with page citations | Pending: no screen on `main` |
| `08-agent-inspection` | The details of an agent | Pending: no screen on `main` |
| `09-focus-mode` | Focus mode | Pending: does not exist on `main` |
| `10-immersive-mode` | Immersive mode | Pending: does not exist on `main` |

The backend already does the work behind recordings 01 to 07 (runs, plans,
approvals, audit log, document search). It is missing from the interface.

## Demo environment

Everything is real except the company. Aurora Coffee, its documents and its
back office are invented. The agents, the models, the document search, the
tool calls and the approvals are the ones startIN always uses.

You need Python 3.11 or later, [Ollama](https://ollama.com) and Docker.

1. Get the models and start the vector database:

   ```bash
   ollama pull qwen2.5:7b && ollama pull qwen2.5:3b && ollama pull nomic-embed-text
   docker run -d -p 127.0.0.1:6333:6333 qdrant/qdrant:v1.20.4
   ```

2. Install the backend, write the demo documents and start the demo back office:

   ```bash
   python -m venv .venv && . .venv/bin/activate
   pip install ./backend reportlab
   python scripts/visual-library/make_documents.py /tmp/startin-demo/docs
   python scripts/visual-library/demo_service.py &
   ```

3. Start the backend. The key is shown once; it stays in this terminal:

   ```bash
   set -a; . scripts/visual-library/demo.env; set +a
   cd backend
   python -m app.security keys create --tenant aurora-demo --name demo --role admin
   uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

4. In another terminal, load the documents and run the demo objectives. On a
   4-core CPU without a GPU this takes about 10 minutes:

   ```bash
   STARTIN_API_KEY=<the key> python scripts/visual-library/seed.py /tmp/startin-demo/docs
   ```

The models are small, so an answer can be weak or a review can reject it. The
library shows those results as they are.

## How recordings are made

[`recorder.mjs`](../scripts/visual-library/recorder.mjs) records the browser's own
frames at 1440 x 900 (2x) and writes MP4, WebM and, for short loops, GIF.

- The ring that follows the pointer is added by the recorder, because a
  headless browser draws no cursor. It is the only thing on screen that is not
  startIN.
- Waiting for a model is played faster, never cut. The real and the shown time
  are stated next to each recording.
- Each recording has a still image with the same name, for readers that do not
  play video.
