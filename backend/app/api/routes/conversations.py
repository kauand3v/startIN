"""Conversation memory over HTTP.

Mounted when ``MEMORY_ENABLED=true``. Every request is authenticated and
acts for its tenant (the key's tenant, or ``X-Tenant-ID`` with the shared
key). Create a conversation, then start runs with its ``conversation_id``
(``POST /api/v1/runs``): each run receives the recent messages, and each
completed run adds its objective and result. Creating and deleting a
conversation are audited.

Deleting a conversation also deletes the image attachments its runs were
given (Phase 7.2b), each audited as ``attachment.deleted``. They are deleted
first: if that fails, the conversation is kept and the request answers
``503 attachment_storage_unavailable``, so deleting it again deletes both.
While ``ATTACHMENTS_ENABLED`` is off there is no attachment service: only
the conversation is deleted, and the next startup deletes its attachments
(:mod:`app.multimodal.reconciliation`).

The saved progress of its runs (:class:`app.agents.TaskCheckpoint`), which
quotes the conversation, goes with it, or once they finish. The runs
themselves are kept.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.api.deps import (
    CurrentPrincipal,
    TenantId,
    authenticate,
    get_audit,
    get_conversations,
    require,
)
from app.memory import Conversation, ConversationMessage, ConversationStore
from app.multimodal import MediaUnavailableError
from app.orchestration import Orchestrator
from app.security import AuditLog, Permission

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/conversations",
    tags=["conversations"],
    dependencies=[Depends(authenticate)],
)


class ConversationDetail(Conversation):
    messages: list[ConversationMessage]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=Conversation,
    dependencies=[Depends(require(Permission.CONVERSATIONS_WRITE))],
)
async def create_conversation(
    principal: CurrentPrincipal,
    tenant_id: TenantId,
    store: ConversationStore = Depends(get_conversations),  # noqa: B008
    audit: AuditLog = Depends(get_audit),  # noqa: B008
) -> Conversation:
    conversation = store.create(tenant_id)
    audit.record(
        "conversation.created",
        actor=principal.id,
        tenant_id=tenant_id,
        target_type="conversation",
        target_id=conversation.id,
    )
    return conversation


@router.get(
    "",
    response_model=list[Conversation],
    dependencies=[Depends(require(Permission.CONVERSATIONS_READ))],
)
async def list_conversations(
    tenant_id: TenantId,
    limit: int = Query(default=50, ge=1, le=200),
    store: ConversationStore = Depends(get_conversations),  # noqa: B008
) -> list[Conversation]:
    return store.list(tenant_id, limit=limit)


@router.get(
    "/{conversation_id}",
    response_model=ConversationDetail,
    dependencies=[Depends(require(Permission.CONVERSATIONS_READ))],
)
async def get_conversation(
    conversation_id: str,
    tenant_id: TenantId,
    limit: int = Query(default=100, ge=1, le=1000, description="Latest messages to return."),
    store: ConversationStore = Depends(get_conversations),  # noqa: B008
) -> ConversationDetail:
    conversation = store.get(tenant_id, conversation_id)
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "conversation not found")
    messages = store.messages(tenant_id, conversation_id, limit=limit)
    return ConversationDetail(**conversation.model_dump(), messages=messages)


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.CONVERSATIONS_WRITE))],
)
async def delete_conversation(
    conversation_id: str,
    request: Request,
    principal: CurrentPrincipal,
    tenant_id: TenantId,
    store: ConversationStore = Depends(get_conversations),  # noqa: B008
    audit: AuditLog = Depends(get_audit),  # noqa: B008
) -> Response:
    if not store.exists(tenant_id, conversation_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "conversation not found")
    await _delete_attachments(request, audit, principal.id, tenant_id, conversation_id)
    if not store.delete(tenant_id, conversation_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "conversation not found")
    orchestrator: Orchestrator | None = getattr(request.app.state, "orchestrator", None)
    if orchestrator is not None:
        orchestrator.conversation_deleted(tenant_id, conversation_id)
    audit.record(
        "conversation.deleted",
        actor=principal.id,
        tenant_id=tenant_id,
        target_type="conversation",
        target_id=conversation_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _delete_attachments(
    request: Request, audit: AuditLog, actor: str, tenant_id: str, conversation_id: str
) -> None:
    """Delete the attachments the conversation's runs were given (Phase 7.2b),
    before the conversation itself: raises (503) if they cannot be."""
    runtime = getattr(request.app.state, "multimodal", None)
    service = runtime.attachments if runtime is not None else None
    if service is None:
        return

    def deleted(attachment_id: str) -> None:
        audit.record(
            "attachment.deleted",
            actor=actor,
            tenant_id=tenant_id,
            target_type="attachment",
            target_id=attachment_id,
            details={"reason": "conversation_deleted", "conversation_id": conversation_id},
        )

    try:
        await service.delete_for_conversation(tenant_id, conversation_id, on_deleted=deleted)
    except Exception:
        logger.exception("conversation attachments not deleted, the conversation is kept")
        raise MediaUnavailableError(
            "the conversation's attachments could not be deleted, so the conversation was "
            "kept: try again",
            code="attachment_storage_unavailable",
        ) from None
