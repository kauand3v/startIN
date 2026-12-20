"""Images for models (Phase 7.2b): the processing notice and the image loader.

With ``IMAGE_INPUT_ENABLED``, a run may be given attachments of its tenant
(``POST /api/v1/runs`` with ``attachments``). Before that, the caller must
accept the image processing notice (``/api/v1/vision/notice`` and
``/consent``), which names every model the images may be sent to: those of
the agents that can see images (see :mod:`app.core.llm.capabilities`). A new
model in any of those chains, or a new text, changes the notice's version
and requires a new acceptance.

:class:`AttachmentImages` reads a run's images from the attachment store
when the run starts (:class:`app.orchestration.images.ImageLoader`); their
bytes stay in memory for that run only.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from pydantic import ValidationError

from app.core.llm import ImageInput
from app.orchestration.images import AttachmentUnavailableError, RunAttachment

from .attachments import AttachmentNotFoundError, AttachmentService
from .config import MultimodalSettings
from .consent import ProcessingNotice
from .errors import MediaUnavailableError
from .formats import Modality

logger = logging.getLogger(__name__)


class AttachmentImages:
    """Reads a run's images from :class:`~.attachments.AttachmentService`."""

    def __init__(self, service: AttachmentService):
        self.service = service

    async def load(self, tenant_id: str, attachments: Sequence[RunAttachment]) -> list[ImageInput]:
        images: list[ImageInput] = []
        for item in attachments:
            try:
                record, data = await self.service.read(tenant_id, item.id)
            except AttachmentNotFoundError:
                raise AttachmentUnavailableError(
                    f"attachment {item.label} was deleted or has expired"
                ) from None
            except MediaUnavailableError:
                raise AttachmentUnavailableError(
                    f"attachment {item.label} cannot be read: attachment storage is unavailable"
                ) from None
            try:
                images.append(
                    ImageInput(media_type=record.mime_type, sha256=record.sha256, data=data)
                )
            except ValidationError:
                # The file is not the image that was stored (its SHA-256 or
                # type differs): never send it.
                logger.error("attachment does not match its record attachment=%s", item.id)
                raise AttachmentUnavailableError(f"attachment {item.label} is damaged") from None
        return images


def _days(value: float) -> str:
    return f"{value:g} day" if value == 1 else f"{value:g} days"


def image_notice(
    destinations: Sequence[str], settings: MultimodalSettings
) -> ProcessingNotice | None:
    """The processing notice for images sent to models; ``None`` when no
    agent can see images (then no run can be given any)."""
    if not destinations:
        return None
    models = ", ".join(destinations)
    text = (
        "Images you attach to a run are sent, with the run's prompts, to the AI model "
        f"providers that run its tasks, among these models: {models}. Text that "
        "appears in an image is read by those models. This server keeps a sanitised copy "
        f"of each image (metadata removed, at most {settings.image_max_side} pixels on its "
        f"longest side) for {_days(settings.attachments_retention_days)}, or until you "
        "delete it or a conversation it was used in; a run's record keeps only a "
        "reference to it (label, type and size). A run's results, which may describe the "
        "images, are kept like the results of any other run. Deleting an image here does "
        "not delete anything a provider received: each provider's own data retention "
        "terms apply."
    )
    if settings.image_notice_extra:
        text = f"{text}\n\n{settings.image_notice_extra.strip()}"
    return ProcessingNotice(modality=Modality.IMAGE, providers=tuple(destinations), text=text)
