# startIN documentation report

What the documentation work of 23 and 24 December 2026 delivered, how it was checked and what is left. The state before it is in [STARTIN_DOCUMENTATION_AUDIT.md](STARTIN_DOCUMENTATION_AUDIT.md).

| | |
|---|---|
| **Baseline** | `main` at `81bb73d` |
| **State of this work** | Two local commits, made at the owner's request: `0c2d829` with `README.md` alone, and the next one with everything else. **Nothing was pushed** |
| **Application code changed** | None. Only documentation, images and three helper scripts |

## Decision the owner has to make

**Private vulnerability reports.** GitHub's private reporting is off. Turning it on takes one switch in the repository settings, under *Security*. [SECURITY.md](SECURITY.md) then needs a shorter text.

## Files updated

| File | What happened |
|---|---|
| `README.md` | Rewritten as a front page, from 1,652 lines to about 400. Its reference content moved to `docs/`, corrected |
| `README.pt-BR.md` | New. Same sections, commands, diagrams and limits as the English one |
| `CHANGELOG.md` | New. Built from the merged pull requests #5 to #27, all under *Unreleased* |
| `CONTRIBUTING.md`, `SECURITY.md` | New |
| `LICENSE` | New. MIT, copyright 2026 Kauan Oliveira |
| `docs/README.md` | New. Index |
| `docs/getting-started.md`, `docs/architecture.md`, `docs/agent-system.md`, `docs/orchestration.md`, `docs/execution-engine.md`, `docs/governance.md`, `docs/knowledge-memory.md`, `docs/providers.md`, `docs/api-reference.md`, `docs/frontend.md`, `docs/configuration.md`, `docs/security.md` | New |
| `docs/roadmap.md` | New. Five states, nine areas, acceptance criteria for five milestones |
| `docs/badges.md` | New. Register of badges |
| `docs/DOCUMENTATION_MAINTENANCE.md` | New. Maintenance policy |
| `docs/screenshots.md`, `docs/demonstrations.md`, `assets/INVENTORY.md`, `scripts/visual-library/` | New. Visual library, with the scripts that capture it |
| `backend/README.md` | Wrong statements corrected, as listed in the audit, and links to the new pages |
| `infrastructure/README.md` | Which flags the development stack passes, and how to pass the others |
| `scripts/docs/check.py` | New. Compares the documentation with the code |
| `scripts/brand/build.py` | New. Draws the brand files and badges |

Not changed, on purpose: `docs/deployment.md`, `docs/multimodal.md` and the three decision records, which are accurate, and `frontend/README.md`, which belongs to the interface work in progress.

## Images added

| Image | Kind |
|---|---|
| `assets/brand/startin-banner.svg` | Brand illustration at the top of the READMEs. Its light movement is decorative and stops with reduced motion |
| `assets/brand/startin-wordmark-dark.svg`, `startin-wordmark-light.svg`, `startin-mark.svg` | Brand |
| `assets/screenshots/10-system-health.png`, `.webp` | **Real capture** of `main` with its backend |
| `assets/brand/control-center-concept.webp` | **Visual concept**, labelled as not implemented, inside a closed section of the READMEs |

## Animations added

None. The interface on `main` has no interaction to record.

## Badges changed

| Badge | Change |
|---|---|
| CI | Kept. Drawn by GitHub |
| Status, Python, Next.js | Kept, and now drawn from files in the repository instead of `img.shields.io` |
| Documentation, security policy | Added |
| Version, FastAPI, Docker Compose | Removed. The version read like a release, and the other two repeated the technology table |

Licence, release, image, coverage, code quality and provider badges are deliberately absent. [Badges](docs/badges.md#badges-not-used-and-why) gives the reasons.

## Validation

| What | Result |
|---|---|
| Relative links and anchors, CI badge, flag tree, restore runbook (`tests/test_docs.py`) | Passed |
| Images and text alternatives, 40 API operations against the OpenAPI schema, 111 settings against the code, both READMEs against each other (`scripts/docs/check.py`) | Passed |
| Mermaid | All 19 diagrams rendered with Mermaid 11, in light and dark on the READMEs |
| READMEs on a phone | Rendered 390 pixels wide. The page does not scroll sideways |
| Commands of both READMEs | Every API call was run against a real backend, Qdrant and a small PDF, with a **simulated** model and business application. All succeeded, including the citation and the approved write |
| Settings of the Quickstart | Run on a copy. The Compose file accepts the result |
| Running without Docker, creating a key, building the Control Center | Run. All succeeded |
| Test suites, on the same code | Backend 1,741 passed, frontend 26 passed |
| Links to GitHub | Pull requests, issue, workflow and settings checked through the API |
| Badges | The CI badge loads and reads *CI - passing*. The other five are files in the repository, and their targets exist |

These results are of three kinds, and the READMEs now [keep them apart](README.md#what-has-been-tested-and-how):

- **With a simulated model:** the test suites and the API calls of the READMEs.
- **On real Docker stacks, in CI:** start-up, health, keys, roles, backup and restore. No agent runs there and no model is called.
- **Not tested:** an agent run in a Docker stack with a real model, which is the path of the Quickstart. Live model providers, Slack, speech to text, and the gVisor sandbox on a host.

The Docker stacks were not started in this environment. The network of this environment blocks the sites of Ollama, Mermaid Live and Google Fonts, so those three links were not opened. The READMEs were rendered with GitHub's stylesheet, not by GitHub itself.

## What a reader should know now

These were missing or wrong before, and matter when using the product:

- **Resuming a run can repeat an action** that had already been sent to another system.
- **An approved action is sent at most once, and that is not exactly once.** If the call is interrupted, the action may have happened. startIN marks it as failed and does not send it again. The READMEs and [Governance](docs/governance.md#approvals-and-the-run) used to say that it runs once.
- **A `.env` file next to the backend is read only in part.** The model and the provider keys in it are ignored without a message, unless Uvicorn gets `--env-file .env`.
- **Approving an action does not continue the run** that asked for it.
- **`MAX_PARALLEL_AGENTS` is shared by all runs** in the process, and not per run.

## Licence and ownership

Checked on 24 December 2026, over the 111 commits of all branches, before writing the `LICENSE` file.

| Checked | Found |
|---|---|
| Authors | 43 commits by the owner and 67 by Claude, working for the owner. One, the first import `56dff2b` of 3 July 2026, carries a placeholder name and e-mail, as Git tutorials show them, so the history does not say who wrote it. **The owner confirmed on 24 December 2026 that they wrote all of it** |
| What is left of that import | About 2,100 lines: 28 files in `prototypes/`, and parts of 18 files in `frontend/`, mostly the simulated dashboard. The backend was written later |
| Outside contributions | None. Every pull request and the only issue were opened by the owner's account. The repository is not a fork |
| Earlier statements | The README declared MIT from 3 July to 18 December 2026, first as "MIT License © 2026 KoreAI". No `LICENSE` file existed before this work. KoreAI is a former product name, not a person or a company |
| Copied code | No vendored code, font or notice of another project on `main`. Copies of four npm packages exist in old commits only, with their licences |
| Python and npm dependencies | Permissive: MIT, BSD, Apache-2.0, ISC and similar. Two Python packages and one npm development tool use MPL-2.0, and the browser data of `caniuse-lite` uses CC BY 4.0. They are installed, not copied into the repository, and do not prevent MIT |
| Optional OCR | The OpenCV package carries FFmpeg libraries under the LGPL. It matters when an image that contains them is distributed |
| Services and models | Redis 8 and Llama 3.1 are used, not included, and have licences of their own |
| Brand files | The letters are outlines of Hanken Grotesk, under the SIL Open Font License, which allows this use |
| Concept image | Supplied by the owner, who confirmed on 24 December 2026 that they may publish it |

This is a check of the evidence in the repository, not legal advice.

## Risks and inconsistencies

| What | Consequence | What settles it |
|---|---|---|
| Commit `0c2d829` holds `README.md` alone, so 28 of its links and images lead nowhere until the commit after it | Whoever checks out that single commit sees broken images | Push both commits together |
| The path of the Quickstart was never recorded with a real model in Docker | A first user may find a problem that no test shows | One run on a machine with Docker, written down |
| `KoreAI` is still the name in the interface, in the agents' prompts, in the image names and in the package metadata | Two names for one product. Another company sells an agent platform called Kore.ai | A decision on the rename before the first release |
| The governance and interface work are finished or in progress outside `main` | Both touch pages of this work. The READMEs describe `main` without them | [What to change then](#when-the-governance-work-is-merged) |
| `prototypes/` and `/dashboard` are still on `main` | Readers can take old code and simulated numbers for the product | Issue #2 and the new interface |
| Data has no retention limit, requests are not rate limited, `/docs` needs no key | Known limits of a pre-alpha version | [Security](docs/security.md#known-gaps) and [Roadmap](docs/roadmap.md) |

## Remaining documentation gaps

| Gap | Closes when |
|---|---|
| Hero screenshot and demonstrations. The only real screen is plain and still says KoreAI, so the banner leads the README | The new Control Center is on `main` |
| New Control Center, its routes and sign-in | The interface work is merged. Update [Frontend](docs/frontend.md), [Screenshots](docs/screenshots.md), the *Control Center* section of both READMEs and the API reference, and delete the concept image |
| Registry of governed agents, record of operations, runs that continue after an approval | The governance work is merged. [What to change then](#when-the-governance-work-is-merged) |
| The OpenAPI schema does not declare most error responses | A code change. The [API reference](docs/api-reference.md) lists them meanwhile |
| Pages under `docs/` exist in English only | Decision of the owner |
| `scripts/docs/check.py` does not run in CI | A change to `ci.yml`, which was out of scope |
| Two sets of brand colours: this work uses the palette given for the README, and the interface in progress uses slightly different values | The owner picks one |

## When the governance work is merged

It exists as a diff outside `main`, with its own pages `docs/agent-governance.md` and `docs/execution-recovery.md`. Merging it on top of this work was tried on a copy: only `README.md` and `backend/README.md` conflict. Keep this version of `README.md`. In `backend/README.md`, keep both sets of changes.

These sentences are true on `main` today and stop being true with that merge:

| Today | Where to change it |
|---|---|
| A run does not wait for an approval, and approving does not continue it | Both READMEs, [Governance](docs/governance.md#approvals-and-the-run), [Orchestration](docs/orchestration.md#status-of-runs-and-tasks) (new status `waiting`) |
| Resuming can repeat an action, and a crash loses the progress of a run | Both READMEs, [Execution engine](docs/execution-engine.md#resume), [Security](docs/security.md#known-gaps) |
| An approval cannot be revoked | [Governance](docs/governance.md#limits) |
| New agents need code | Both READMEs, [Agent system](docs/agent-system.md#limits). Check first what the registry allows |
| 40 operations, and the current settings | [API reference](docs/api-reference.md), [Configuration](docs/configuration.md). `scripts/docs/check.py` lists each one that is missing |
| Link to the two new pages, changelog, roadmap | [Index](docs/README.md), [CHANGELOG.md](CHANGELOG.md), [Roadmap](docs/roadmap.md) |

## Keep it true

[DOCUMENTATION_MAINTENANCE.md](docs/DOCUMENTATION_MAINTENANCE.md) says which page belongs to which change, how to check it and how to report it.
