"""Image screening: the text in an image is read on this server and checked
with the Guardian's rules before any model is given the image.

:class:`ImageScreener` decodes a sanitised image, has its text read
(:mod:`.ocr`, a local process: the image goes to no provider) and gives the
Guardian's output rules (credentials, blocked patterns; the rules themselves
are unchanged) the text as it was read, then a copy with the usual reading
mistakes undone (:mod:`.ocr_repair`). One finding blocks the image. There is
no override.

:class:`.attachments.AttachmentService` calls it when an image is uploaded,
and requires a result before a run may use the image: when the run is
submitted and again when it loads its images. An image that cannot be
screened is not used (:class:`.errors.ScreeningUnavailableError`). A result is kept
on the attachment's row (:class:`ImageScreening`) and holds for the engine
and the rules it was made with (its ``policy``): once either changes, the
image is screened again before its next use.

The text read in an image exists in memory only, while the image is checked.
It is never stored, logged, traced, audited or returned: a result says which
kinds of rules matched, never what they matched.

What this does not do: it reads text as OCR does. Text that is very small,
faint, rotated or handwritten can be missed, and what an image shows without
text is not looked at. Text telling a model what to do is not a finding: runs
with images stay restricted for that reason (:mod:`app.tools.provenance`).
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

from PIL import Image
from pydantic import BaseModel

from app.security.audit import AuditLog, AuditOutcome

from . import ocr_repair
from .errors import ScreeningUnavailableError
from .ocr import SCALES, WORKER, OcrEngine, OcrError

if TYPE_CHECKING:
    from app.agents.guardian import GuardianAgent

    from .config import MultimodalSettings

logger = logging.getLogger(__name__)

#: When an image was screened: at its upload, when a run was submitted (or
#: resumed) with it, or when a run loaded it.
Stage = Literal["upload", "admission", "run"]


class ImageScreening(BaseModel):
    """The result of screening one image. Holds no text of the image."""

    outcome: Literal["no_findings", "blocked"]
    #: The rules that matched (``secret_detected``, ``blocked_pattern``).
    rules: tuple[str, ...] = ()
    #: How many findings there were.
    count: int = 0
    #: The engine and the versions of its models.
    engine: str
    #: Identifies everything that decided the result (:attr:`ImageScreener.policy`).
    policy: str
    screened_at: datetime


class TextReader(Protocol):
    """Reads the text of images (:class:`.ocr.OcrEngine`)."""

    #: Versions of the engine and its models.
    name: str

    async def read(self, image: Image.Image) -> list[str]:
        """The text of an ``RGB`` image, one string per reading of it.
        Raises :class:`.ocr.OcrError`."""
        ...

    async def aclose(self) -> None: ...


class ImageScreener:
    def __init__(
        self, reader: TextReader, guardian: GuardianAgent, *, audit: AuditLog | None = None
    ):
        self.reader = reader
        self.guardian = guardian
        self._audit = audit
        #: A digest of the engine, how it is used, the repair of its reading
        #: and the Guardian's rules: a result made with another is not used.
        self.policy = _digest(
            reader.name.encode(),
            json.dumps(SCALES).encode(),
            WORKER.read_bytes(),
            Path(ocr_repair.__file__).read_bytes(),
            Path(__file__).read_bytes(),
            guardian.output_rules().encode(),
        )

    def is_current(self, screening: ImageScreening | None) -> bool:
        return screening is not None and screening.policy == self.policy

    async def screen(self, data: bytes) -> ImageScreening:
        """Screen a sanitised image. Raises
        :class:`.errors.ScreeningUnavailableError` when any part of it could
        not be read or checked."""
        try:
            texts: list[str] = []
            for image in await asyncio.to_thread(_renderings, data):
                texts += await self.reader.read(image)
            found = await asyncio.to_thread(self._findings, texts)
        except OcrError:  # logged by the reader
            raise ScreeningUnavailableError from None
        except Exception as exc:
            # The message of the error may quote the text: log its type only.
            logger.error("image could not be screened error=%s", type(exc).__name__)
            raise ScreeningUnavailableError from None
        return ImageScreening(
            outcome="blocked" if found else "no_findings",
            rules=tuple(sorted({rule for rule, _ in found})),
            count=len(found),
            engine=self.reader.name,
            policy=self.policy,
            screened_at=datetime.now(UTC),
        )

    def _findings(self, texts: Iterable[str]) -> set[tuple[str, str]]:
        """The distinct findings in ``texts``, as read and repaired."""
        return {
            (finding.rule, finding.detail)
            for text in dict.fromkeys(texts)
            for version in (text, ocr_repair.repair(text))
            for finding in self.guardian.check_output(version)
        }

    def audit(
        self,
        screening: ImageScreening | None,
        tenant_id: str,
        attachment_id: str,
        *,
        actor: str,
        stage: Stage,
    ) -> None:
        """Audit a screening, or that it could not be done (``None``)."""
        if self._audit is None:
            return
        details: dict[str, object] = {"stage": stage, "outcome": "unavailable"}
        outcome = AuditOutcome.FAILURE
        if screening is not None:
            details["outcome"] = screening.outcome
            details["count"] = screening.count
            outcome = AuditOutcome.SUCCESS
            if screening.outcome == "blocked":
                details["rules"] = ",".join(screening.rules)
                outcome = AuditOutcome.DENIED
        self._audit.record(
            "attachment.screened",
            actor=actor,
            tenant_id=tenant_id,
            target_type="attachment",
            target_id=attachment_id,
            outcome=outcome,
            details=details,
        )

    async def aclose(self) -> None:
        await self.reader.aclose()


def build_image_screener(
    settings: MultimodalSettings,
    guardian: GuardianAgent,
    *,
    audit: AuditLog | None = None,
    production: bool,
) -> ImageScreener | None:
    """The screener of ``IMAGE_SCREENING=ocr``, its engine started and
    checked; ``None`` for ``off``. Raises ``ValueError``, which stops startup,
    when the engine does not work, and in production when images would not be
    screened for credentials."""
    unscreened = None
    if settings.image_screening == "off":
        unscreened = "IMAGE_SCREENING=off: images are given to models without being screened"
    elif not guardian.policy.detect_secrets:
        unscreened = "GUARDIAN_DETECT_SECRETS=false: images are not screened for credentials"
    if unscreened and production:
        raise ValueError(f"{unscreened}. Not allowed with IMAGE_INPUT_ENABLED in production")
    if unscreened:
        logger.warning("%s (allowed outside production only)", unscreened)
    if settings.image_screening == "off":
        return None
    engine = OcrEngine(
        timeout_seconds=settings.image_screening_timeout_seconds,
        memory_mb=settings.image_screening_memory_mb,
    )
    try:
        engine.start()
    except OcrError as exc:
        raise ValueError(
            f"IMAGE_INPUT_ENABLED needs the image screening, which does not work: {exc}. "
            "Install the backend with its ocr extra (pip install '.[ocr]'). Outside "
            "production, IMAGE_SCREENING=off runs without it"
        ) from None
    logger.info("image screening ready engine=%r", engine.name)
    return ImageScreener(engine, guardian, audit=audit)


def _digest(*parts: bytes) -> str:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(hashlib.sha256(part).digest())
    return digest.hexdigest()


def _renderings(data: bytes) -> list[Image.Image]:
    """What a model may see of the image. Where pixels are transparent that
    depends on what the provider puts behind them, which is not known: such an
    image is read on white, on black and with its transparency ignored."""
    with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as opened:
        opened.load()
        if opened.mode != "RGBA":
            return [opened.convert("RGB")]
        image = opened.copy()
    opaque = image.convert("RGB")
    if image.getchannel("A").getextrema()[0] == 255:
        return [opaque]
    renderings = [opaque]
    for background in ("white", "black"):
        rendering = Image.new("RGB", image.size, background)
        rendering.paste(opaque, mask=image.getchannel("A"))
        renderings.append(rendering)
    return renderings
