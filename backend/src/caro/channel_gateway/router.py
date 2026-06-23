"""
Channel Gateway — WebSocket endpoint for real-time chat.

Auth: session token passed as query param `token=...`
      (HTTP headers are not reliably available during WS handshake in all clients).

Message protocol (JSON):
  Client → Server:  {"type": "message", "content": "..."}

  Server → Client (streaming, per token):
                    {"type": "token", "content": "..."}

  Server → Client (final, when full response is ready):
                    {"type": "message_complete",
                     "message_id": "...",
                     "conversation_id": "...",
                     "user_message_id": "..."}

  Server → Client (when orchestrator creates a pending action):
                    {"type": "pending_action",
                     "action_id": "...",
                     "action_type": "...",
                     "payload": {...}}

  Server → Client (proactive agent message):
                    {"type": "proactive_message",
                     "content": "...",
                     "message_id": "...",
                     "source": "email_monitor"}

  Server → Client (error):
                    {"type": "error", "detail": "..."}
"""

import asyncio
import contextlib
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from caro.auth.models import BetterAuthSession
from caro.background.registry import connection_registry
from caro.config import get_settings
from caro.conversation.models import MessageRole
from caro.conversation.service import ConversationService
from caro.db.rls import set_tenant_context
from caro.identity.models import User
from caro.orchestrator.runtime import run_orchestrator

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/ws", tags=["websocket"])

# How many recent messages to load as context for the LLM
_CONTEXT_MESSAGES = 20


async def _authenticate(token: str, db: AsyncSession) -> User | None:
    """Validate session token and return the User, or None if invalid."""
    result = await db.execute(select(BetterAuthSession).where(BetterAuthSession.token == token))
    ba_session = result.scalar_one_or_none()

    if ba_session is None:
        return None
    if ba_session.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        return None

    user_result = await db.execute(
        select(User).where(
            User.auth_user_id == ba_session.user_id,
            User.deleted_at.is_(None),
        )
    )
    return user_result.scalar_one_or_none()


@router.websocket("/chat/{conversation_id}")
async def ws_chat(
    websocket: WebSocket,
    conversation_id: uuid.UUID,
) -> None:
    """
    WebSocket endpoint for real-time chat in a conversation.

    Query params:
      token: Better Auth session token (required)
    """
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    # Create a dedicated async session for this WS connection's lifetime
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async with factory() as db:
        user = await _authenticate(token, db)
        if user is None:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            await engine.dispose()
            return

        await set_tenant_context(db, user.tenant_id)

        svc = ConversationService(db)

        # Verify conversation belongs to this user
        conv = await svc.get_conversation(conversation_id)
        if conv is None or conv.user_id != user.id:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            await engine.dispose()
            return

        await websocket.accept()
        log = logger.bind(
            user_id=str(user.id),
            conversation_id=str(conversation_id),
        )
        log.info("ws.connected")

        # Register connection so proactive messages can be pushed in-process
        proactive_queue = connection_registry.register(user.id)

        recv_task: asyncio.Task[Any] = asyncio.create_task(websocket.receive_json())
        proactive_task: asyncio.Task[Any] = asyncio.create_task(proactive_queue.get())

        try:
            while True:
                done, _ = await asyncio.wait(
                    {recv_task, proactive_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )

                # ── Proactive message pushed from background job ────────────
                if proactive_task in done:
                    msg_payload: dict[str, Any] = proactive_task.result()
                    await websocket.send_json(msg_payload)
                    proactive_task = asyncio.create_task(proactive_queue.get())

                # ── Inbound user message ───────────────────────────────────
                if recv_task in done:
                    data: dict[str, Any] = recv_task.result()
                    recv_task = asyncio.create_task(websocket.receive_json())

                    msg_type = data.get("type")
                    if msg_type != "message":
                        await websocket.send_json(
                            {"type": "error", "detail": f"Unknown message type: {msg_type}"}
                        )
                        continue

                    content = str(data.get("content", "")).strip()
                    if not content:
                        continue

                    # Persist user message
                    user_msg = await svc.append_message(conversation_id, MessageRole.user, content)

                    # Load recent conversation history for LLM context
                    history = await svc.get_recent_messages(
                        conversation_id,
                        limit=_CONTEXT_MESSAGES,
                        before_id=user_msg.id,  # exclude the message we just saved
                    )
                    recent_messages = [
                        {"role": msg.role.value, "content": msg.content} for msg in history
                    ]

                    # Stream orchestrator response token by token.
                    # Pass the session *factory* so the orchestrator creates its own
                    # isolated AsyncSession — never share db with a background task.
                    settings = get_settings()
                    accumulated_tokens: list[str] = []
                    run = await run_orchestrator(
                        conversation_id=conversation_id,
                        user_message=content,
                        recent_messages=recent_messages,
                        session_factory=factory,
                        user_id=user.id,
                        tenant_id=user.tenant_id,
                    )

                    # Consume the event stream: tokens and agent_action events
                    async for event in run:
                        if isinstance(event, str):
                            accumulated_tokens.append(event)
                            await websocket.send_json({"type": "token", "content": event})
                        elif isinstance(event, dict):
                            # agent_action, etc. — forward directly to frontend
                            await websocket.send_json(event)

                    # Wait for graph to fully finish (pending_action_ids populated)
                    await run.wait()

                    full_response = "".join(accumulated_tokens)

                    # Persist complete assistant message
                    assistant_msg = await svc.append_message(
                        conversation_id, MessageRole.assistant, full_response
                    )

                    # Signal end of this turn
                    await websocket.send_json(
                        {
                            "type": "message_complete",
                            "message_id": str(assistant_msg.id),
                            "conversation_id": str(conversation_id),
                            "user_message_id": str(user_msg.id),
                        }
                    )

                    # Send full LLM context snapshot (debug mode only)
                    if settings.debug_llm_prompts and run.debug_context:
                        await websocket.send_json({"type": "debug_context", **run.debug_context})

                    # If the agent generated a document, send an inline card so the
                    # user can preview/download it without leaving the chat.
                    if run.document:
                        await websocket.send_json(
                            {
                                "type": "document",
                                **run.document,  # id, filename, mime_type, title
                            }
                        )

                    # If a connector is missing, notify the frontend to show inline connection card
                    if run.connection_required:
                        await websocket.send_json(
                            {
                                "type": "connection_required",
                                **run.connection_required,  # category, providers
                            }
                        )

                    # Send a pending_action event for each action created by the agent.
                    # The PendingAction was committed in the orchestrator's OWN session,
                    # so read it back in a FRESH session/transaction — reusing `db`
                    # can miss the row (stale snapshot / SET LOCAL tenant context lost).
                    if run.pending_action_ids:
                        from sqlalchemy import select as _select

                        from caro.action_gate.models import PendingAction

                        for pa_id_str in run.pending_action_ids:
                            try:
                                async with factory() as pa_db:
                                    await set_tenant_context(pa_db, user.tenant_id)
                                    pa_result = await pa_db.execute(
                                        _select(PendingAction).where(
                                            PendingAction.id == uuid.UUID(pa_id_str)
                                        )
                                    )
                                    pa = pa_result.scalar_one_or_none()
                                if pa is not None:
                                    await websocket.send_json(
                                        {
                                            "type": "pending_action",
                                            "action_id": str(pa.id),
                                            "action_type": pa.action_type,
                                            "payload": pa.payload,
                                            "risk_level": pa.risk_level,
                                        }
                                    )
                                else:
                                    log.warning("ws.pending_action_not_found", pa_id=pa_id_str)
                            except Exception as exc:
                                log.warning(
                                    "ws.pending_action_lookup_failed",
                                    pa_id=pa_id_str,
                                    error=f"{type(exc).__name__}: {exc}",
                                )

                    log.info(
                        "ws.turn_complete",
                        user_message_id=str(user_msg.id),
                        assistant_message_id=str(assistant_msg.id),
                        response_chars=len(full_response),
                    )

        except WebSocketDisconnect:
            log.info("ws.disconnected")
        except Exception as exc:
            log.exception("ws.error", error=str(exc))
            with contextlib.suppress(Exception):
                await websocket.send_json({"type": "error", "detail": "Internal error"})
        finally:
            recv_task.cancel()
            proactive_task.cancel()
            connection_registry.unregister(user.id)
            await engine.dispose()
