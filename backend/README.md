# startIN — Backend

> FastAPI application and Python core for **startIN** (formerly KoreAI).
> Pre-alpha, version 0.1.0. Phases 1–6 implemented and covered by tests.
> Phase 7 (multimodal) foundation in progress on a branch.

**Naming note:** the product name is **startIN** (lowercase `start`, uppercase `IN`).
The codebase keeps its original `koreai` identifiers — package `koreai-backend`,
service name `koreai-backend`, SQLite file `koreai.db`, Qdrant collection
`koreai_chunks`, API key prefix `kai_`, Prometheus prefix `koreai_`, Slack app
manifest `KoreAI`, and the GitHub repository `kauand3v/KoreAI`. None of these
are renamed by this document.

## At a glance

| | |
|---|---|
| **What it is** | A self-hostable orchestration and governance layer between an organisation's people, AI models, knowledge and business systems. Plans work, routes it to specialised agents, grounds answers in tenant documents, holds risky actions for human approval, records every step. |
| **Maturity** | Pre-alpha, version 0.1.0. Phases 1–6 implemented and covered by CI. No release tag yet. See **Roadmap** in the top-level `README.md`. |
| **Stack** | Python 3.11+ / FastAPI / Pydantic; SQLite (system of record), Qdrant (vectors), Redis (cache); Ollama, OpenAI, Anthropic, Gemini adapters; Slack; generic REST connectors; gVisor sandbox. |
| **Interfaces** | REST API (`/docs`), Slack (mentions + approval buttons), Control Center (`frontend/`, backend health only). |
| **Quality gates** | `pytest`, `ruff`, `mypy`, `eslint`, `tsc`, `vitest` on every PR; Compose stack smoke tests; SBOM + provenance on release images. |

## Table of contents

- [Run locally](#run-locally)
- [Test and lint](#test-and-lint)
- [Project layout](#project-layout)
- [Configuration](#configuration)
- [Model provider abstraction](#model-provider-abstraction-appcorellm)
- [Agent runtime](#agent-runtime-appagents-apporchestration)
- [Knowledge and memory](#knowledge-and-memory-appknowledge-appmemory)
- [Tools and integrations](#tools-and-integrations-apptools-appintegrations)
- [Security and observability](#security-and-observability-appsecurity-appobservability)
- [Enterprise infrastructure (Phase 6)](#enterprise-infrastructure-phase-6)
- [Multimodal foundation (Phase 7, off by default)](#multimodal-foundation-phase-7-off-by-default)
- [Health and readiness](#health-and-readiness)
- [Known limits](#known-limits)

## Run locally

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000
