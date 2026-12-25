# startIN demonstrations

Ten short recordings of the running application, each about one feature. Every
click, answer and approval in them happened in the interface, on the real
backend, with a real model. Nothing is a mockup or an animation of one.

| | |
| --- | --- |
| Recorded | 2026-12-24 |
| Code | 0.1.0 with the Control Center of pull request [#29](https://github.com/kauand3v/startIN/pull/29) ([which version exactly](../assets/INVENTORY.md#code-version)) |
| Model | Qwen 2.5 (7B plans and writes, 3B does the rest) through Ollama, on a CPU |
| Data | A fictional company, Aurora Coffee, with invented documents and stores |
| Size | 1440 x 900 |
| Files | [`assets/animations/`](../assets/animations): MP4 of every one, GIF of the short loops, and a still image. The scripts also write WebM, which is not kept in Git |

## Overview

| Recording | Shows | Length | Works in full |
| --- | --- | --- | --- |
| [01 Objective submission](#01-objective-submission) | An objective is written and sent | 24 s | Yes |
| [02 Agent orchestration](#02-agent-orchestration) | The plan of an execution, as a graph | 22 s | Yes |
| [03 Agent task delegation](#03-agent-task-delegation) | Work passing from one agent to the next | 22 s | Yes |
| [04 Execution monitoring](#04-execution-monitoring) | What each agent does, until the result | 25 s | Yes |
| [05 Human approval](#05-human-approval) | A held action is inspected and approved | 13 s | Yes, with one limit |
| [06 Governance workflow](#06-governance-workflow) | A denial, the permissions and the audit log | 19 s | Yes |
| [07 Knowledge retrieval](#07-knowledge-retrieval) | A question answered with passages and pages | 12 s | Yes |
| [08 Agent inspection](#08-agent-inspection) | What an agent does, uses and has done | 12 s | Yes |
| [09 Focus mode](#09-focus-mode) | The same execution, with only its tasks and result | 11 s | Yes |
| [10 Immersive mode](#10-immersive-mode) | The same execution, with only the agents | 14 s | Yes |

"Works in full" means that the feature does what the recording shows, against
the real backend, for anyone who runs this version of the code.

Recordings 01 to 04 follow **one** execution from four screens. This is its
objective:

> Researcher: find the Porto opening risks in our documents. Analyst: check which stock the Porto store is missing. Then creative: publish one short announcement about both to the store teams.

## 01 Objective submission

![Recording: an objective is typed in the Command Center and sent, and the planner starts](../assets/animations/01-objective-submission.gif)

[MP4](../assets/animations/01-objective-submission.mp4) · [still image](../assets/animations/01-objective-submission.webp)

- **What it shows:** the objective is typed in the bar at the bottom and sent. The planner starts, and the activity list and the execution details fill in.
- **Feature:** starting an execution from the Command Center.
- **Reproduce:** open `/`, write an objective, press **Execute**.
- **Needs:** a key with the member role or higher, `RUNS_API_ENABLED=true` and a model. Routes: `POST /api/v1/runs`, `GET /api/v1/runs/{id}`.

## 02 Agent orchestration

[![Recording: the graph of an execution grows from the planner to the researcher, the analyst, the creative and the reviewer. Click to play](../assets/animations/02-agent-orchestration.webp)](../assets/animations/02-agent-orchestration.mp4)

[MP4](../assets/animations/02-agent-orchestration.mp4) · [still image](../assets/animations/02-agent-orchestration.webp)

The agents worked for 13 min 18 s. That part is played 50 times faster.

- **What it shows:** the planner's result as a graph. Each task has its agent, its state and the tasks it waits for.
- **Feature:** Orchestration.
- **Reproduce:** start an objective that names several kinds of work, then open **Orchestration**.
- **Needs:** the same as 01. The graph is drawn from the `depends_on` field of the tasks in `GET /api/v1/runs/{id}`.

## 03 Agent task delegation

[![Recording: on the Command Center, each agent lights up when it receives work from the one before. Click to play](../assets/animations/03-agent-task-delegation.webp)](../assets/animations/03-agent-task-delegation.mp4)

[MP4](../assets/animations/03-agent-task-delegation.mp4) · [still image](../assets/animations/03-agent-task-delegation.webp)

The agents worked for 13 min 22 s. That part is played 45 times faster.

- **What it shows:** the same execution on the Command Center. An agent lights up when its task starts, and a line joins it to the agent that uses its result.
- **Feature:** the live stage of the Command Center.
- **Reproduce:** stay on `/` after pressing **Execute**, or open `/?run=<execution id>`.
- **Needs:** the same as 01.

## 04 Execution monitoring

[![Recording: the activity of an execution fills in, then its timeline and its result. Click to play](../assets/animations/04-execution-monitoring.webp)](../assets/animations/04-execution-monitoring.mp4)

[MP4](../assets/animations/04-execution-monitoring.mp4) · [still image](../assets/animations/04-execution-monitoring.webp)

The agents worked for 13 min 18 s. That part is played 57 times faster.

- **What it shows:** the activity of the execution as it happens, then the timeline with the time each task took, then the result.
- **Feature:** the page of one execution.
- **Reproduce:** open **Executions** and choose one.
- **Needs:** the same as 01. The tool calls in the list need `TOOLS_ENABLED=true`.

## 05 Human approval

![Recording: a person opens a held action, reads what the tool would receive and approves it](../assets/animations/05-human-approval.gif)

[MP4](../assets/animations/05-human-approval.mp4) · [still image](../assets/animations/05-human-approval.webp)

- **What it shows:** the creative agent asked to publish an announcement. The action was held. A person reads exactly what the tool would receive, approves it, and only then it runs.
- **Feature:** approvals.
- **Reproduce:** wait until an agent asks for an action that changes something, then press **Review and decide**.
- **Limit:** this was recorded before executions could wait. The one in the recording had already ended with the action pending. Today it would be waiting, and go on by itself [after the decision](governance.md#approvals-and-the-run).
- **Needs:** a key with the approver or admin role, `TOOLS_ENABLED=true` and a connector with a write operation. Routes: `GET /api/v1/approvals`, `POST /api/v1/approvals/{id}/approve`.

## 06 Governance workflow

[![Recording: an action is denied with a reason, then the permissions and the audit log are shown. Click to play](../assets/animations/06-governance-workflow.webp)](../assets/animations/06-governance-workflow.mp4)

[MP4](../assets/animations/06-governance-workflow.mp4) · [still image](../assets/animations/06-governance-workflow.webp)

- **What it shows:** a request is denied with a reason, then the permissions of each role and agent, then the audit log with the decision that was just made.
- **Feature:** Governance.
- **Reproduce:** open **Governance**, choose a request, press **Deny**, and look at the other two tabs.
- **Needs:** an admin key for the audit log. Routes: `POST /api/v1/approvals/{id}/reject`, `GET /api/v1/workspace`, `GET /api/v1/tools`, `GET /api/v1/audit`.

## 07 Knowledge retrieval

![Recording: a question to the documents returns passages with their document and page](../assets/animations/07-knowledge-retrieval.gif)

[MP4](../assets/animations/07-knowledge-retrieval.mp4) · [still image](../assets/animations/07-knowledge-retrieval.webp)

- **What it shows:** a question returns the passages that answer it, each with its document and page.
- **Feature:** document search, the same one the researcher uses.
- **Reproduce:** upload a PDF on **Knowledge**, open the **Search** tab and ask.
- **Needs:** `KNOWLEDGE_ENABLED=true`, Qdrant and an embedding model. Route: `POST /api/v1/knowledge/search`.

## 08 Agent inspection

![Recording: the researcher's task and result open beside the Command Center, then its profile](../assets/animations/08-agent-inspection.gif)

[MP4](../assets/animations/08-agent-inspection.mp4) · [still image](../assets/animations/08-agent-inspection.webp)

- **What it shows:** the researcher's part in the execution, then its profile, with its model, tools and past tasks.
- **Feature:** agent details.
- **Reproduce:** click an agent on the Command Center, then **Profile and history**.
- **Needs:** the same as 01. Route: `GET /api/v1/workspace`.

## 09 Focus mode

![Recording: the Command Center changes to Focus mode, with only the objective, the tasks and the result](../assets/animations/09-focus-mode.gif)

[MP4](../assets/animations/09-focus-mode.mp4) · [still image](../assets/animations/09-focus-mode.webp)

- **What it shows:** the switch from the full Command Center to a page with only the objective, its tasks, the actions that wait for a person and the result.
- **Feature:** Focus mode.
- **Reproduce:** press **Focus** at the top of the Command Center, or the keys `m` then `f`.
- **Needs:** nothing more than 01.

## 10 Immersive mode

![Recording: the Command Center changes to Immersive mode, with only the agents, and one of them is opened](../assets/animations/10-immersive-mode.gif)

[MP4](../assets/animations/10-immersive-mode.mp4) · [still image](../assets/animations/10-immersive-mode.webp)

- **What it shows:** the switch to a full view of the agents, and one of them opened from there.
- **Feature:** Immersive mode.
- **Reproduce:** press **Immersive** at the top of the Command Center, or the keys `m` then `i`. `Esc` closes the agent.
- **Needs:** nothing more than 01. The view is a 3D scene. The computer that recorded it has no graphics card and took 4.9 s to draw it for the first time; the recording plays that in 1 s.

## Demo environment

Everything is real except the company. Aurora Coffee, its documents and its
back office are invented. The agents, the document search, the tool calls and
the approvals are the ones startIN always uses.

You need Python 3.11 or later, Node 20.19 or later, [Ollama](https://ollama.com)
and Docker. Run every step from the top folder of the repository.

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

3. Create a key and start the backend. The key is shown once:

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

5. Build and start the interface, then open <http://127.0.0.1:3000> and sign in
   with the key:

   ```bash
   cd frontend
   npm ci && npm run build
   API_URL=http://127.0.0.1:8000 PORT=3000 npm start
   ```

The models are small. An answer can be weak, and the reviewer often says so.
The library shows those results as they are.

## Record them again

You also need `ffmpeg`, and Playwright with its Chromium. The first command
starts one execution and records 01 to 04 while it runs. It prints the id of
the execution, which the second command needs:

```bash
cd scripts/visual-library
export STARTIN_API_KEY=<the key>
node record-live.mjs /tmp/startin-demo/work
RUN=<execution id> node record.mjs /tmp/startin-demo/work                    # 05 to 10
RUN=<execution id> node record.mjs /tmp/startin-demo/work 09-focus-mode      # only one
```

- Each take of 05 approves one waiting action, and each take of 06 denies one.
  05 uses the soft opening announcement that `seed.py` prepares.
- When the model runs on the same computer without a GPU, keep some cores free
  for it, for example with `RECORDER_CORES=3` in front of the first command.
  Otherwise the recording slows the agents until they reach a time limit.
- On a computer without a graphics card, put `SCALE=1` in front of the second
  command for 08, 09 and 10. The 3D scene then moves smoothly. The still images
  come out at half the size.
- Both commands end with an error when a page logs a console error, a request
  fails or the text looks like a credential. For 05 to 10 nothing is written
  then. For 01 to 04 the files are written and the problems are listed, because
  the execution cannot be repeated. Watch every recording as well.

## How they are made

[`recorder.mjs`](../scripts/visual-library/recorder.mjs) records the browser's own
frames, and `ffmpeg` turns them into MP4, WebM and GIF.

- The ring that follows the pointer is added by the recorder, because a
  headless browser draws no cursor. It is the only thing on screen that is not
  startIN.
- Waiting for the model, or for the 3D scene in 10, is played faster, never
  cut. The clock of the interface shows the real time, and the real duration is
  stated above.
- Every recording has a still image with the same name, for places that do not
  play video.
