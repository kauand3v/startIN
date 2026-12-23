"""Images for models (Phase 7.2b): the processing notice and the image loader.

With ``IMAGE_INPUT_ENABLED``, a run may be given attachments of its tenant
(``POST /api/v1/runs`` with ``attachments``). Before that, the caller must
accept the image processing notice (``/api/v1/vision/notice`` and
``/consent``), which names every model the images may be sent to: those of
the agents that can see images (see :mod:`app.core.llm.capabilities`). It
also says who receives information derived from the images without being
given them: the Reviewer, whose models it names, and the later runs of the
conversation. A new model in any of those chains, or a new text, changes the
notice's version and requires a new acceptance.

:class:`AttachmentImages` reads a run's images from the attachment store
when the run starts (:class:`app.orchestration.images.ImageLoader`); their
bytes stay in memory for that run only. It also tells the orchestrator, when
the run starts and before each task, whether who started the run still
accepts the current notice: withdrawing consent
(``DELETE /api/v1/vision/consent``) stops a run in progress from sending its
images to any further task (a model request already sent cannot be recalled).

With ``IMAGE_SCREENING`` (on by default), the loader returns an image only
once its text was checked on this server and nothing was found
(:mod:`.screening`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.core.llm import ImageInput
from app.orchestration.images import (
    AttachmentUnavailableError,
    ImageScreeningError,
    RunAttachment,
)

from .attachments import AttachmentNotFoundError, AttachmentRecord, AttachmentService
from .config import MultimodalSettings
from .consent import ConsentRegistry, ProcessingNotice
from .errors import ImageRejectedError, MediaUnavailableError, ScreeningUnavailableError
from .formats import Modality
from .runtime import SYSTEM_ACTOR

logger = logging.getLogger(__name__)


class AttachmentImages:
    """Reads a run's images from :class:`~.attachments.AttachmentService`;
    ``consents`` and ``notice`` (the current image notice, ``None`` when no
    model sees images) say whether they may still be sent."""

    def __init__(
        self,
        service: AttachmentService,
        *,
        consents: ConsentRegistry,
        notice: Callable[[], ProcessingNotice | None],
    ):
        self.service = service
        self.consents = consents
        self.notice = notice

    def may_send(self, tenant_id: str, principal_id: str | None) -> bool:
        notice = self.notice()
        if notice is None or principal_id is None:
            return False
        try:
            return self.consents.has_accepted(
                tenant_id=tenant_id, principal_id=principal_id, notice=notice
            )
        except Exception:
            # Cannot tell: the images are not sent.
            logger.exception("image consent could not be checked")
            return False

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
            await self._require_screened(record, data, item.label)
        return images

    async def _require_screened(self, record: AttachmentRecord, data: bytes, label: str) -> None:
        """The last check before models are given the image: whatever happened
        when it was uploaded or the run submitted, its text was screened with
        the rules in use now, and nothing was found."""
        try:
            await self.service.require_screened(
                record, data=data, actor=SYSTEM_ACTOR, stage="run", label=f"attachment {label}"
            )
        except AttachmentNotFoundError:
            raise AttachmentUnavailableError(
                f"attachment {label} was deleted or has expired"
            ) from None
        except ImageRejectedError as exc:
            raise ImageScreeningError(exc.message) from None
        except ScreeningUnavailableError:
            raise ImageScreeningError(f"attachment {label} could not be screened") from None
        except MediaUnavailableError:
            raise ImageScreeningError(
                f"the screening of attachment {label} could not be recorded"
            ) from None


def _days(value: float) -> str:
    return f"{value:g} day" if value == 1 else f"{value:g} days"


def endpoint_host(url: str) -> str:
    """The host (and port, if any) of a provider's base URL, never its
    credentials or path: what the image notice names."""
    parts = urlsplit(url)
    host = parts.hostname or url
    return f"{host}:{parts.port}" if parts.port else host


def _reached_at(models: Sequence[str], endpoints: Mapping[str, str] | None) -> str:
    """The hosts that ``models`` are reached at, by provider; ``""`` when unknown."""
    providers = dict.fromkeys(ref.partition("/")[0] for ref in models)
    return ", ".join(f"{endpoints[p]} ({p})" for p in providers if endpoints and p in endpoints)


def _derived_text(
    reviewer_models: Sequence[str] | None, endpoints: Mapping[str, str] | None
) -> str:
    """Who receives information derived from the images, but not the images."""
    recipients = []
    if reviewer_models is not None:
        reviewer = "to the Reviewer, which reads each run's result and the labels of its images"
        if reviewer_models:
            hosts = _reached_at(reviewer_models, endpoints)
            reviewer += f" (with one of these models: {', '.join(reviewer_models)}"
            reviewer += f"; reached at {hosts})" if hosts else ")"
        recipients.append(reviewer)
    recipients.append(
        "if the run belongs to a conversation, to the models of its later runs, which are given "
        "the conversation's recent messages"
    )
    return (
        "Information derived from the images (descriptions of them, text read from them and "
        f"results based on them) is also sent, without the images, {'; and, '.join(recipients)}. "
        "Later runs may use any model this server is configured with when they start (to plan, "
        "carry out, review or search documents for them), including models not named here. "
        + (
            "Neither the Reviewer nor later runs automatically receive the original images."
            if reviewer_models is not None
            else "Later runs do not automatically receive the original images."
        )
    )


def image_notice(
    destinations: Sequence[str],
    settings: MultimodalSettings,
    endpoints: Mapping[str, str] | None = None,
    *,
    reviewer_models: Sequence[str] | None = None,
) -> ProcessingNotice | None:
    """The processing notice for images sent to models; ``None`` when no
    agent can see images (then no run can be given any). ``endpoints`` maps
    a provider to the host its requests go to (see :func:`endpoint_host`):
    the notice names those of the providers it lists, so pointing a provider
    at another endpoint changes the notice's version.

    The notice separates two groups. ``destinations`` receive the images
    themselves (and are the notice's ``providers``). The Reviewer
    (``reviewer_models``; ``None``: results are not reviewed) and the later
    runs of the conversation receive only information derived from them. The
    models of later runs are described, not listed: they are whatever is
    configured when those runs start."""
    if not destinations:
        return None
    models = ", ".join(destinations)
    hosts = _reached_at(destinations, endpoints)
    reached = f" They are reached at {hosts}." if hosts else ""
    screening = (
        "Before that, the text in each image is read on this server, by software that sends it "
        "to no provider, and an image in which credentials or patterns blocked by the operator "
        "are found is not sent. The text read for this check is not kept. The check can miss "
        "text: do not attach images that show passwords or keys. "
        if settings.image_screening != "off"
        else ""
    )
    text = (
        "Images you attach to a run are sent, with the run's prompts, to the AI model "
        f"providers that run its tasks, among these models: {models}.{reached} Only those "
        "models receive the images themselves. Text that appears in an image is read by "
        f"those models. {screening}{_derived_text(reviewer_models, endpoints)} "
        "This server keeps a "
        "sanitised copy "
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
