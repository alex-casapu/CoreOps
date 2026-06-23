"""
ProactiveService — stores proactive agent messages in the conversation and
optionally delivers them immediately via the ConnectionRegistry WS queue.

Usage
-----
    from caro.background.proactive import proactive_service

    msg = await proactive_service.send(
        user_id=user_id,
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        content="Luca ha risposto…",
        source="email_monitor",
        db=db,
    )
"""

from __future__ import annotations

import json
import uuid

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from caro.conversation.models import MessageRole
from caro.conversation.service import ConversationService

logger = structlog.get_logger(__name__)

# Postgres NOTIFY payloads are capped at 8000 bytes. Proactive messages are
# short summaries; if one is unexpectedly large we skip the live push (the
# message is still persisted and surfaces on reload / via the REST poller)
# rather than send a truncated body.
_MAX_NOTIFY_BYTES = 7500


class ProactiveService:
    """Stores proactive messages in conversation + optionally pushes via WS."""

    async def send(
        self,
        *,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        content: str,
        source: str = "email_monitor",
        db: AsyncSession,
    ) -> object:
        """
        Persist an assistant message with proactive metadata, then attempt an
        immediate WS push if the user is connected to this process.

        Returns the stored Message ORM object.
        """
        # 1. Store in conversation as assistant message
        svc = ConversationService(db)
        msg = await svc.append_message(
            conversation_id,
            MessageRole.assistant,
            content,
            metadata={"source": source, "proactive": True},
        )

        # 2. Push to WS queue if user is connected to this process
        from caro.background.registry import connection_registry

        payload = {
            "type": "proactive_message",
            "content": content,
            "message_id": str(msg.id),
            "source": source,
        }
        delivered = await connection_registry.push(user_id, payload)

        # 3. Not connected to *this* process (e.g. the worker, or a different
        #    uvicorn worker) → broadcast via Postgres NOTIFY so the process that
        #    actually holds the WebSocket delivers it. See proactive_listener.
        notified = False
        if not delivered:
            notified = await self._notify(db, user_id, msg.id, content, source)

        logger.info(
            "proactive.sent",
            user_id=str(user_id),
            message_id=str(msg.id),
            source=source,
            ws_delivered=delivered,
            pg_notified=notified,
        )
        return msg

    async def _notify(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
        message_id: uuid.UUID,
        content: str,
        source: str,
    ) -> bool:
        """Emit a Postgres NOTIFY for cross-process WS delivery. Best-effort."""
        from caro.background.proactive_listener import PROACTIVE_CHANNEL

        payload = json.dumps(
            {
                "user_id": str(user_id),
                "message_id": str(message_id),
                "content": content,
                "source": source,
            }
        )
        if len(payload.encode("utf-8")) > _MAX_NOTIFY_BYTES:
            logger.info("proactive.notify_skipped_oversize", message_id=str(message_id))
            return False
        try:
            await db.execute(
                text("SELECT pg_notify(:chan, :payload)"),
                {"chan": PROACTIVE_CHANNEL, "payload": payload},
            )
            await db.commit()
            return True
        except Exception:
            await db.rollback()
            logger.warning("proactive.notify_failed", message_id=str(message_id))
            return False


# Module-level singleton
proactive_service = ProactiveService()
