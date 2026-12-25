# startIN documentation

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/brand/startin-wordmark-dark.svg">
  <img src="../assets/brand/startin-wordmark-light.svg" alt="startIN" height="72">
</picture>

These pages describe `main`. The project is pre-alpha, and nothing here describes a release.

## Start here

| You want to | Read |
|---|---|
| Run it and see agents work | [Getting started](getting-started.md) |
| Understand how it is built | [Architecture](architecture.md) |
| Call it from your application | [API reference](api-reference.md) |
| Decide what agents may do | [Governance](governance.md) |
| Put it on a server | [Deployment](deployment.md) |
| Know what is missing | [Roadmap](roadmap.md) and [Known gaps](security.md#known-gaps) |

## How it works

| Page | Answers |
|---|---|
| [Architecture](architecture.md) | Which processes, packages and stores there are, and how a request travels through them |
| [Agent system](agent-system.md) | Who the agents are, what each receives and how they interact |
| [Orchestration](orchestration.md) | How an objective becomes a plan, tasks, a result and a verdict |
| [Execution engine](execution-engine.md) | Limits, failures, retries, waiting, cancel, resume and restarts |
| [Governance](governance.md) | Tools, grants, approvals, the Guardian, roles and the audit log |
| [Agent governance](agent-governance.md) | Who answers for each agent, what it may do and until when, and how to suspend it |
| [Execution, approvals and recovery](execution-recovery.md) | What happens to an action: when it may be sent again, how a run waits and goes on, and what is guaranteed |
| [Knowledge and memory](knowledge-memory.md) | Documents, search, citations, conversations and what is stored |
| [Model providers](providers.md) | Which providers, one route per agent, fallback and cost |
| [Multimodal](multimodal.md) | Audio transcription and images, with their consent and safeguards. Off by default |
| [Frontend](frontend.md) | The Control Center: pages, sign-in, limits and what was tested |

## Reference and operation

| Page | Answers |
|---|---|
| [API reference](api-reference.md) | Every endpoint, permission, response and error |
| [Configuration](configuration.md) | Every setting and its default |
| [Security](security.md) | Protections, keys, secrets, the sandbox and known gaps |
| [Deployment](deployment.md) | Production stack, secrets, backup, restore and release |
| [Slack setup](../integrations/slack/README.md) | The Slack app, step by step |
| [Backend](../backend/README.md), [Frontend](../frontend/README.md), [Infrastructure](../infrastructure/README.md) | Notes for people working in each folder |

## The project

| Page | Answers |
|---|---|
| [Changelog](../CHANGELOG.md) | What changed |
| [Roadmap](roadmap.md) | What is done, in progress, planned or blocked, and when a milestone counts as done |
| [Contributing](../CONTRIBUTING.md) | Set up, checks and what a change needs |
| [Security policy](../SECURITY.md) | How to report a vulnerability |
| [Screenshots](screenshots.md) and [demonstrations](demonstrations.md) | Ten screens and ten recordings of the running application, and how to make them again |
| [Documentation policy](DOCUMENTATION_MAINTENANCE.md) | Who updates what, and how to check it |
| [Badges](badges.md) | Where the value of every badge comes from |

## Records

Measurements and decisions, kept as they were written.

| Page | Subject |
|---|---|
| [OCR benchmark](ocr-benchmark.md) | Comparison of OCR engines for image screening |
| [Multimodal Guardian and Reviewer](multimodal-guardian-reviewer.md) | Design of the checks on images |
| [Go gateway evaluation](go-gateway-evaluation.md) | Why the Go prototype was not adopted |

Portuguese: [README.pt-BR.md](../README.pt-BR.md). The pages in this folder are in English.
