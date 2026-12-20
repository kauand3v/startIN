"""Text-only requests whose wire payloads are pinned byte for byte (Phase 7.2b).

``golden/<provider>-<case>.json`` holds the exact body each adapter sent for
these requests before images were added to the message type (generated with
the adapters of commit 6140fcf, ``main`` before Phase 7.2b). The test in
``test_golden.py`` sends the same requests through today's adapters and
compares the bytes, so a text-only request can never change by accident.

Only public types of the LLM layer are used here, so this module also runs
against the older code to regenerate the files (see the module's ``main``).
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable
from pathlib import Path

import httpx

from app.core.llm import (
    AnthropicProvider,
    ChatRequest,
    GoogleProvider,
    LLMProvider,
    Message,
    OllamaProvider,
    OpenAIProvider,
    ToolCall,
    ToolDefinition,
)

GOLDEN = Path(__file__).parent / "golden"

#: A minimal valid answer per provider, so that ``chat`` returns.
ANSWERS: dict[str, dict] = {
    "openai": {
        "model": "m",
        "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
    },
    "anthropic": {"model": "m", "content": [{"type": "text", "text": "ok"}], "stop_reason": "end"},
    "google": {"candidates": [{"content": {"parts": [{"text": "ok"}]}, "finishReason": "STOP"}]},
    "ollama": {"model": "m", "message": {"role": "assistant", "content": "ok"}},
}

MODELS = {
    "openai": "gpt-4o",
    "anthropic": "claude-sonnet-5-5",
    "google": "gemini-3.8-flash",
    "ollama": "llama3.1",
}


def providers(client: httpx.AsyncClient) -> dict[str, LLMProvider]:
    return {
        "openai": OpenAIProvider("sk-test", client=client),
        "anthropic": AnthropicProvider("ak-test", client=client),
        "google": GoogleProvider("gk-test", client=client),
        "ollama": OllamaProvider(client=client),
    }


def requests() -> dict[str, ChatRequest]:
    """Text-only requests covering every message kind the adapters translate."""
    lookup = ToolDefinition(
        name="crm_lookup",
        description="Find a customer by name.",
        parameters={
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    )
    calls = [
        ToolCall(
            id="call_1",
            name="crm_lookup",
            arguments={"name": "Ana"},
            signature="sig-1",
            issued_by="google",
        ),
        ToolCall(id="call_2", name="crm_lookup", arguments={}, invalid_arguments="{bad"),
    ]
    return {
        "simple": ChatRequest(
            messages=[
                Message(role="system", content="You are terse."),
                Message(role="user", content="Olá — quanto é 2+2? \u00e9 \U0001f600"),
            ],
            temperature=0.2,
            max_tokens=50,
        ),
        "tools": ChatRequest(
            messages=[
                Message(role="system", content="Use tools when needed."),
                Message(role="system", content="Second system part."),
                Message(role="user", content="Find Ana and Bo."),
                Message(role="assistant", content="Looking them up.", tool_calls=calls),
                Message(role="tool", content='{"id": 7}', tool_call_id="call_1", name="crm_lookup"),
                Message(
                    role="tool",
                    content="invalid arguments",
                    tool_call_id="call_2",
                    name="crm_lookup",
                ),
                Message(role="assistant", content="Ana is customer 7."),
                Message(role="user", content=""),
            ],
            tools=[lookup],
        ),
    }


def capture(provider: str, request: ChatRequest) -> bytes:
    """The exact body ``provider``'s adapter sends for ``request``."""
    seen: list[bytes] = []

    def handler(wire: httpx.Request) -> httpx.Response:
        seen.append(wire.content)
        return httpx.Response(200, json=ANSWERS[provider])

    async def send() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await providers(client)[provider].chat(request, MODELS[provider])

    asyncio.run(send())
    return seen[0]


def cases() -> list[tuple[str, str]]:
    return [(provider, case) for provider in MODELS for case in requests()]


def path(provider: str, case: str) -> Path:
    return GOLDEN / f"{provider}-{case}.json"


def main(write: Callable[[Path, bytes], None]) -> None:
    for provider, case in cases():
        write(path(provider, case), capture(provider, requests()[case]))


if __name__ == "__main__":  # python -m tests.llm.golden <output dir>
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else GOLDEN
    target.mkdir(parents=True, exist_ok=True)
    main(lambda file, body: (target / file.name).write_bytes(body))
