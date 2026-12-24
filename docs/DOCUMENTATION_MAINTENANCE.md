# Documentation maintenance policy

The documentation describes the repository as it is. This page says who updates what, when, and how to check it.

It applies to every change that affects behaviour, written by a person or by an agent.

- [The rule](#the-rule)
- [Say exactly what is true](#say-exactly-what-is-true)
- [Before a change is finished](#before-a-change-is-finished)
- [Which page belongs to which change](#which-page-belongs-to-which-change)
- [READMEs](#readmes)
- [Changelog](#changelog)
- [Roadmap](#roadmap)
- [Diagrams](#diagrams)
- [Screenshots, recordings and concepts](#screenshots-recordings-and-concepts)
- [Badges](#badges)
- [Validate](#validate)
- [Documentation update report](#documentation-update-report)

## The rule

> **Every significant change includes a documentation impact review.** The change is finished when the documentation matches it, in the same pull request.

If the review finds nothing to update, say so in the pull request, with the reason. "Docs later" is not an outcome.

Documentation changes follow the same permission rules as code. Nobody commits, pushes, merges or publishes them without being authorised to.

## Say exactly what is true

Use one of these five words when a reader could be in doubt:

| Status | Use it when |
|---|---|
| **Implemented** | The code is on `main` and does what the page says |
| **Tested** | Implemented, and automated tests or a recorded manual check cover it. Say which, and say when providers or services were simulated |
| **Partially implemented** | Part of it works. Name the part that does not |
| **Planned** | Not usable. It belongs in the [roadmap](roadmap.md) and nowhere else as a capability |
| **Unsupported** | It does not work, and nothing says that it will |

- **Never document planned work as completed.** Code on a branch, in a pull request or on someone's computer is *in progress*.
- **Never invent** an endpoint, a feature, a test result, a metric, an integration or a number. A number needs a command that produces it.
- **Copy examples from a real call.** Shorten them if needed. Do not write them from memory.
- **Name the limits** next to the feature, not on another page only.
- When the code and a page disagree, the code is right about what happens. Fix the page, or open an issue if the code is wrong.

## Before a change is finished

1. **List** the pages the change could affect, with the [table below](#which-page-belongs-to-which-change).
2. **Read** them. Search for the names you changed: `grep -rn "THE_NAME" --include="*.md" .`
3. **Update** the technical page.
4. **README.md**, when what the product can do has changed for its public.
5. **README.pt-BR.md**, in the same way.
6. **CHANGELOG.md**, under *Unreleased*.
7. **Roadmap**: move the item to its new status.
8. **Diagrams**, when a component, a flow or a state changed.
9. **API reference**, when a route, a field, a default or an error changed.
10. **Frontend page**, when the behaviour of the interface changed.
11. **Screenshots**, when the interface changed materially. **Recordings**, when an important interaction changed.
12. **Badges**, only when the fact behind one changed.
13. **[Validate](#validate)**, and write the [report](#documentation-update-report).

## Which page belongs to which change

| When this changes | Update |
|---|---|
| A route, field, permission or error (`backend/app/api/`) | [API reference](api-reference.md) |
| An environment variable or its default (`config.py`, Compose files) | [Configuration](configuration.md), `infrastructure/compose/*.env.example` |
| A feature flag or what it depends on | [Configuration](configuration.md#feature-switches), and the tree under *Feature-flag dependencies* in both READMEs |
| An agent, its prompt or its contract (`backend/app/agents/`) | [Agent system](agent-system.md) |
| Planning, dependencies, aggregation, review | [Orchestration](orchestration.md) |
| Limits, retries, cancel, resume, persistence of runs | [Execution engine](execution-engine.md) |
| Tools, grants, approvals, Guardian rules, roles, audit events | [Governance](governance.md) |
| Ingestion, search, citations, conversations | [Knowledge and memory](knowledge-memory.md) |
| A provider, routing, fallback, cache, prices | [Providers](providers.md), and the provider table in both READMEs |
| Audio, images, consent, screening | [Multimodal](multimodal.md) |
| Authentication, secrets, network checks, sandbox, a known gap | [Security](security.md). [SECURITY.md](../SECURITY.md) when the way to report changes |
| The Control Center (`frontend/`) | [Frontend](frontend.md), [`frontend/README.md`](../frontend/README.md), [Screenshots](screenshots.md), [Demonstrations](demonstrations.md) |
| Stacks, images, backup, restore, release (`infrastructure/`, `.github/workflows/`) | [Deployment](deployment.md), [`infrastructure/README.md`](../infrastructure/README.md) |
| A component, a store or a dependency between them | [Architecture](architecture.md) |
| A command somebody runs to install or start | [Getting started](getting-started.md), Quickstart in both READMEs, [CONTRIBUTING.md](../CONTRIBUTING.md) |
| Slack | [`integrations/slack/README.md`](../integrations/slack/README.md) |
| A new page | [Documentation index](README.md) |

The files `docs/ocr-benchmark.md`, `docs/multimodal-guardian-reviewer.md` and `docs/go-gateway-evaluation.md` are **records** of a measurement or a decision. Do not rewrite them. Add a dated note when something in them no longer holds.

`STARTIN_DOCUMENTATION_AUDIT.md` and `STARTIN_DOCUMENTATION_REPORT.md` describe one day of work, and are not updated either.

## READMEs

- `README.md` is a front page. It says what startIN is, shows it, and leads to the pages. Details belong in `docs/`.
- `README.pt-BR.md` says the same things. Same sections, same order, same commands, same capabilities, same limits. It is a translation of meaning, not of words.
- Keep these terms the same in Portuguese: *run*, *Guardian*, *Reviewer*, *Planner* and the other agent names, *Control Center*, *tenant*, *sandbox*, and everything in `code`.
- `backend/tests/test_docs.py` needs two things in `README.md`: the exact CI badge, and the tree under `### Feature-flag dependencies`.

## Changelog

[CHANGELOG.md](../CHANGELOG.md) keeps the official history.

- One line per change a user, operator or contributor would notice, under *Unreleased*, with a link to its pull request.
- Categories, in this order: **Added**, **Changed**, **Fixed**, **Security**, **Performance**, **Documentation**, **Removed**. Leave out the empty ones.
- Say what changed for the reader, not which file.
- A change that needs action goes to "Before you upgrade" as well.
- Write entries from the Git history, never from intentions. A performance entry needs a measurement.
- With a release, *Unreleased* becomes the version and its date, and a new *Unreleased* starts empty. The version is the one in the tag, `backend/pyproject.toml` and `frontend/package.json`.

## Roadmap

- **Completed** needs all three: it is on `main`, its tests pass in CI, and somebody checked how it behaves. Code that exists is not enough.
- **In progress** means somebody is working on it now. If nobody is, it goes back to **Planned**.
- **Blocked** names what it waits for and who can solve it.
- Milestones keep their acceptance criteria. Do not soften a criterion to call something done.
- Change the review date at the top when you have checked the whole page.

## Diagrams

Diagrams are Mermaid, inside the page, so they change in the same diff as the text. All use the same five classes:

```text
classDef core fill:#111214,stroke:#B7F36B,color:#E9E7DF     runtime
classDef agent fill:#B7F36B,stroke:#111214,color:#111214    agents
classDef guard fill:#FF765E,stroke:#111214,color:#111214    a control that can stop something
classDef data fill:#E9E7DF,stroke:#111214,color:#111214     data
classDef ext fill:#7774E8,stroke:#111214,color:#111214      systems outside startIN
```

Draw only what exists. Do not draw a planned component with a dashed line: leave it out.

## Screenshots, recordings and concepts

- A screenshot is a capture of the running application on a named commit, with its real backend. **Never make one by hand, edit its content or generate it.**
- Demo data is invented and says so. No real names, keys, addresses or documents.
- The pages [Screenshots](screenshots.md) and [Demonstrations](demonstrations.md) say how to capture again, and the [asset inventory](../assets/INVENTORY.md) records date and commit.
- A recording shows an interaction that works. Waiting may be played faster, and the page says so.
- A **concept** is a design that is not implemented. It carries the words "visual concept" in its caption and its text alternative, and never appears under "Screenshots". It is removed when the real screen exists.

## Badges

[Badges](badges.md) lists every badge, its source and how it is verified. A badge without a source is removed. Change one only when the fact behind it changes.

## Validate

Run these before you hand over the change. The first two need the [backend set up](../CONTRIBUTING.md#set-up).

| What | How | In CI |
|---|---|:-:|
| Links and anchors in every Markdown file, CI badge, flag tree, restore runbook | `cd backend && pytest tests/test_docs.py` | ✓ |
| Image paths and text alternatives, API reference against the schema, settings against the code, both READMEs against each other | `cd backend && python ../scripts/docs/check.py` | – |
| Mermaid | Open the page on GitHub, or paste the diagram into <https://mermaid.live> | – |
| Commands | Run the ones you changed, in a clean clone | Partly: CI starts both stacks |
| API examples | Call the endpoint and compare | – |
| Badges | The commands in [Badges](badges.md#how-the-values-were-verified) | CI badge address only |

## Documentation update report

End the work with this, in the pull request or in the hand-over:

```markdown
### Documentation update
- **Files updated:**
- **Images added:**
- **Animations added:**
- **Badges changed:**
- **Links validated:** which checks ran, and their result
- **Remaining documentation gaps:**
```

Write "none" where nothing applies, and name what you could not check.
