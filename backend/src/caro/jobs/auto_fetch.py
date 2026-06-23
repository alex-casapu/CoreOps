"""
Proactive Auto-fetch job — ingests recent connector data into memory in the background.

ADR-018: runs every 20 minutes, fetches email and Slack data for every user with at
least one active connector, deduplicates via source_id, stores low-importance episodes
(importance_score=0.3) so they don't displace high-priority conversation memories.
"""

from __future__ import annotations

import uuid
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import caro.conversation.models as _conversation_models  # noqa: F401
import caro.identity.models as _identity_models  # noqa: F401
import caro.memory.models as _memory_models  # noqa: F401
from caro.config import get_settings
from caro.db.rls import set_tenant_context
from caro.jobs.app import procrastinate_app
from caro.memory.service import MemoryService

logger = structlog.get_logger(__name__)

_AUTO_FETCH_IMPORTANCE = 0.3  # low so auto-fetched episodes don't crowd out real conversations


@procrastinate_app.periodic(cron="*/20 * * * *")
@procrastinate_app.task(queue="auto_fetch")
async def auto_fetch_dispatcher(timestamp: int) -> None:
    """
    Every 20 minutes: find all users with at least one active connector
    and dispatch a per-user auto-fetch job.
    """
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    try:
        async with factory() as db:
            from sqlalchemy import select

            from caro.identity.models import Connector, ConnectorStatus

            result = await db.execute(
                select(Connector.user_id, Connector.tenant_id)
                .where(Connector.status == ConnectorStatus.active)
                .distinct()
            )
            rows = result.all()

        for user_id, tenant_id in rows:
            await auto_fetch_user_data.defer_async(
                user_id=str(user_id),
                tenant_id=str(tenant_id),
            )

        logger.info("auto_fetch.dispatched", users=len(rows), timestamp=timestamp)
    except Exception:
        logger.exception("auto_fetch.dispatcher_failed")
    finally:
        await engine.dispose()


@procrastinate_app.task(queue="auto_fetch")
async def auto_fetch_user_data(user_id: str, tenant_id: str) -> None:
    """
    Fetch recent email and Slack data for one user and store as memory episodes.
    Skips items already present via source_id deduplication.
    """
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    try:
        async with factory() as db:
            user_uuid = uuid.UUID(user_id)
            tenant_uuid = uuid.UUID(tenant_id)
            await set_tenant_context(db, tenant_uuid)

            await _fetch_for_user(
                db=db,
                user_id=user_uuid,
                tenant_id=tenant_uuid,
                settings=settings,
            )
    except Exception:
        logger.exception("auto_fetch.user_failed", user_id=user_id)
    finally:
        await engine.dispose()


async def _fetch_for_user(
    *,
    db: Any,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    settings: Any,
) -> None:
    from sqlalchemy import select

    from caro.identity.models import Connector, ConnectorStatus
    from caro.mcp_clients.gmail_client import register_gmail_tools
    from caro.mcp_clients.slack_client import register_slack_tools
    from caro.privacy_router.client import PrivacyRouter
    from caro.tool_runner.runner import UserContext, get_tool_runner

    mem_svc = MemoryService(db)
    privacy_router = PrivacyRouter(settings)
    runner = get_tool_runner()
    user_ctx = UserContext(user_id=user_id, tenant_id=tenant_id)

    result = await db.execute(
        select(Connector).where(
            Connector.user_id == user_id,
            Connector.tenant_id == tenant_id,
            Connector.status == ConnectorStatus.active,
        )
    )
    active_connectors = [c.provider for c in result.scalars().all()]

    if not active_connectors:
        return

    register_gmail_tools(runner, db)
    register_slack_tools(runner, db)

    email_providers = {"gmail", "outlook", "imap"}
    has_email = any(p in active_connectors for p in email_providers)
    has_slack = "slack" in active_connectors

    if has_email:
        await _fetch_email(
            runner=runner,
            user_ctx=user_ctx,
            privacy_router=privacy_router,
            mem_svc=mem_svc,
            user_id=user_id,
            tenant_id=tenant_id,
            db=db,
        )

    if has_slack:
        await _fetch_slack(
            runner=runner,
            user_ctx=user_ctx,
            mem_svc=mem_svc,
            user_id=user_id,
            tenant_id=tenant_id,
            db=db,
        )


async def _fetch_email(
    *,
    runner: Any,
    user_ctx: Any,
    privacy_router: Any,
    mem_svc: MemoryService,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    db: Any,
) -> None:
    from caro.skills.email_triage import email_triage_skill

    try:
        emails = await email_triage_skill(
            user_context=user_ctx,
            runner=runner,
            privacy_router=privacy_router,
            db=db,
        )
    except Exception:
        logger.warning("auto_fetch.email_triage_failed", user_id=str(user_id))
        return

    stored = 0
    for email in emails:
        source_id = uuid.uuid5(uuid.NAMESPACE_URL, f"email:{email.email_id}")
        if await mem_svc.episode_exists_by_source_id(source_id=source_id, user_id=user_id):
            continue

        text = f"[email] From: {email.from_} | Subject: {email.subject} | {email.summary}"
        try:
            embedding = await privacy_router.embed(text)
        except Exception:
            embedding = None

        await mem_svc.store_episode(
            user_id=user_id,
            tenant_id=tenant_id,
            text=text,
            embedding=embedding,
            source_type="auto_fetch",
            source_id=source_id,
            importance_score=_AUTO_FETCH_IMPORTANCE,
            metadata={"provider": "email", "priority": email.priority},
        )
        stored += 1

    if stored:
        logger.info("auto_fetch.email_stored", user_id=str(user_id), count=stored)


async def _fetch_slack(
    *,
    runner: Any,
    user_ctx: Any,
    mem_svc: MemoryService,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    db: Any,
) -> None:
    try:
        messages = await runner.execute(
            "slack.get_messages",
            params={"limit": 20},
            user_context=user_ctx,
            db=db,
        )
    except Exception:
        logger.warning("auto_fetch.slack_failed", user_id=str(user_id))
        return

    if not messages:
        return

    stored = 0
    for msg in messages:
        channel = msg.get("channel_id", "unknown")
        ts = str(msg.get("ts") or msg.get("timestamp", ""))
        source_id = uuid.uuid5(uuid.NAMESPACE_URL, f"slack:{channel}:{ts}")

        if await mem_svc.episode_exists_by_source_id(source_id=source_id, user_id=user_id):
            continue

        text_content = msg.get("text", "").strip()
        if not text_content:
            continue

        text = f"[slack] #{channel} {msg.get('user', '?')}: {text_content}"

        await mem_svc.store_episode(
            user_id=user_id,
            tenant_id=tenant_id,
            text=text,
            embedding=None,
            source_type="auto_fetch",
            source_id=source_id,
            importance_score=_AUTO_FETCH_IMPORTANCE,
            metadata={"provider": "slack", "channel": channel},
        )
        stored += 1

    if stored:
        logger.info("auto_fetch.slack_stored", user_id=str(user_id), count=stored)
