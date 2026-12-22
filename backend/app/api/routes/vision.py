"""Image processing notice and consent (Phase 7.2b, ``/api/v1/vision``).

Mounted only when ``IMAGE_INPUT_ENABLED`` is on. Before a run is given
images (``POST /api/v1/runs`` with ``attachments``), the caller reads the
notice, which names every model the images may be sent to and says who else
receives what is derived from them (the Reviewer, whose models it names, and
the conversation's later runs), and accepts that version; a run with images
is refused with ``428 consent_required`` otherwise. Consent is kept per key
and tenant, like the audio notice's; ``DELETE /api/v1/vision/consent``
withdraws it. A new model in any chain of the agents that see images or of
the Reviewer, or a new text, makes a new version.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import CurrentPrincipal, TenantId, authenticate, require
from app.api.routes.audio import ConsentRequest, ConsentResponse, NoticeResponse, get_multimodal
from app.multimodal import (
    ConsentRecord,
    MediaErrorBody,
    MediaUnavailableError,
    Modality,
    MultimodalRuntime,
    ProcessingNotice,
)
from app.multimodal.errors import NoticeOutdatedError
from app.security import Permission

router = APIRouter(prefix="/api/v1/vision", tags=["vision"], dependencies=[Depends(authenticate)])


def _errors(*statuses: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": MediaErrorBody} for code in statuses}


def _notice(runtime: MultimodalRuntime) -> ProcessingNotice:
    if runtime.image_notice is None:
        raise MediaUnavailableError(
            "no model of the agents can see images (see VISION_MODELS)", code="media_unavailable"
        )
    return runtime.image_notice


@router.get(
    "/notice",
    response_model=NoticeResponse,
    responses=_errors(503),
    dependencies=[Depends(require(Permission.ATTACHMENTS_READ))],
)
async def get_notice(
    principal: CurrentPrincipal,
    tenant_id: TenantId,
    runtime: MultimodalRuntime = Depends(get_multimodal),  # noqa: B008
) -> NoticeResponse:
    notice = _notice(runtime)
    return NoticeResponse(
        version=notice.version,
        modality=notice.modality.value,
        providers=list(notice.providers),
        region=notice.region,
        text=notice.text,
        accepted=runtime.consents.has_accepted(
            tenant_id=tenant_id, principal_id=principal.id, notice=notice
        ),
    )


@router.post(
    "/consent",
    response_model=ConsentResponse,
    responses=_errors(409, 503),
    dependencies=[Depends(require(Permission.RUNS_WRITE))],
)
async def accept_notice(
    body: ConsentRequest,
    principal: CurrentPrincipal,
    tenant_id: TenantId,
    runtime: MultimodalRuntime = Depends(get_multimodal),  # noqa: B008
) -> ConsentResponse:
    notice = _notice(runtime)
    if body.notice_version != notice.version:
        raise NoticeOutdatedError(
            "this is not the current processing notice: fetch it again and accept that version",
            notice_version=notice.version,
        )
    record: ConsentRecord = runtime.consents.accept(
        tenant_id=tenant_id, principal_id=principal.id, notice=notice
    )
    return ConsentResponse(notice_version=record.notice_version, accepted_at=record.accepted_at)


@router.delete(
    "/consent",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.RUNS_WRITE))],
)
async def withdraw_consent(
    principal: CurrentPrincipal,
    tenant_id: TenantId,
    runtime: MultimodalRuntime = Depends(get_multimodal),  # noqa: B008
) -> Response:
    runtime.consents.revoke(tenant_id=tenant_id, principal_id=principal.id, modality=Modality.IMAGE)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
