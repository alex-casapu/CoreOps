"""
Conversation Service — all DB operations for conversations and messages.

All queries run within an RLS-scoped session (tenant_id must be set via
set_tenant_context before calling any method).
"""

import uuid
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from caro.conversation.models import ContentType, Conversation, Message, MessageRole

logger = structlog.get_logger(__name__)

_DEFAULT_TITLE_LENGTH = 60


class ConversationService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    # ── Conversations ──────────────────────────────────────────────────────────

    async def create_conversation(
        self,
        *,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
        title: str | None = None,
    ) -> Conversation:
        conv = Conversation(tenant_id=tenant_id, user_id=user_id, title=title)
        self._db.add(conv)
        await self._db.commit()
        await self._db.refresh(conv)
        logger.info("conversation.created", conversation_id=str(conv.id))
        return conv

    async def get_conversation(
        self,
        conversation_id: uuid.UUID,
    ) -> Conversation | None:
        result = await self._db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.deleted_at.is_(None),
            )
        )
        return result.scalar_one_or_none()

    async def list_conversations(
        self,
        user_id: uuid.UUID,
        limit: int = 20,
    ) -> list[Conversation]:
        result = await self._db.execute(
            select(Conversation)
            .where(
                Conversation.user_id == user_id,
                Conversation.deleted_at.is_(None),
            )
            .order_by(Conversation.updated_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    # ── Messages ───────────────────────────────────────────────────────────────

    async def append_message(
        self,
        conversation_id: uuid.UUID,
        role: MessageRole,
        content: str,
        *,
        content_type: ContentType = ContentType.text,
        metadata: dict[str, Any] | None = None,
    ) -> Message:
        msg = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            content_type=content_type,
            metadata_=metadata,
        )
        self._db.add(msg)

        # Auto-set conversation title from first user message
        if role == MessageRole.user:
            conv = await self.get_conversation(conversation_id)
            if conv and conv.title is None:
                conv.title = content[:_DEFAULT_TITLE_LENGTH]

        await self._db.commit()
        await self._db.refresh(msg)
        return msg

    async def clear_messages(
        self,
        conversation_id: uuid.UUID,
    ) -> int:
        """Delete all messages in a conversation. Returns the count deleted."""
        from sqlalchemy import delete

        result = await self._db.execute(
            delete(Message).where(Message.conversation_id == conversation_id)
        )
        await self._db.commit()
        deleted = result.rowcount or 0
        logger.info(
            "conversation.messages_cleared", conversation_id=str(conversation_id), count=deleted
        )
        return deleted

    async def get_recent_messages(
        self,
        conversation_id: uuid.UUID,
        limit: int = 20,
        before_id: uuid.UUID | None = None,
    ) -> list[Message]:
        query = select(Message).where(Message.conversation_id == conversation_id)

        if before_id is not None:
            # Cursor-based pagination: messages older than before_id
            anchor = await self._db.execute(
                select(Message.created_at).where(Message.id == before_id)
            )
            if anchor_ts := anchor.scalar_one_or_none():
                query = query.where(Message.created_at < anchor_ts)

        result = await self._db.execute(query.order_by(Message.created_at.desc()).limit(limit))
        # Return in chronological order
        return list(reversed(result.scalars().all()))

    async def get_messages_after(
        self,
        conversation_id: uuid.UUID,
        after_id: uuid.UUID,
        limit: int = 50,
    ) -> list[Message]:
        """Get messages created after the given message id (for polling)."""
        # Resolve the created_at timestamp of the anchor message
        anchor_result = await self._db.execute(
            select(Message.created_at).where(Message.id == after_id)
        )
        anchor_ts = anchor_result.scalar_one_or_none()
        if anchor_ts is None:
            # Anchor not found — return empty list to avoid returning all messages
            return []

        result = await self._db.execute(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.created_at > anchor_ts,
            )
            .order_by(Message.created_at.asc())
            .limit(limit)
        )
        return list(result.scalars().all())
