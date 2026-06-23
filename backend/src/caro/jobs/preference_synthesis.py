"""
Preference Synthesis job — extracts structured user preferences from recent episodes.

Triggered by memory_extractor every 10 episodes. Calls Privacy Router PREMIUM with
a structured prompt to infer preferences across 6 classes (style/identity/tooling/
veto/goal/channel), then persists via MemoryService.upsert_preference().

ADR-017: Structured Personalization Cache.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import procrastinate as _procrastinate
import structlog
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import caro.conversation.models as _conversation_models  # noqa: F401
import caro.identity.models as _identity_models  # noqa: F401
import caro.memory.models as _memory_models  # noqa: F401
from caro.config import get_settings
from caro.db.rls import set_tenant_context
from caro.jobs.app import procrastinate_app
from caro.memory.models import PrefClass, PrefSourceType
from caro.memory.service import MemoryService
from caro.privacy_router.client import ModelTier, PrivacyRouter

logger = structlog.get_logger(__name__)

_SYNTHESIS_SYSTEM_PROMPT = f"""You are a personalization analyst. Your job is to extract structured
user preferences from conversation episodes.

Preference classes:
- style: communication style, tone, verbosity, formatting preferences
- identity: name, role, company, location, language
- tooling: preferred tools, apps, workflows, integrations
- veto: things the user explicitly dislikes or wants to avoid
- goal: ongoing projects, objectives, priorities
- channel: preferred communication channels (email/Slack/calendar)

Rules:
- Extract only from EXPLICIT statements or STRONG behavioral patterns.
- Do NOT infer or guess from ambiguous signals.
- Each preference must have clear evidence in the text.
- Output ONLY valid JSON — no markdown, no explanation.

Output format:
{{
  "preferences": [
    {{
      "pref_class": "style",
      "pref_key": "response_length",
      "pref_value": "concise",
      "source_type": "explicit",
      "evidence": "user said: 'keep it short'"
    }}
  ]
}}

Valid pref_class values: {", ".join(sorted(PrefClass.ALL))}
Valid source_type values: explicit, structural, behavioral, inferred

If nothing to extract, return: {{"preferences": []}}
"""

_MAX_EPISODES = 20


@procrastinate_app.task(queue="memory", retry=_procrastinate.RetryStrategy(max_attempts=2))
async def synthesize_preferences(
    user_id: str,
    tenant_id: str,
) -> None:
    """
    Async job: synthesize user preferences from recent episodes.
    Safe to run multiple times — upsert_preference is idempotent.
    """
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    try:
        async with factory() as db:
            user_uuid = uuid.UUID(user_id)
            tenant_uuid = uuid.UUID(tenant_id)

            await set_tenant_context(db, tenant_uuid)
            await _run_synthesis(
                db=db,
                user_id=user_uuid,
                tenant_id=tenant_uuid,
                settings=settings,
            )
    except Exception:
        logger.exception(
            "preference_synthesis.failed",
            user_id=user_id,
            tenant_id=tenant_id,
        )
    finally:
        await engine.dispose()


async def _run_synthesis(
    *,
    db: Any,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    settings: Any,
) -> None:
    from sqlalchemy import select

    from caro.memory.models import Episode

    mem_svc = MemoryService(db)
    router = PrivacyRouter(settings)

    # Load recent episodes for this user
    result = await db.execute(
        select(Episode)
        .where(Episode.user_id == user_id)
        .order_by(Episode.created_at.desc())
        .limit(_MAX_EPISODES)
    )
    episodes = result.scalars().all()

    if not episodes:
        logger.debug("preference_synthesis.no_episodes", user_id=str(user_id))
        return

    episode_text = "\n\n".join(f"[{ep.source_type}] {ep.content_text}" for ep in reversed(episodes))

    messages = [
        {"role": "system", "content": _SYNTHESIS_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"Extract preferences from these episodes:\n\n{episode_text}",
        },
    ]

    tokens: list[str] = []
    async for token in router.chat(
        messages=messages,
        tier=ModelTier.PREMIUM,
        tenant_id=tenant_id,
    ):
        tokens.append(token)

    raw_json = "".join(tokens).strip()

    if raw_json.startswith("```"):
        raw_json = raw_json.split("\n", 1)[-1]
        raw_json = raw_json.rsplit("```", 1)[0].strip()

    try:
        extracted: dict[str, Any] = json.loads(raw_json)
    except json.JSONDecodeError:
        logger.warning(
            "preference_synthesis.json_parse_failed",
            user_id=str(user_id),
            raw=raw_json[:200],
        )
        return

    saved = 0
    for item in extracted.get("preferences", []):
        pref_class = str(item.get("pref_class", "")).strip()
        pref_key = str(item.get("pref_key", "")).strip()
        pref_value = item.get("pref_value")
        source_type = str(item.get("source_type", "inferred")).strip()

        if pref_class not in PrefClass.ALL or not pref_key or pref_value is None:
            continue
        if source_type not in PrefSourceType.BASE_SCORES:
            source_type = "inferred"

        await mem_svc.upsert_preference(
            tenant_id=tenant_id,
            user_id=user_id,
            pref_class=pref_class,
            pref_key=pref_key,
            pref_value=pref_value,
            source_type=source_type,
        )
        saved += 1

    logger.info(
        "preference_synthesis.complete",
        user_id=str(user_id),
        preferences_saved=saved,
    )
