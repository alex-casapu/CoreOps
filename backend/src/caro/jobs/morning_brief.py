"""
Proactive morning brief — runs once a day and pushes each user a brief.

Cron: 06:00 UTC daily (~07:00-08:00 CET for the Italian user). The dispatcher
fans out one job per active user; each job assembles a deterministic Markdown
brief (today's agenda + actions awaiting approval) and delivers it via
``proactive_service.send`` — which persists it and pushes it live to an open
chat through the Postgres NOTIFY → WebSocket bridge (see proactive_listener),
falling back to the REST notifier when the user is offline.

The brief is intentionally LLM-free: deterministic, cheap, and always renders
even when the calendar is briefly unreachable.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from caro.config import get_settings
from caro.db.rls import set_tenant_context
from caro.jobs.app import procrastinate_app

logger = structlog.get_logger(__name__)


@procrastinate_app.periodic(cron="0 6 * * *")
@procrastinate_app.task(queue="morning_brief")
async def morning_brief_dispatcher(timestamp: int) -> None:
    """Daily: dispatch a per-user morning-brief job for every active user."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    try:
        from caro.identity.models import User

        async with factory() as db:
            result = await db.execute(
                select(User.id, User.tenant_id, User.name).where(User.deleted_at.is_(None))
            )
            rows = result.all()

        for user_id, tenant_id, name in rows:
            await morning_brief_user.defer_async(
                user_id=str(user_id),
                tenant_id=str(tenant_id),
                name=name or "",
            )

        logger.info("morning_brief.dispatched", users=len(rows), timestamp=timestamp)
    except Exception:
        logger.exception("morning_brief.dispatcher_failed")
    finally:
        await engine.dispose()


@procrastinate_app.task(queue="morning_brief")
async def morning_brief_user(user_id: str, tenant_id: str, name: str = "") -> None:
    """Assemble and push one user's morning brief."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    try:
        async with factory() as db:
            user_uuid = uuid.UUID(user_id)
            tenant_uuid = uuid.UUID(tenant_id)
            await set_tenant_context(db, tenant_uuid)

            # Post into the user's main conversation (skip users who never started one).
            from caro.conversation.service import ConversationService

            conv_svc = ConversationService(db)
            convs = await conv_svc.list_conversations(user_id=user_uuid, limit=1)
            if not convs:
                return
            conversation_id = convs[0].id

            content = await _build_brief(
                db=db, user_id=user_uuid, tenant_id=tenant_uuid, name=name
            )

            from caro.background.proactive import proactive_service

            await proactive_service.send(
                user_id=user_uuid,
                tenant_id=tenant_uuid,
                conversation_id=conversation_id,
                content=content,
                source="morning_brief",
                db=db,
            )
    except Exception:
        logger.exception("morning_brief.user_failed", user_id=user_id)
    finally:
        await engine.dispose()


def _first_name(name: str) -> str:
    return name.split()[0] if name.strip() else ""


def _format_event(ev: Any) -> str:
    """One agenda line: '09:00 — Titolo (luogo)'."""
    when = ""
    try:
        dt = datetime.fromisoformat(str(ev.start).replace("Z", "+00:00"))
        when = dt.strftime("%H:%M")
    except (ValueError, TypeError):
        when = str(ev.start)[:16]
    line = f"{when} — {ev.title}" if when else ev.title
    if ev.location:
        line += f" ({ev.location})"
    return line


async def _build_brief(
    *,
    db: Any,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    name: str,
) -> str:
    first = _first_name(name)
    greeting = f"**Buongiorno {first}** ☀️" if first else "**Buongiorno** ☀️"
    parts: list[str] = [greeting, "Ecco il tuo brief di oggi."]

    # ── Today's agenda (best-effort: calendar may be unreachable) ───────────────
    events: list[Any] = []
    try:
        from caro.skills.calendar_view import calendar_view_skill
        from caro.tool_runner.runner import UserContext, get_tool_runner

        events = await calendar_view_skill(
            user_context=UserContext(user_id=user_id, tenant_id=tenant_id),
            runner=get_tool_runner(),
            db=db,
            days_ahead=1,
        )
    except Exception:
        logger.debug("morning_brief.calendar_unavailable", user_id=str(user_id))

    if events:
        agenda = "\n".join(f"- {_format_event(e)}" for e in events)
        parts.append(f"📅 **Agenda** ({len(events)}):\n{agenda}")
    else:
        parts.append("📅 Nessun evento in agenda nelle prossime 24h.")

    # ── Actions awaiting approval ───────────────────────────────────────────────
    from caro.action_gate.models import ActionStatus, PendingAction

    pa_result = await db.execute(
        select(PendingAction)
        .where(
            PendingAction.user_id == user_id,
            PendingAction.status == ActionStatus.PENDING,
        )
        .order_by(PendingAction.created_at.desc())
    )
    pending = pa_result.scalars().all()
    if pending:
        lines = []
        for a in pending[:5]:
            label = a.payload.get("subject") or a.payload.get("title") or a.action_type
            lines.append(f"- {a.action_type}: {label}")
        more = f"\n…e altre {len(pending) - 5}" if len(pending) > 5 else ""
        parts.append(
            f"✅ **{len(pending)} azioni in attesa di approvazione:**\n" + "\n".join(lines) + more
        )

    return "\n\n".join(parts)
