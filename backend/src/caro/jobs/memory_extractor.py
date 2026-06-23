"""
Memory Extractor job — runs asynchronously after every conversation turn.

Strategy (conservative — "better missing than wrong"):
  1. Load the last N messages of the conversation
  2. Call Privacy Router PREMIUM to extract structured facts as JSON
  3. Persist episodes, entities, and user profile updates via MemoryService
  4. Never block the user response — this runs in the background worker

The extraction prompt is explicit about conservatism: only extract things
the user stated directly, never infer or guess.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import procrastinate as _procrastinate
import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Import ALL models so SQLAlchemy's MetaData is fully populated before any
# session is opened in the worker process.  Without this, FK references like
# episodes.tenant_id → tenants.id cannot be resolved and save_obj raises
# NoReferencedTableError.
import caro.conversation.models as _conversation_models  # noqa: F401
import caro.identity.models as _identity_models  # noqa: F401
import caro.memory.models as _memory_models  # noqa: F401
from caro.config import get_settings
from caro.conversation.service import ConversationService
from caro.db.rls import set_tenant_context
from caro.jobs.app import procrastinate_app
from caro.memory.models import EntityType
from caro.memory.service import MemoryService, canonical_profile_key
from caro.privacy_router.client import ModelTier, PrivacyRouter

logger = structlog.get_logger(__name__)

_EXTRACTION_SYSTEM_PROMPT = """You are a memory extraction assistant.
Your job is to extract structured facts from a conversation snippet.

Rules:
- Be CONSERVATIVE: only extract things explicitly stated by the user, never infer.
- If something is ambiguous or unclear, skip it.
- Output ONLY valid JSON — no markdown, no explanation.
- Missing facts are acceptable; wrong facts are not.
- user_profile is ONLY for a small fixed set of CORE-IDENTITY keys. Use ONLY these
  exact keys (anything else goes nowhere — put rich facts in episode_summary instead):
  name, username, nickname, age, profession, role, company, location, timezone,
  language, pronouns, email, preferred_color, github.
- Do NOT invent synonyms or variants of those keys (no "job"/"occupation" → use
  "profession"; no "github url"/"github link"/"github username" → use "github";
  no "favorite color"/"interest color" → use "preferred_color"). One key per fact.
- Do NOT put interests, projects, goals, channels, hobbies, skills, languages-you-code-in
  etc. in user_profile. Those are NOT core identity — leave them out (they are captured
  elsewhere). Only emit a profile key when its value is new or changed.

Output format (JSON object):
{
  "user_profile": [
    {"key": "name", "value": "Alex", "evidence": "quoted excerpt"},
    {"key": "company", "value": "Acme Corp", "evidence": "quoted excerpt"}
  ],
  "entities": [
    {
      "name": "Acme Corp",
      "type": "company",
      "facts": [
        {"key": "sector", "value": "fintech", "evidence": "quoted excerpt"}
      ]
    }
  ],
  "episode_summary": "One-sentence summary of the conversation for semantic search"
}

If nothing to extract, return: {"user_profile": [], "entities": [], "episode_summary": ""}
"""

_MAX_MESSAGES = 20  # context window for extraction


@procrastinate_app.task(queue="memory", retry=_procrastinate.RetryStrategy(max_attempts=3))
async def extract_memory_from_conversation(
    conversation_id: str,
    user_id: str,
    tenant_id: str,
) -> None:
    """
    Async job: extract memory from a conversation and persist it.

    Called by the orchestrator runtime after each response turn.
    Errors are logged but never re-raised so the worker stays healthy.
    """
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    try:
        async with factory() as db:
            user_uuid = uuid.UUID(user_id)
            tenant_uuid = uuid.UUID(tenant_id)
            conv_uuid = uuid.UUID(conversation_id)

            await set_tenant_context(db, tenant_uuid)

            await _run_extraction(
                db=db,
                conversation_id=conv_uuid,
                user_id=user_uuid,
                tenant_id=tenant_uuid,
                settings=settings,
            )
    except Exception:
        logger.exception(
            "memory_extractor.failed",
            conversation_id=conversation_id,
            user_id=user_id,
        )
    finally:
        await engine.dispose()


async def _run_extraction(
    *,
    db: AsyncSession,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    settings: Any,
) -> None:
    """Core extraction logic — separated for testability."""
    conv_svc = ConversationService(db)
    mem_svc = MemoryService(db)
    router = PrivacyRouter(settings)

    # Load recent messages
    messages = await conv_svc.get_recent_messages(conversation_id, limit=_MAX_MESSAGES)
    if not messages:
        logger.debug("memory_extractor.no_messages", conversation_id=str(conversation_id))
        return

    # Build conversation text for extraction
    conv_text = "\n".join(f"{msg.role.value.upper()}: {msg.content}" for msg in messages)

    # Give the model the existing profile keys so it reuses them instead of
    # inventing synonyms (the cause of the "github url / github link / github
    # username" key explosion).
    existing_profile = await mem_svc.get_user_profile(user_id)
    existing_pairs = {k: existing_profile[k] for k in sorted(existing_profile)}
    keys_hint = (
        "Current core-identity profile (only update a key here if the value is new "
        f"or has changed; reuse these exact keys): {existing_pairs}"
        if existing_pairs
        else "Core-identity profile is empty so far."
    )

    # Call LLM (PREMIUM tier for better extraction quality)
    extraction_messages = [
        {"role": "system", "content": _EXTRACTION_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"{keys_hint}\n\nExtract memory from this conversation:\n\n{conv_text}",
        },
    ]

    tokens: list[str] = []
    async for token in router.chat(
        messages=extraction_messages,
        tier=ModelTier.PREMIUM,
        tenant_id=tenant_id,
    ):
        tokens.append(token)

    raw_json = "".join(tokens).strip()

    # Strip markdown code fences the LLM sometimes adds despite the prompt.
    if raw_json.startswith("```"):
        raw_json = raw_json.split("\n", 1)[-1]  # drop ```json line
        raw_json = raw_json.rsplit("```", 1)[0]  # drop trailing ```
        raw_json = raw_json.strip()

    try:
        extracted: dict[str, Any] = json.loads(raw_json)
    except json.JSONDecodeError:
        logger.warning(
            "memory_extractor.json_parse_failed",
            conversation_id=str(conversation_id),
            raw=raw_json[:200],
        )
        return

    source_ref = {
        "type": "conversation",
        "id": str(conversation_id),
        "excerpt": conv_text[:200],
    }

    # ── Store episode with embedding ──────────────────────────────────────────
    episode_summary: str = extracted.get("episode_summary", "").strip()
    if episode_summary:
        try:
            embedding = await router.embed(episode_summary)
        except Exception:
            logger.warning("memory_extractor.embed_failed", conversation_id=str(conversation_id))
            embedding = None

        await mem_svc.store_episode(
            user_id=user_id,
            tenant_id=tenant_id,
            text=episode_summary,
            embedding=embedding,
            source_type="conversation",
            source_id=conversation_id,
        )

    # ── User profile updates ──────────────────────────────────────────────────
    # The flat profile holds ONLY core-identity facts, under canonical keys.
    # Synonyms collapse onto one key and non-essential facts are dropped here
    # (the Vault curator captures the rich stuff) — this is what stops the
    # duplicate-key explosion at the source.
    for item in extracted.get("user_profile", []):
        raw_key = str(item.get("key", "")).strip()
        value = item.get("value")
        evidence = str(item.get("evidence", ""))
        if not raw_key or value is None:
            continue
        key = canonical_profile_key(raw_key)
        if key is None:
            logger.debug("memory_extractor.profile_key_dropped", key=raw_key)
            continue
        await mem_svc.update_user_profile(
            tenant_id=tenant_id,
            user_id=user_id,
            profile_key=key,
            profile_value=value,
            confidence_signal={
                "source": "inferred",
                "strength": "high",
                "evidence": evidence[:200],
            },
            source_refs=[{**source_ref, "excerpt": evidence[:200]}],
        )

    # ── Entities + facts ──────────────────────────────────────────────────────
    for ent_data in extracted.get("entities", []):
        name = str(ent_data.get("name", "")).strip()
        etype = str(ent_data.get("type", EntityType.COMPANY)).strip()
        if not name:
            continue

        entity, _ = await mem_svc.get_or_create_entity(
            tenant_id=tenant_id,
            name=name,
            entity_type=etype,
        )

        for fact_data in ent_data.get("facts", []):
            fkey = str(fact_data.get("key", "")).strip()
            fvalue = fact_data.get("value")
            evidence = str(fact_data.get("evidence", ""))
            if not fkey or fvalue is None:
                continue
            await mem_svc.upsert_fact(
                tenant_id=tenant_id,
                entity_id=entity.id,
                fact_key=fkey,
                fact_value=fvalue,
                source_refs=[{**source_ref, "excerpt": evidence[:200]}],
            )

    logger.info(
        "memory_extractor.complete",
        conversation_id=str(conversation_id),
        user_profile_entries=len(extracted.get("user_profile", [])),
        entities=len(extracted.get("entities", [])),
        has_episode=bool(episode_summary),
    )

    # Autonomously curate the Obsidian-style vault (Second Brain): create/update
    # notes about who the user is, their passions, behaviours and created files.
    try:
        from caro.jobs.vault_curator import curate_vault

        await curate_vault.defer_async(
            conversation_id=str(conversation_id),
            user_id=str(user_id),
            tenant_id=str(tenant_id),
        )
    except Exception:
        logger.warning("memory_extractor.vault_curate_enqueue_failed")

    # Trigger preference synthesis every 10 episodes for this user
    if episode_summary:
        total_episodes = await mem_svc.count_user_episodes(user_id)
        if total_episodes % 10 == 0:
            from caro.jobs.preference_synthesis import synthesize_preferences

            await synthesize_preferences.defer_async(
                user_id=str(user_id),
                tenant_id=str(tenant_id),
            )
            logger.info(
                "memory_extractor.preference_synthesis_triggered",
                user_id=str(user_id),
                total_episodes=total_episodes,
            )
