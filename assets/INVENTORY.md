# Asset inventory

Images and recordings of startIN. **Real** means a capture of the running
application with its real backend. The files listed here have no concepts and no
mockups.

## Code version

Everything below was captured on **2026-12-24** from startIN **0.1.0**:

- `main` at commit `81bb73d`,
- plus the Control Center of pull request
  [#29](https://github.com/kauand3v/startIN/pull/29), as in its first commit
  `32caa4c`.

That is before executions could wait for a person
([#30](https://github.com/kauand3v/startIN/pull/30)). So no image shows an
execution in the state *waiting*, and in the recordings an execution ends while
its approval is still open.

When a screen changes, capture its images again.

## Screenshots

`assets/screenshots/`. WebP, 2880 x 1800. How to take them again: [docs/screenshots.md](../docs/screenshots.md#take-the-screenshots-again).

| Image | Screen | Captured | Version | Real or concept | WebP |
| --- | --- | --- | --- | --- | --- |
| `01-command-center` | Command Center, `/` | 2026-12-24 | [above](#code-version) | Real | 255 KB |
| `02-orchestration` | Orchestration, `/orchestration` | 2026-12-24 | [above](#code-version) | Real | 131 KB |
| `03-agents` | Agents, `/agents` | 2026-12-24 | [above](#code-version) | Real | 163 KB |
| `04-executions` | Executions, `/executions` | 2026-12-24 | [above](#code-version) | Real | 183 KB |
| `05-governance` | Governance: audit log, `/governance?tab=audit` | 2026-12-24 | [above](#code-version) | Real | 147 KB |
| `06-approvals` | Governance: one approval, `/governance` | 2026-12-24 | [above](#code-version) | Real | 143 KB |
| `07-knowledge` | Knowledge: search, `/knowledge?tab=search` | 2026-12-24 | [above](#code-version) | Real | 169 KB |
| `08-memory` | Knowledge: memory, `/knowledge?tab=memory` | 2026-12-24 | [above](#code-version) | Real | 96 KB |
| `09-providers` | Integrations: model providers, `/integrations` | 2026-12-24 | [above](#code-version) | Real | 111 KB |
| `10-system-health` | System, `/system` | 2026-12-24 | [above](#code-version) | Real | 132 KB |

## Recordings

`assets/animations/`, 1440 x 900 (GIF: 960 x 600). The still image is a WebP
with the same name. How to record them again:
[docs/demonstrations.md](../docs/demonstrations.md#record-them-again).

| Recording | Screen | Recorded | Version | Real or concept | Length | MP4 | GIF |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `01-objective-submission` | Command Center | 2026-12-24 | [above](#code-version) | Real | 24 s | 865 KB | 1.6 MB |
| `02-agent-orchestration` | Orchestration | 2026-12-24 | [above](#code-version) | Real | 22 s | 597 KB | none |
| `03-agent-task-delegation` | Command Center | 2026-12-24 | [above](#code-version) | Real | 22 s | 1.1 MB | none |
| `04-execution-monitoring` | One execution, `/executions/<id>` | 2026-12-24 | [above](#code-version) | Real | 25 s | 533 KB | none |
| `05-human-approval` | Command Center | 2026-12-24 | [above](#code-version) | Real | 13 s | 605 KB | 1.3 MB |
| `06-governance-workflow` | Governance | 2026-12-24 | [above](#code-version) | Real | 19 s | 633 KB | none |
| `07-knowledge-retrieval` | Knowledge: search | 2026-12-24 | [above](#code-version) | Real | 12 s | 314 KB | 676 KB |
| `08-agent-inspection` | Command Center and `/agents/researcher` | 2026-12-24 | [above](#code-version) | Real | 12 s | 450 KB | 885 KB |
| `09-focus-mode` | Command Center, Focus mode | 2026-12-24 | [above](#code-version) | Real | 11 s | 412 KB | 1.7 MB |
| `10-immersive-mode` | Command Center, Immersive mode | 2026-12-24 | [above](#code-version) | Real | 14 s | 665 KB | 1.5 MB |

Two things in the recordings are not startIN itself, and both are stated where
they are shown: the ring that follows the pointer, and the faster playback
while the model works or the first 3D scene is drawn.

The page was drawn at 1x for recordings 08, 09 and 10 and at 2x for the others.
The files are 1440 x 900 either way. Every still image is 2880 x 1800.

While 02 was being prepared, its page logged one React hydration message
(error 418). The ring of the recorder caused it, not startIN. The recorder is
fixed since, and 90 of 90 page loads were clean after that.

## Rules

- PNG originals and WebM copies stay out of Git, because they would add about
  13 MB to its history. The scripts write them again.
- A new image needs a row here, with its date and commit.
- Never add an image of a screen that does not exist. A design for the future
  belongs in `assets/brand/`, labelled as a concept.
