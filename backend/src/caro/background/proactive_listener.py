"""
Proactive listener — Postgres LISTEN/NOTIFY bridge for cross-process WS push.

Problem
-------
``connection_registry`` is an in-memory queue map, so it only works when the
producer (proactive_service.send) and the WebSocket handler share one OS
process.  The procrastinate worker is a *separate* process, so its proactive
messages never reached an open chat tab live — they only showed up on reload
or via the REST notification poller.

Fix
---
``proactive_service.send`` emits a Postgres ``NOTIFY`` on channel
``caro_proactive`` whenever it cannot deliver locally.  Every ASGI process runs
the listener started here: it ``LISTEN``s on that channel and forwards each
payload into its own ``connection_registry`` — so whichever process actually
holds the user's WebSocket delivers the message through the existing
``proactive_message`` path.  No new infrastructure: Postgres is already there.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import uuid

import psycopg
import structlog

from caro.background.registry import connection_registry
from caro.config import get_settings

logger = structlog.get_logger(__name__)

# Postgres NOTIFY channel shared by the producer (proactive_service) and this
# listener. Channel identifiers cannot be parameterized, so it is a constant.
PROACTIVE_CHANNEL = "caro_proactive"

# How long the notifies() generator blocks before returning so the loop can
# re-check the stop flag. Keeps shutdown responsive without busy-waiting.
_POLL_TIMEOUT_S = 5.0

_task: asyncio.Task[None] | None = None
_stop: asyncio.Event | None = None


def _libpq_dsn() -> str:
    """SQLAlchemy async URL (postgresql+psycopg://) → plain libpq conninfo."""
    return re.sub(r"^postgresql\+\w+://", "postgresql://", get_settings().database_url)


async def _handle(payload: str) -> None:
    """Forward one NOTIFY payload to the local registry (no-op if not connected)."""
    try:
        data = json.loads(payload)
        user_id = uuid.UUID(str(data["user_id"]))
    except (json.JSONDecodeError, KeyError, ValueError):
        logger.warning("proactive_listener.bad_payload", payload=payload[:200])
        return

    ws_payload = {
        "type": "proactive_message",
        "content": data.get("content", ""),
        "message_id": data.get("message_id", ""),
        "source": data.get("source", ""),
    }
    await connection_registry.push(user_id, ws_payload)


async def _run(stop: asyncio.Event) -> None:
    """Connect, LISTEN, and forward notifications until *stop* is set."""
    dsn = _libpq_dsn()
    while not stop.is_set():
        try:
            conn = await psycopg.AsyncConnection.connect(dsn, autocommit=True)
            try:
                await conn.execute(f"LISTEN {PROACTIVE_CHANNEL}")
                logger.info("proactive_listener.listening", channel=PROACTIVE_CHANNEL)
                while not stop.is_set():
                    async for notify in conn.notifies(timeout=_POLL_TIMEOUT_S):
                        await _handle(notify.payload)
            finally:
                await conn.close()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("proactive_listener.error")
            await asyncio.sleep(2.0)  # backoff before reconnecting


async def start_proactive_listener() -> None:
    """Start the background listener task (idempotent)."""
    global _task, _stop
    if _task is not None and not _task.done():
        return
    _stop = asyncio.Event()
    _task = asyncio.create_task(_run(_stop), name="proactive_listener")


async def stop_proactive_listener() -> None:
    """Signal and await shutdown of the listener task."""
    global _task, _stop
    if _stop is not None:
        _stop.set()
    if _task is not None:
        _task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await _task
    _task = None
    _stop = None
