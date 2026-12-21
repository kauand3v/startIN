"""Images for models (Phase 7.2b) in the LLM layer: the message type, the
capability table, the four adapters and the router (vision-only chains,
cache keys by hash). Nothing here calls the network."""

import asyncio
import base64
import hashlib
import json

import httpx
import pytest
from pydantic import ValidationError

from app.core.cache import Cache, MemoryCache
from app.core.llm import (
    AllModelsFailedError,
    AnthropicProvider,
    ChatRequest,
    ChatResponse,
    GoogleProvider,
    ImageInput,
    ImagesWithheldError,
    LLMProvider,
    LLMSettings,
    Message,
    ModelLacksVisionError,
    ModelRef,
    ModelRouter,
    OllamaProvider,
    OpenAIProvider,
    ProviderRegistry,
    ProviderUnavailableError,
    VisionModels,
    image_gate,
)
from app.observability.tracing import Trace, use_trace

from .conftest import json_body, mock_client

PNG = b"\x89PNG\r\n\x1a\nSENTINEL-PIXELS-7c1e"
JPEG = b"\xff\xd8\xff\xe0SENTINEL-JPEG-41aa"
B64_PNG = base64.b64encode(PNG).decode()
B64_JPEG = base64.b64encode(JPEG).decode()


def png() -> ImageInput:
    return ImageInput.of(PNG, "image/png")


def jpeg() -> ImageInput:
    return ImageInput.of(JPEG, "image/jpeg")


def with_images(*images: ImageInput, text: str = "What is in A1 and A2?") -> ChatRequest:
    return ChatRequest(
        messages=[
            Message(role="system", content="Describe images."),
            Message(role="user", content=text, images=list(images)),
        ]
    )


# -- the message type -------------------------------------------------------


def test_an_image_is_identified_by_its_hash_and_its_bytes_never_dumped():
    image = png()
    assert image.sha256 == hashlib.sha256(PNG).hexdigest()
    message = Message(role="user", content="hi", images=[image])
    dumped = json.dumps(message.model_dump(mode="json"))
    assert image.sha256 in dumped
    assert B64_PNG not in dumped and "SENTINEL" not in dumped
    assert "SENTINEL" not in repr(message) and "SENTINEL" not in str(image)
    assert ChatRequest(messages=[message]).image_count == 1


def test_an_image_whose_hash_does_not_match_its_bytes_is_refused():
    with pytest.raises(ValidationError, match="sha256"):
        ImageInput(media_type="image/png", sha256=hashlib.sha256(b"other").hexdigest(), data=PNG)
    with pytest.raises(ValidationError):
        ImageInput(media_type="image/png", sha256="0" * 64, data=b"")
    with pytest.raises(ValidationError):
        ImageInput.of(PNG, "image/tiff")  # type: ignore[arg-type]


@pytest.mark.parametrize("role", ["system", "assistant", "tool"])
def test_only_user_messages_carry_images(role):
    with pytest.raises(ValidationError, match="only user messages"):
        Message(role=role, content="x", images=[png()])


def test_a_message_without_images_dumps_as_before():
    message = Message(role="user", content="hi")
    assert message.model_dump(mode="json") == {
        "role": "user",
        "content": "hi",
        "tool_calls": [],
        "tool_call_id": None,
        "name": None,
    }
    assert ChatRequest(messages=[message]).image_count == 0


# -- the capability table ---------------------------------------------------


@pytest.mark.parametrize(
    ("ref", "sees"),
    [
        ("openai/gpt-4o", True),
        ("openai/gpt-4o-mini", True),
        ("openai/gpt-4.1-nano", True),
        ("openai/gpt-5.2", True),
        ("openai/gpt-6-astra", True),
        ("openai/o3", True),
        ("openai/o4-mini", True),
        ("openai/o3-mini", False),
        ("openai/o1-mini", False),
        ("openai/gpt-3.5-turbo", False),
        ("openai/gpt-4o-audio-preview", False),
        ("openai/gpt-4o-mini-transcribe", False),
        ("openai/gpt-4o-search-preview", False),
        # Responses API only: the adapter calls Chat Completions.
        ("openai/o3-pro", False),
        ("openai/o3-pro-2025-06-10", False),
        ("openai/gpt-5-pro", False),
        ("openai/gpt-5-codex", False),
        ("openai/gpt-5-mini", True),
        ("anthropic/claude-sonnet-5-5", True),
        ("anthropic/claude-haiku-4-5-20251001", True),
        ("anthropic/claude-3-haiku-20240307", True),
        ("anthropic/claude-2.1", False),
        ("google/gemini-3.8-flash", True),
        ("google/models/gemini-2.5-pro", True),
        ("google/gemini-embedding-001", False),
        ("google/gemini-2.5-flash-preview-tts", False),
        ("ollama/llava", False),
        ("ollama/llama3.1", False),
        ("mock/anything", False),
    ],
)
def test_built_in_vision_table(ref, sees):
    assert VisionModels().supports(ModelRef.parse(ref)) is sees


def test_vision_models_adds_patterns():
    vision = VisionModels(["ollama/llava*", "OLLAMA/Gemma3*", "openai/my-tuned-*"])
    assert vision.supports(ModelRef.parse("ollama/llava:13b"))
    assert vision.supports(ModelRef.parse("ollama/gemma3:4b"))
    assert vision.supports(ModelRef.parse("openai/my-tuned-model"))
    assert not vision.supports(ModelRef.parse("ollama/llama3.1"))


@pytest.mark.parametrize("pattern", ["llava", "/llava", "ollama/", ""])
def test_a_malformed_vision_pattern_is_refused(pattern):
    with pytest.raises(ValueError, match="vision model pattern"):
        VisionModels([pattern])


def test_vision_models_setting():
    settings = LLMSettings.from_env({"VISION_MODELS": " ollama/llava* , ollama/gemma3* ,"})
    assert settings.vision_models == ["ollama/llava*", "ollama/gemma3*"]
    assert LLMSettings.from_env({}).vision_models == []
    with pytest.raises(ValidationError):
        LLMSettings.from_env({"VISION_MODELS": "llava"})


# -- the adapters -----------------------------------------------------------


def _capture(provider_class, answer, **kwargs):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json_body(request)
        return httpx.Response(200, json=answer)

    return seen, provider_class(client=mock_client(handler), **kwargs)


def test_openai_sends_images_as_data_urls_before_the_text():
    seen, provider = _capture(
        OpenAIProvider,
        {"choices": [{"message": {"content": "two images"}, "finish_reason": "stop"}]},
        api_key="sk",
    )
    asyncio.run(provider.chat(with_images(png(), jpeg()), "gpt-4o"))
    assert seen["body"]["messages"] == [
        {"role": "system", "content": "Describe images."},
        {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{B64_PNG}"}},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{B64_JPEG}"}},
                {"type": "text", "text": "What is in A1 and A2?"},
            ],
        },
    ]


def test_anthropic_sends_base64_image_blocks_before_the_text():
    seen, provider = _capture(
        AnthropicProvider,
        {"content": [{"type": "text", "text": "two"}], "stop_reason": "end_turn"},
        api_key="ak",
    )
    asyncio.run(provider.chat(with_images(png(), jpeg()), "claude-sonnet-5-5"))
    assert seen["body"]["system"] == "Describe images."
    assert seen["body"]["messages"] == [
        {
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png", "data": B64_PNG},
                },
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/jpeg", "data": B64_JPEG},
                },
                {"type": "text", "text": "What is in A1 and A2?"},
            ],
        }
    ]


def test_anthropic_sends_no_empty_text_block_with_images():
    seen, provider = _capture(
        AnthropicProvider,
        {"content": [{"type": "text", "text": "a cat"}], "stop_reason": "end_turn"},
        api_key="ak",
    )
    asyncio.run(provider.chat(with_images(png(), text=""), "claude-sonnet-5-5"))
    assert [block["type"] for block in seen["body"]["messages"][0]["content"]] == ["image"]


def test_google_sends_inline_data_parts_before_the_text():
    seen, provider = _capture(
        GoogleProvider,
        {"candidates": [{"content": {"parts": [{"text": "two"}]}, "finishReason": "STOP"}]},
        api_key="gk",
    )
    asyncio.run(provider.chat(with_images(png(), jpeg()), "gemini-3.8-flash"))
    assert seen["body"]["contents"] == [
        {
            "role": "user",
            "parts": [
                {"inlineData": {"mimeType": "image/png", "data": B64_PNG}},
                {"inlineData": {"mimeType": "image/jpeg", "data": B64_JPEG}},
                {"text": "What is in A1 and A2?"},
            ],
        }
    ]


def test_ollama_sends_images_in_the_message_list():
    seen, provider = _capture(OllamaProvider, {"message": {"content": "two"}})
    asyncio.run(provider.chat(with_images(png(), jpeg()), "llava"))
    assert seen["body"]["messages"][1] == {
        "role": "user",
        "content": "What is in A1 and A2?",
        "images": [B64_PNG, B64_JPEG],
    }


# -- the router -------------------------------------------------------------


class Recording(LLMProvider):
    def __init__(self, name: str):
        self.name = name
        self.calls: list[tuple[str, ChatRequest]] = []

    async def chat(self, request: ChatRequest, model: str) -> ChatResponse:
        self.calls.append((model, request))
        return ChatResponse(
            content=f"{model} saw {request.image_count}", provider=self.name, model=model
        )


def router(*refs, routes=None, cache=None, vision=None):
    providers = {ref.partition("/")[0] for ref in refs}
    for chain in (routes or {}).values():
        providers |= {ref.partition("/")[0] for ref in chain}
    registry = ProviderRegistry(Recording(name) for name in sorted(providers))
    return ModelRouter(
        registry, refs[0], refs[1:], routes=routes, cache=cache, vision=vision
    ), registry


def test_a_request_with_images_skips_models_that_cannot_see_them():
    r, registry = router("ollama/llama3.1", "openai/gpt-3.5-turbo", "openai/gpt-4o")
    trace = Trace("t")
    with use_trace(trace):
        response = asyncio.run(r.chat(with_images(png())))
    assert response.content == "gpt-4o saw 1"
    assert registry.get("ollama").calls == []
    assert [model for model, _ in registry.get("openai").calls] == ["gpt-4o"]
    (call,) = [s for s in trace.spans if s.name == "llm.chat"]
    assert call.attributes["images"] == 1


def test_a_text_request_still_uses_the_whole_chain_and_its_spans_are_unchanged():
    r, registry = router("ollama/llama3.1", "openai/gpt-4o")
    trace = Trace("t")
    with use_trace(trace):
        asyncio.run(r.chat(ChatRequest(messages=[Message(role="user", content="hi")])))
    assert [m for m, _ in registry.get("ollama").calls] == ["llama3.1"]
    (call,) = [s for s in trace.spans if s.name == "llm.chat"]
    assert "images" not in call.attributes


def test_no_model_with_vision_fails_before_any_call():
    r, registry = router("ollama/llama3.1", "openai/gpt-3.5-turbo")
    with pytest.raises(ModelLacksVisionError, match="ollama/llama3.1, openai/gpt-3.5-turbo"):
        asyncio.run(r.chat(with_images(png())))
    assert registry.get("ollama").calls == [] and registry.get("openai").calls == []


def test_vision_models_extends_the_chain_a_request_with_images_may_use():
    r, registry = router("ollama/llava", vision=VisionModels(["ollama/llava*"]))
    asyncio.run(r.chat(with_images(png())))
    assert [m for m, _ in registry.get("ollama").calls] == ["llava"]


def test_vision_chain_per_route():
    r, _ = router(
        "openai/gpt-4o",
        routes={"creative": ["ollama/llama3.1"], "analyst": ["ollama/llama3.1", "openai/gpt-5.2"]},
    )
    assert r.vision_chain(route="creative") == []
    assert [str(m) for m in r.vision_chain(route="analyst")] == ["openai/gpt-5.2"]
    assert [str(m) for m in r.for_route("planner").vision_chain()] == ["openai/gpt-4o"]
    # A pinned model takes the place of the chain's first model.
    assert [str(m) for m in r.for_route("x").vision_chain("anthropic/claude-opus-5-5")] == [
        "anthropic/claude-opus-5-5"
    ]


def test_the_cache_keys_images_by_hash_never_by_their_bytes():
    backend = MemoryCache()
    r, registry = router("openai/gpt-4o", cache=Cache(backend, "llm", 60))
    first = asyncio.run(r.chat(with_images(png())))
    again = asyncio.run(r.chat(with_images(png())))
    other = asyncio.run(r.chat(with_images(jpeg())))
    assert first.content == again.content == other.content == "gpt-4o saw 1"
    # The same image is answered from the cache; another image is not.
    assert len(registry.get("openai").calls) == 2
    stored = repr(list(backend._entries.items()))
    assert len(backend._entries) == 2
    assert B64_PNG not in stored and "SENTINEL" not in stored


def test_forgetting_a_request_without_a_model_that_sees_images_does_nothing():
    r, _ = router("ollama/llama3.1", cache=Cache(MemoryCache(), "llm", 60))
    asyncio.run(r.forget(with_images(png())))  # no error, nothing to drop


# -- the image gate ---------------------------------------------------------


def test_the_image_gate_is_asked_before_every_attempt_with_images():
    class Down(Recording):
        async def chat(self, request, model):
            self.calls.append((model, request))
            raise ProviderUnavailableError(self.name, "down")

    registry = ProviderRegistry([Down("ollama"), Recording("openai")])
    r = ModelRouter(
        registry,
        "ollama/llava",
        ["openai/gpt-4o"],
        vision=VisionModels(["ollama/llava"]),
    )
    answers = iter([True, False])  # consent withdrawn while the first model failed
    with image_gate(lambda: next(answers)), pytest.raises(ImagesWithheldError):
        asyncio.run(r.chat(with_images(png())))
    assert [m for m, _ in registry.get("ollama").calls] == ["llava"]
    assert registry.get("openai").calls == []  # the fallback never got the image

    with image_gate(lambda: False):
        text = asyncio.run(r.chat(ChatRequest(messages=[Message(role="user", content="hi")])))
        assert text.content == "gpt-4o saw 0"  # text requests are not gated
    assert asyncio.run(r.chat(with_images(png()))).content == "gpt-4o saw 1"  # no gate set


def test_a_withheld_image_never_takes_a_half_open_probe():
    from app.core.llm.circuit import CircuitBreakers, CircuitState

    clock = {"now": 0.0}
    breakers = CircuitBreakers(1, 10, clock=lambda: clock["now"])

    class Flaky(Recording):
        fail = True

        async def chat(self, request, model):
            self.calls.append((model, request))
            if self.fail:
                raise ProviderUnavailableError(self.name, "down")
            return await super().chat(request, model)

    provider = Flaky("openai")
    r = ModelRouter(ProviderRegistry([provider]), "openai/gpt-4o", breakers=breakers)
    ref = ModelRef.parse("openai/gpt-4o")
    with pytest.raises(AllModelsFailedError):
        asyncio.run(r.chat(with_images(png())))
    assert breakers.state(ref) is CircuitState.OPEN
    clock["now"] = 11.0  # cooled down: the next call would be the probe
    with image_gate(lambda: False), pytest.raises(ImagesWithheldError):
        asyncio.run(r.chat(with_images(png())))
    provider.fail = False
    # The probe was not taken by the refused call: the next one goes out.
    assert asyncio.run(r.chat(with_images(png()))).content == "gpt-4o saw 1"
    assert breakers.state(ref) is CircuitState.CLOSED
