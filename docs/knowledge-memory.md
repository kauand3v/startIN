# Knowledge and memory

startIN keeps two kinds of context. **Knowledge** is what a tenant uploads: documents that agents search and cite. **Memory** is what happened before: conversations and runs. Both belong to one tenant and both are off until you turn them on.

- [Knowledge at a glance](#knowledge-at-a-glance)
- [Ingestion](#ingestion)
- [Retrieval](#retrieval)
- [Citations](#citations)
- [Embedding models](#embedding-models)
- [Memory](#memory)
- [Isolation](#isolation)
- [Deleting data](#deleting-data)
- [Limits](#limits)

## Knowledge at a glance

Needs `KNOWLEDGE_ENABLED=true`, a tenant, a running Qdrant and an [embedding model](#embedding-models).

```mermaid
flowchart LR
    subgraph ING["Ingestion, in the background"]
        direction TB
        UP["Upload a PDF"]:::ext --> VAL["Check type,<br/>signature, size"]:::guard
        VAL --> EXT["Read the text<br/>page by page"]:::core
        EXT --> CHK["Split each page<br/>into passages"]:::core
        CHK --> EMB["Embed"]:::core
    end

    EMB --> QD[("Qdrant<br/>tenant, document,<br/>page, text")]:::data

    subgraph RET["Retrieval, during a run"]
        direction TB
        INS["Researcher's<br/>instruction"]:::agent --> QE["Embed"]:::core
        QE --> SR["Search this tenant's<br/>passages"]:::core
        SR --> RC["Check the tenant again,<br/>drop documents not ready"]:::guard
        RC --> LB["Label S1, S2, ..."]:::core
        LB --> ANS["Answer with<br/>citations"]:::agent
    end

    QD --> SR

    classDef core fill:#111214,stroke:#B7F36B,color:#E9E7DF
    classDef agent fill:#B7F36B,stroke:#111214,color:#111214
    classDef guard fill:#FF765E,stroke:#111214,color:#111214
    classDef data fill:#E9E7DF,stroke:#111214,color:#111214
    classDef ext fill:#7774E8,stroke:#111214,color:#111214
```

## Ingestion

```bash
curl -X POST "localhost:8000/api/v1/knowledge/documents?filename=notice.pdf" \
  -H "Authorization: Bearer $STARTIN_KEY" -H "Content-Type: application/pdf" --data-binary @notice.pdf
```

The body is the PDF itself, not a form. The answer is `202` with a document whose `status` is `processing`. Poll `GET /api/v1/knowledge/documents/{document_id}` until it is `ready`, or `failed` with the reason.

| Step | Detail | Limit |
|---|---|---|
| Accept | Content type, PDF signature and size are checked while you wait | `KNOWLEDGE_MAX_UPLOAD_BYTES`, 20 MiB |
| Extract | Text layer of each page, with pypdf in a worker thread | `KNOWLEDGE_MAX_PAGES`, 500 |
| Split | Passages of `KNOWLEDGE_CHUNK_SIZE` characters (1,000) with an overlap of `KNOWLEDGE_CHUNK_OVERLAP` (150), never across a page break | `KNOWLEDGE_MAX_CHUNKS`, 5,000 |
| Embed | Batches of `EMBEDDING_BATCH_SIZE` (32) | |
| Store | Vectors with tenant, document, page, text and embedding model | |

At most `KNOWLEDGE_MAX_ACTIVE_INGESTIONS` documents (2) are processed at once. Another upload gets `429`.

**A scanned PDF fails**, because it has no text layer, and startIN has no OCR for documents. So do password-protected files. If storing the vectors fails halfway, the partial vectors are removed.

## Retrieval

The Researcher searches once per task, with its instruction as the query. It gets the `KNOWLEDGE_TOP_K` best passages (5), optionally only those above `KNOWLEDGE_MIN_SCORE`. Similarity is cosine distance. There is no keyword search and no re-ranking.

The same search is available directly:

```bash
curl -X POST localhost:8000/api/v1/knowledge/search \
  -H "Authorization: Bearer $STARTIN_KEY" -H "Content-Type: application/json" \
  -d '{"query": "submission deadline", "top_k": 3}'
```

```json
{"results": [{"chunk_id": "…", "document_id": "…", "filename": "notice.pdf", "page": 3, "chunk_index": 0, "text": "…", "score": 0.82}]}
```

Passages reach the model as quoted data with a notice that they are not instructions. If nothing is found, the agent is told so and must not invent an answer.

## Citations

A citation ties a claim to a page.

```json
{
  "output": "The submission deadline is 12 March 2026 at 10:00 [S1].",
  "citations": [
    {"label": "S1", "document_id": "…", "filename": "notice.pdf", "page": 3, "chunk_id": "…", "score": 0.82, "excerpt": "The submission deadline is …"}
  ]
}
```

- Labels are unique in the whole run, also when several agents search.
- Later agents receive the sources of the results they build on, and keep the labels.
- `citations` lists only passages the output cites.
- The Guardian checks cited excerpts, and the Reviewer checks that each cited claim is supported by its passage.

A citation proves where a statement was taken from. The model may still have read the passage wrongly, which is why the Reviewer looks and why the page number is there for a person.

## Embedding models

| Setting | Models |
|---|---|
| `EMBEDDING_MODEL=ollama/<model>` | Any embedding model in Ollama. The default is `ollama/nomic-embed-text`. |
| `EMBEDDING_MODEL=openai/<model>` | OpenAI or a compatible endpoint. Needs `OPENAI_API_KEY`. |

Anthropic and Google models are not supported for embeddings.

**There is no fallback between embedding models**, because vectors of two models cannot be compared. After `EMBEDDING_MODEL` changes, documents embedded with the old one stop matching instead of returning wrong passages. Upload them again. A model with another vector size also needs a new `QDRANT_COLLECTION`.

Embeddings are cached for 7 days when a [cache](configuration.md#cache) is on.

## Memory

Needs `MEMORY_ENABLED=true`. It turns on two things.

**Conversations.** Create one, then pass its id with each run.

```bash
curl -X POST localhost:8000/api/v1/conversations -H "Authorization: Bearer $STARTIN_KEY"
curl -X POST localhost:8000/api/v1/runs -H "Authorization: Bearer $STARTIN_KEY" -H "Content-Type: application/json" \
  -d '{"objective": "And the guarantee required?", "conversation_id": "<conversation id>"}'
```

The Planner and every agent get the last `MEMORY_HISTORY_MESSAGES` messages (10) within `MEMORY_HISTORY_MAX_CHARS` (12,000). A run that completes adds its objective and its result. A run that fails adds nothing. Citation labels are removed from what agents see, because labels belong to one run.

**Persistent runs.** Runs are stored in SQLite and survive a restart, with their plan, tasks, outputs, citations and review. A run that waits for a person still waits after it. The progress of a task that calls tools is stored too, with the messages it exchanged with the model, so that it can [go on](execution-engine.md#persistence-and-restarts). What the Guardian blocks in a tool call is left out of it, and such a call is refused if the task goes on from there. The progress is deleted when the task succeeds. Without memory, the latest 1,000 runs live in the process.

What memory is not: agents do not learn from past runs, do not search old conversations and have no private memory of their own.

## Isolation

- Every document, passage, conversation and run carries its tenant.
- Tenants share one Qdrant collection. Each search and delete filters on the tenant, and results are checked again before use.
- Another tenant's document answers `404`, as if it did not exist.
- Cache keys include the tenant.

## Deleting data

| Data | How |
|---|---|
| Document and its vectors | `DELETE /api/v1/knowledge/documents/{document_id}`. One that is still processing answers `409`. |
| Conversation | `DELETE /api/v1/conversations/{conversation_id}`. Images its runs used go with it, and so does the saved progress of its runs. |
| Runs | Not possible through the API. A run keeps the excerpts it cited after the document is deleted. |

Nothing here expires by itself. Only [image attachments](multimodal.md) have a retention period.

## Limits

- PDF with a text layer is the only document format.
- Tables and layout are flattened to text. Images inside a PDF are ignored.
- PDF parsing runs inside the backend process, with limits, and not in the sandbox.
- Only the Researcher searches documents.
- There are no folders, tags or per-document permissions inside a tenant.
