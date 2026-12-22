"""Whether the work in progress involves images (image run containment).

Text inside an image reaches a model without any check here reading it
first, and may be written to look like an instruction. So the runs it can
influence are held to a stricter approval rule
(:func:`~app.tools.registry.floor_requires_approval`):

- a run that was **given images** (``run_has_images``);
- a run whose conversation had **an earlier run with images**
  (``conversation_has_image_history``): it may carry text derived from them,
  even when it was given no image itself.

The orchestrator says which one applies, with :func:`use_image_provenance`
around the whole run, and the :class:`~app.tools.executor.ToolExecutor`
reads it with :func:`current_image_provenance` at each call. It never comes
from a request, a model, or the agent making the call. ``source`` is called
each time, so a run in progress is held to the rule from the moment another
run brings images into its conversation.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from pydantic import BaseModel, ConfigDict

logger = logging.getLogger(__name__)


class ImageProvenance(BaseModel):
    """How the current run relates to images. Holds no image, no text read
    from one, and no attachment id."""

    model_config = ConfigDict(frozen=True)

    #: The run itself was given images.
    run_has_images: bool = False
    #: An earlier run of the run's conversation was given images.
    conversation_has_image_history: bool = False
    #: Labels of the images the run itself was given (``A1``, ``A2``...).
    image_labels: tuple[str, ...] = ()

    @property
    def restricted(self) -> bool:
        """Whether the approval floor applies."""
        return self.run_has_images or self.conversation_has_image_history


#: No images involved: the approval policy applies alone.
TEXT_ONLY = ImageProvenance()

_source: ContextVar[Callable[[], ImageProvenance] | None] = ContextVar(
    "image_provenance", default=None
)


@contextmanager
def use_image_provenance(source: Callable[[], ImageProvenance]) -> Iterator[None]:
    """Within this block (and the asyncio tasks it starts), ``source`` says
    how the work relates to images."""
    token = _source.set(source)
    try:
        yield
    finally:
        _source.reset(token)


def current_image_provenance() -> ImageProvenance | None:
    """The provenance of the work in progress; :data:`TEXT_ONLY` outside a
    run. ``None`` when ``source`` failed, so nobody can tell: callers must
    then apply the stricter rule (:func:`involves_images` does)."""
    source = _source.get()
    if source is None:
        return TEXT_ONLY
    try:
        return source()
    except Exception:
        logger.exception("image provenance could not be read")
        return None


def involves_images(provenance: ImageProvenance | None) -> bool:
    """Whether the restrictions of runs with images apply, also when it is
    not known (``None``)."""
    return provenance is None or provenance.restricted
