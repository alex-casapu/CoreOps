"""Pydantic response schemas for conversation endpoints."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from caro.conversation.models import ContentType, MessageRole


class MessageOut(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    role: MessageRole
    content: str
    content_type: ContentType
    metadata: dict[str, Any] | None
    created_at: datetime

    model_config = {"from_attributes": True}

    @classmethod
    def from_orm(cls, obj: Any) -> "MessageOut":
        return cls(
            id=obj.id,
            conversation_id=obj.conversation_id,
            role=obj.role,
            content=obj.content,
            content_type=obj.content_type,
            metadata=obj.metadata_,
            created_at=obj.created_at,
        )


class ConversationOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    title: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
