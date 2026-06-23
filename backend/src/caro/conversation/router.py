"""
Conversation REST endpoints.

All endpoints require authentication (CurrentUser dependency sets RLS context).
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from caro.auth.dependencies import CurrentUser
from caro.conversation.schemas import ConversationOut, MessageOut
from caro.conversation.service import ConversationService
from caro.db.session import get_db_session

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


def _get_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> ConversationService:
    return ConversationService(db)


@router.post("", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    current_user: CurrentUser,
    svc: Annotated[ConversationService, Depends(_get_service)],
) -> Any:
    """Create a new empty conversation for the authenticated user."""
    conv = await svc.create_conversation(
        user_id=current_user.id,
        tenant_id=current_user.tenant_id,
    )
    return ConversationOut.model_validate(conv)


@router.get("", response_model=list[ConversationOut])
async def list_conversations(
    current_user: CurrentUser,
    svc: Annotated[ConversationService, Depends(_get_service)],
    limit: int = Query(default=20, ge=1, le=100),
) -> Any:
    """List the authenticated user's conversations (most recent first)."""
    convs = await svc.list_conversations(user_id=current_user.id, limit=limit)
    return [ConversationOut.model_validate(c) for c in convs]


@router.get("/main", response_model=ConversationOut)
async def get_or_create_main_conversation(
    current_user: CurrentUser,
    svc: Annotated[ConversationService, Depends(_get_service)],
) -> Any:
    """
    Return the user's most recent conversation, or create one if none exists.

    This is the entry point for the "single persistent conversation" UX paradigm —
    there is no 'New chat' button; the user always lands in their most recent context.

    IMPORTANT: This route MUST be registered before /{conversation_id} so that
    FastAPI does not try to parse "main" as a UUID (which would return 422).
    """
    convs = await svc.list_conversations(user_id=current_user.id, limit=1)
    if convs:
        return ConversationOut.model_validate(convs[0])
    # First visit — create the main conversation
    conv = await svc.create_conversation(
        user_id=current_user.id,
        tenant_id=current_user.tenant_id,
        title="Conversazione principale",
    )
    return ConversationOut.model_validate(conv)


@router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation(
    conversation_id: uuid.UUID,
    current_user: CurrentUser,
    svc: Annotated[ConversationService, Depends(_get_service)],
) -> Any:
    """Get a single conversation by ID."""
    conv = await svc.get_conversation(conversation_id)
    if conv is None or conv.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    return ConversationOut.model_validate(conv)


@router.delete("/{conversation_id}/messages", status_code=status.HTTP_200_OK)
async def clear_messages(
    conversation_id: uuid.UUID,
    current_user: CurrentUser,
    svc: Annotated[ConversationService, Depends(_get_service)],
) -> dict:
    """Delete all messages in a conversation (keep the conversation itself)."""
    conv = await svc.get_conversation(conversation_id)
    if conv is None or conv.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    deleted = await svc.clear_messages(conversation_id)
    return {"deleted": deleted}


@router.get("/{conversation_id}/messages", response_model=list[MessageOut])
async def get_messages(
    conversation_id: uuid.UUID,
    current_user: CurrentUser,
    svc: Annotated[ConversationService, Depends(_get_service)],
    limit: int = Query(default=20, ge=1, le=100),
    before_id: uuid.UUID | None = Query(default=None),
    after_id: uuid.UUID | None = Query(default=None),
) -> Any:
    """
    Get messages for a conversation (paginated, chronological order).

    Pagination modes (mutually exclusive):
      before_id — messages older than the given message id (scroll-up history load)
      after_id  — messages newer than the given message id (proactive polling)
    """
    # Verify ownership
    conv = await svc.get_conversation(conversation_id)
    if conv is None or conv.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    if after_id is not None:
        msgs = await svc.get_messages_after(conversation_id, after_id=after_id, limit=limit)
    else:
        msgs = await svc.get_recent_messages(conversation_id, limit=limit, before_id=before_id)
    return [MessageOut.from_orm(m) for m in msgs]
