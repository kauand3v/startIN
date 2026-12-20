"""Which models can see images (Phase 7.2b).

Capabilities are declared, not presumed: a model can be given images only
if this table, or ``VISION_MODELS``, says it accepts them. The router uses
it to keep only such models in the chain of a request that carries images
(a model without vision is never tried, and never silently given the text
alone), and the runs API refuses a run with images when no model of the
agents that would see them qualifies (``422 model_lacks_vision``).

The built-in table covers the hosted providers' model families that take
image input in their chat APIs (checked against the providers'
documentation in December 2026). Ollama models are not listed: whether one
sees images depends on what the operator installed, so they are declared
with ``VISION_MODELS``, e.g. ``ollama/llava*,ollama/gemma3*``.

Patterns use shell wildcards (``*``, ``?``) and are matched without regard
to case against the model name (Gemini's ``models/`` prefix removed).
"""

from __future__ import annotations

from collections.abc import Iterable
from fnmatch import fnmatchcase

from .types import ModelRef

#: Provider -> (model patterns with vision, patterns excluded from them).
BUILT_IN_VISION: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "openai": (
        (
            "gpt-4o*",
            "chatgpt-4o*",
            "gpt-4-turbo*",
            "gpt-4.1*",
            "gpt-5*",
            "gpt-6*",
            "o1",
            "o1-20*",
            "o3",
            "o3-20*",
            "o4-mini*",
        ),
        # Audio, speech, realtime and search variants take no images in Chat
        # Completions, and the pro and codex models are served by the
        # Responses API only, which the OpenAI adapter does not call.
        (
            "*-audio*",
            "*-realtime*",
            "*-transcribe*",
            "*-tts*",
            "*-search*",
            "*-pro*",
            "*-codex*",
        ),
    ),
    # Every Claude model since Claude 3 accepts images.
    "anthropic": (("claude-*",), ("claude-2*", "claude-instant*")),
    # "All Gemini model versions are multimodal" (Gemini API docs).
    "google": (("gemini-*",), ("*embedding*", "*-tts*")),
}


def _parse(pattern: str) -> tuple[str, str]:
    provider, sep, model = pattern.strip().partition("/")
    if not sep or not provider.strip() or not model.strip():
        raise ValueError(f"invalid vision model pattern {pattern!r}: expected '<provider>/<model>'")
    return provider.strip().lower(), model.strip().lower()


class VisionModels:
    """The built-in table plus the operator's ``VISION_MODELS`` patterns."""

    def __init__(self, extra: Iterable[str] = ()):
        self.extra = tuple(_parse(pattern) for pattern in extra)

    def supports(self, ref: ModelRef) -> bool:
        provider = ref.provider.lower()
        model = ref.model.lower().removeprefix("models/")
        if any(p == provider and fnmatchcase(model, m) for p, m in self.extra):
            return True
        included, excluded = BUILT_IN_VISION.get(provider, ((), ()))
        return any(fnmatchcase(model, m) for m in included) and not any(
            fnmatchcase(model, m) for m in excluded
        )
