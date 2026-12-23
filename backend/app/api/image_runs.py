"""Runs given images (Phase 7.2b): the checks of ``POST /api/v1/runs`` and
``POST /api/v1/runs/{id}/resume`` for a run with attachments.

A run may be given attachments only when all of these hold, checked in this
order (the error in brackets):

1. ``IMAGE_INPUT_ENABLED`` is on (``422``, before anything else, so the
   answer is the same whatever else the server has enabled);
2. the caller may read attachments, ``attachments:read`` (``403``);
3. the run has a tenant (``422``) that may use images (``403
   modality_not_allowed``);
4. at most ``IMAGE_INPUT_MAX_PER_RUN`` distinct attachments (``422
   too_many_attachments``), each a live attachment of that tenant (``404
   attachment_not_found``);
5. an agent the run may use can see images (``422 model_lacks_vision``);
6. the caller accepted the current image processing notice (``428
   consent_required``);
7. with ``IMAGE_SCREENING`` (on by default), the text in each image was
   checked with the rules in use now and nothing was found (``422
   image_rejected``). An image not checked yet (its upload could not, or the
   rules changed since) is checked here, as a media request (``429
   too_many_media_requests``); one that cannot be is refused (``503
   image_screening_unavailable``). The run checks again when it loads its
   images (:class:`app.multimodal.AttachmentImages`).

Once the run is created, and before it can start, its use of each
attachment is recorded (so deleting its conversation deletes them) and
audited (``attachment.used``), and its conversation is marked as one that
had images (so its later runs keep the restrictions of runs with images).
If either cannot be written, the run is failed without starting and the
request answers ``503 attachment_storage_unavailable``: a run is never given
images whose use was not recorded.
"""

from __future__ import annotations

import contextlib
import logging

from fastapi import HTTPException, Request, status

from app.api.deps import get_audit, require
from app.core.config import Settings
from app.multimodal import AttachmentService, ModalityNotAllowedError, MultimodalRuntime
from app.multimodal.errors import MediaRejectedError, MediaUnavailableError
from app.multimodal.formats import Modality
from app.orchestration import ImageInputError, Orchestrator, Run, RunAttachment
from app.security import Permission, Principal

logger = logging.getLogger(__name__)


def _runtime(
    request: Request, settings: Settings, orchestrator: Orchestrator
) -> tuple[MultimodalRuntime, AttachmentService]:
    runtime: MultimodalRuntime | None = getattr(request.app.state, "multimodal", None)
    service = runtime.attachments if runtime is not None else None
    if (
        not settings.image_input_enabled
        or runtime is None
        or service is None
        or orchestrator.images is None
    ):
        raise HTTPException(
            422,
            "runs cannot be given attachments: image input is not enabled (IMAGE_INPUT_ENABLED)",
        )
    return runtime, service


async def resolve_attachments(
    request: Request,
    ids: list[str],
    *,
    principal: Principal,
    tenant_id: str | None,
    agent: str | None,
    orchestrator: Orchestrator,
    settings: Settings,
) -> list[RunAttachment]:
    """The run's references to ``ids``, after the checks listed above."""
    runtime, service = _runtime(request, settings, orchestrator)
    require(Permission.ATTACHMENTS_READ)(request, principal)
    if tenant_id is None:
        raise HTTPException(422, "a run with attachments needs a tenant (X-Tenant-ID)")
    if not runtime.allows(tenant_id, Modality.IMAGE):
        raise ModalityNotAllowedError("this tenant may not use images")
    unique = list(dict.fromkeys(ids))
    limit = runtime.settings.image_input_max_per_run
    if len(unique) > limit:
        raise MediaRejectedError(
            f"a run may be given at most {limit} images, not {len(unique)}",
            code="too_many_attachments",
        )
    records = [service.get(tenant_id, attachment_id) for attachment_id in unique]
    attachments = [
        RunAttachment(
            label=f"A{number}",
            id=record.id,
            media_type=record.mime_type,
            width=record.width,
            height=record.height,
        )
        for number, record in enumerate(records, start=1)
    ]
    try:
        orchestrator.check_images(attachments, agent=agent, tenant_id=tenant_id)
    except ImageInputError as exc:
        raise MediaRejectedError(str(exc), code=exc.code) from None
    notice = runtime.image_notice
    if notice is None:  # no agent can see images: check_images refused already
        raise MediaRejectedError("no model can see images", code="model_lacks_vision")
    runtime.consents.require(tenant_id=tenant_id, principal_id=principal.id, notice=notice)
    for item, record in zip(attachments, records, strict=True):
        slot = (
            runtime.admitted(tenant_id, Modality.IMAGE)
            if service.needs_screening(record)
            else contextlib.nullcontext()
        )
        async with slot:
            await service.require_screened(
                record, actor=principal.id, stage="admission", label=f"image {item.label}"
            )
    return attachments


def record_use(request: Request, run: Run, *, principal: Principal) -> None:
    """Record and audit that ``run`` was given its attachments (called
    before the run can start: raises if the record cannot be written)."""
    if not run.attachments:
        return
    runtime: MultimodalRuntime | None = getattr(request.app.state, "multimodal", None)
    service = runtime.attachments if runtime is not None else None
    if service is None or run.tenant_id is None:  # resolve_attachments refused these
        raise MediaUnavailableError(
            "attachment storage is unavailable", code="attachment_storage_unavailable"
        )
    ids = [item.id for item in run.attachments]
    try:
        service.record_use(run.tenant_id, ids, run_id=run.id, conversation_id=run.conversation_id)
    except Exception:
        logger.exception("attachment use not recorded, the run is not started run_id=%s", run.id)
        raise MediaUnavailableError(
            "the run's use of its attachments could not be recorded, so it was not started: "
            "try again",
            code="attachment_storage_unavailable",
        ) from None
    details: dict[str, str | int] = {"attachments": ",".join(ids), "count": len(ids)}
    if run.resumed_from is not None:
        details["resumed_from"] = run.resumed_from
    get_audit(request).record(
        "attachment.used",
        actor=principal.id,
        tenant_id=run.tenant_id,
        target_type="run",
        target_id=run.id,
        details=details,
    )


def history_not_recorded() -> MediaUnavailableError:
    """The answer when a run's conversation could not be marked."""
    return MediaUnavailableError(
        "it could not be recorded that the run's conversation has images, so the run was not "
        "started: try again",
        code="attachment_storage_unavailable",
    )


def resume_conflict() -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT,
        "an image of this run was deleted or has expired: the run cannot be resumed",
    )
