"""
ConnectionRegistry — in-memory WS push queue for the proactive agent.

Maps user_id → asyncio.Queue so the email_monitor job (running in the same
process as the WS endpoint) can push a proactive message into an active
WebSocket connection without going through a broker.

Important: this only works when the producer and the WS handler share the same
OS process.  The procrastinate worker is a *separate* process, so it cannot
push here directly — instead proactive_service emits a Postgres NOTIFY which the
ASGI process's proactive_listener forwards into this registry. See
caro.background.proactive_listener.
"""

from __future__ import annotations

import asyncio
import uuid


class ConnectionRegistry:
    """Maps user_id → asyncio.Queue for proactive WS push (in-process only)."""

    def __init__(self) -> None:
        self._queues: dict[uuid.UUID, asyncio.Queue[dict]] = {}

    def register(self, user_id: uuid.UUID) -> asyncio.Queue[dict]:
        """Create (or replace) a queue for this user. Returns the queue."""
        q: asyncio.Queue[dict] = asyncio.Queue()
        self._queues[user_id] = q
        return q

    def unregister(self, user_id: uuid.UUID) -> None:
        """Remove the queue when the user disconnects."""
        self._queues.pop(user_id, None)

    async def push(self, user_id: uuid.UUID, message: dict) -> bool:
        """
        Push a message to the user's WS queue.

        Returns True if the user is currently connected (message was queued),
        False otherwise (message dropped — caller should fall back to DB only).
        """
        q = self._queues.get(user_id)
        if q is not None:
            await q.put(message)
            return True
        return False

    def is_connected(self, user_id: uuid.UUID) -> bool:
        """Check whether the user has an active WS connection in this process."""
        return user_id in self._queues


# Global singleton — imported by both channel_gateway/router.py and proactive.py
connection_registry = ConnectionRegistry()
