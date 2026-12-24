# Model providers

Which model providers startIN works with, how agents are routed to models, and what happens when a provider fails.

- [Supported providers](#supported-providers)
- [Configure a provider](#configure-a-provider)
- [Routes: one chain per agent](#routes-one-chain-per-agent)
- [Fallback](#fallback)
- [Circuit breakers](#circuit-breakers)
- [Answer cache](#answer-cache)
- [Images](#images)
- [Speech-to-text](#speech-to-text)
- [Tokens and cost](#tokens-and-cost)
- [Add a provider](#add-a-provider)
- [Limits](#limits)

## Supported providers

| | Ollama | OpenAI and compatible | Anthropic | Google Gemini |
|---|:-:|:-:|:-:|:-:|
| Prefix in a model name | `ollama/` | `openai/` | `anthropic/` | `google/` |
| Chat | ✓ | ✓ | ✓ | ✓ |
| Tool calling | ✓ | ✓ | ✓ | ✓ |
| Image input | Models you list | Recognised models | Recognised models | Recognised models |
| Embeddings | ✓ | ✓ | – | – |
| Speech-to-text | – | ✓ | – | – |
| Turned on by | `OLLAMA_BASE_URL`, always on | `OPENAI_API_KEY` | `ANTHROPIC_API_KEY` | `GOOGLE_API_KEY` |

> [!NOTE]
> **What was tested.** Every adapter has automated tests against simulated HTTP responses. No test in the repository calls a real provider, so a live account is not part of the evidence for this table. Try your model before you rely on it.

Each adapter calls the provider's HTTP API directly. There is no vendor SDK. `OPENAI_BASE_URL` points the OpenAI adapter at any compatible server.

## Configure a provider

A model is always written `<provider>/<model>`. Use the exact name your provider gives it.

**Local, with Ollama**

```bash
ollama pull llama3.1
export DEFAULT_MODEL=ollama/llama3.1
export OLLAMA_BASE_URL=http://localhost:11434
```

**Hosted**

```bash
export OPENAI_API_KEY=...            # or ANTHROPIC_API_KEY, GOOGLE_API_KEY
export DEFAULT_MODEL=openai/gpt-4o-mini
export FALLBACK_MODEL=ollama/llama3.1
```

`FALLBACK_MODEL` accepts several models separated by commas. Naming a model of a provider that has no key stops the backend at startup.

Keys can come from files: `OPENAI_API_KEY_FILE=/run/secrets/openai_api_key`. See [Secrets](security.md#secrets).

## Routes: one chain per agent

By default, every agent uses `DEFAULT_MODEL` and then `FALLBACK_MODEL`. `MODEL_ROUTES` gives an agent its own chain:

```bash
export MODEL_ROUTES='{
  "planner":  ["anthropic/<strong model>", "openai/<strong model>"],
  "creative": "openai/<fast model>",
  "reviewer": "google/<strong model>"
}'
```

Routes exist for `planner`, `researcher`, `analyst`, `developer`, `creative`, `browser` and `reviewer`. An agent without a route keeps the default chain. An unknown route or provider stops the backend at startup.

## Fallback

```mermaid
flowchart TD
    CALL["Request from the Planner,<br/>an agent or the Reviewer"]:::agent --> CHAIN["Chain of models<br/>route, or default and fallback"]:::core
    CHAIN --> CACHE{"Cached answer?"}:::data
    CACHE -- yes --> OUT(["Answer"])
    CACHE -- no --> NEXT["Next model"]:::core
    NEXT --> BRK{"Breaker open?"}:::guard
    BRK -- yes --> LEFT{"Another model?"}
    BRK -- no --> PROV["Provider"]:::ext
    PROV -- "usable answer" --> OUT
    PROV -- "network, timeout, 5xx, 429,<br/>rejected key, unusable answer" --> LEFT
    PROV -- "refusal or invalid request" --> ERR(["Error, no fallback"])
    LEFT -- yes --> NEXT
    LEFT -- no --> FAIL(["All models failed"])

    classDef core fill:#111214,stroke:#B7F36B,color:#E9E7DF
    classDef agent fill:#B7F36B,stroke:#111214,color:#111214
    classDef guard fill:#FF765E,stroke:#111214,color:#111214
    classDef data fill:#E9E7DF,stroke:#111214,color:#111214
    classDef ext fill:#7774E8,stroke:#111214,color:#111214
```

A problem with the **provider** moves on to the next model. A problem with the **request** does not: another provider is not asked for something one has refused.

A fallback can send the same content to a different company. If that matters, keep every chain inside one provider.

When the whole chain was unavailable, the task may be [retried](execution-engine.md#automatic-retries).

## Circuit breakers

Each model has one. After `LLM_CIRCUIT_FAILURES` failures in a row (5) the model is skipped for `LLM_CIRCUIT_COOLDOWN_SECONDS` (30). Then a single request tests it: success closes the breaker, failure opens it again. `LLM_CIRCUIT_FAILURES=0` turns breakers off. State is kept in the process and is lost on restart.

## Answer cache

Off by default. With `CACHE_BACKEND` set and `LLM_CACHE_TTL_SECONDS` above 0, a complete answer is reused for an identical request of the **same tenant**. A reused answer makes no call and records no usage.

Never cached: answers with tool calls, empty or truncated answers, answers the Guardian would block, invalid plans and invalid verdicts.

## Images

With [image input](multimodal.md) on, a run with images uses only models known to see them:

| Provider | Recognised |
|---|---|
| OpenAI | `gpt-4o*`, `chatgpt-4o*`, `gpt-4-turbo*`, `gpt-4.1*`, `gpt-5*`, `gpt-6*`, `o1`, `o3`, `o4-mini*`, minus known variants without vision |
| Anthropic | `claude-*`, except `claude-2*` and `claude-instant*` |
| Google | `gemini-*`, except embedding and speech models |
| Ollama | None until you list them: `VISION_MODELS=ollama/llava*` |

The list is a table in the code (`app/core/llm/capabilities.py`), not a question to the provider. Add models with `VISION_MODELS`.

## Speech-to-text

Only OpenAI and compatible endpoints. The adapter is written for `openai/gpt-transcribe`, `openai/whisper-1`, `openai/gpt-4o-transcribe` and `openai/gpt-4o-mini-transcribe`, set in `STT_MODEL` and `STT_FALLBACK_MODELS`. See [Multimodal](multimodal.md).

## Tokens and cost

Every model call is recorded with its tokens. Prices are yours to set, because they change and differ per contract. None are built in.

```bash
export LLM_PRICES='{"openai/gpt-4o-mini": {"input": 0.15, "output": 0.60}, "ollama/*": {"input": 0, "output": 0}}'
```

Prices are per million tokens. A call without a price is counted as `unpriced_calls` and never as free. Read the totals with `GET /api/v1/usage`, and per run in `cost`.

## Add a provider

1. Write a class in `app/core/llm/providers/` that implements `LLMProvider`: translate the neutral `ChatRequest`, and map failures to the error types in `errors.py`. Those types decide whether fallback happens.
2. Read its settings in `config.py` and register it there.
3. If its models can see images, extend `capabilities.py`.
4. Test it against simulated responses, as in `backend/tests/llm/`: tool calls, empty answers, timeouts, `429`, `5xx` and refusals.
5. Update this page, [Configuration](configuration.md) and the provider table in both READMEs.

A server that speaks the OpenAI API needs no code. Set `OPENAI_BASE_URL`.

## Limits

- No token streaming.
- Provider features outside chat, tools and images (reasoning controls, provider-side caching, batch) are not exposed.
- Anthropic answers are capped at `ANTHROPIC_MAX_TOKENS` (4,096), because its API requires a limit.
- One set of credentials per provider, shared by every tenant.
