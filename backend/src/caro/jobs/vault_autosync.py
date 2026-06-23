"""
Vault Autosync — periodically populates the Second Brain from memory, on its own.

Runs daily. For each active user it looks at the last day of memory (conversation
+ auto-fetch episodes), asks the LLM to distill durable entities worth a note
(people, companies, projects), and creates/updates Vault notes marked
source_type="ai_extracted" so they stay distinguishable from the user's own
curated notes.

Trust boundary (see docs/second-brain.md):
- NEVER overwrites a user's manual note (source_type="manual") — only its own
  ai_extracted notes are auto-maintained.
- Auto notes carry source_type="ai_extracted" → the UI badges them as "auto".

Zero-config: on by default, no setup. See memory caro-vault-zero-config.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import procrastinate as _procrastinate
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import caro.conversation.models as _conversation_models  # noqa: F401
import caro.identity.models as _identity_models  # noqa: F401
import caro.memory.models as _memory_models  # noqa: F401
import caro.vault.models as _vault_models  # noqa: F401
from caro.config import get_settings
from caro.db.rls import set_tenant_context
from caro.jobs.app import procrastinate_app
from caro.memory.models import Episode
from caro.privacy_router.client import ModelTier, PrivacyRouter
from caro.vault.service import DuplicateNoteError, NoteService

logger = structlog.get_logger(__name__)

# Look back a little more than a day so a daily run never misses anything.
_WINDOW = timedelta(hours=26)
_MAX_EPISODES = 40
_MAX_NOTES_PER_RUN = 10

_SYNTHESIS_SYSTEM_PROMPT = """You maintain a user's "Second Brain" — a vault of durable, curated notes.

You receive recent memory snippets (conversations, emails, messages). Distill ONLY
durable, note-worthy entities the user will want to remember long-term:
- people (contacts, colleagues, clients)
- companies / organizations
- projects / ongoing initiatives

For each, produce one note: a short markdown summary of what is known, plus tags.
Link related notes inline with [[Other Title]] when relevant.

Rules:
- Be CONSERVATIVE: only durable, clearly-stated entities. Skip chit-chat, one-offs,
  transient tasks, anything ambiguous. Missing is better than wrong.
- Title = the entity's natural name (e.g. "Marco Bianchi", "Progetto Apollo").
- Output ONLY valid JSON, no markdown fences.

Output format:
{
  "notes": [
    {"title": "Progetto Apollo", "content": "markdown...", "tags": ["progetto"]}
  ]
}

If nothing is note-worthy, return: {"notes": []}
"""


@procrastinate_app.periodic(cron="0 4 * * *")  # daily at 04:00
@procrastinate_app.task(queue="memory")
async def vault_autosync_dispatcher(timestamp: int) -> None:
    """Daily: dispatch a per-user vault autosync for every user with memory."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    try:
        async with factory() as db:
            since = datetime.now(UTC) - _WINDOW
            result = await db.execute(
                select(Episode.user_id, Episode.tenant_id)
                .where(Episode.created_at >= since, Episode.source_type != "note")
                .distinct()
            )
            rows = result.all()
        for user_id, tenant_id in rows:
            await vault_autosync_user.defer_async(
                user_id=str(user_id), tenant_id=str(tenant_id)
            )
        logger.info("vault_autosync.dispatched", users=len(rows), timestamp=timestamp)
    except Exception:
        logger.exception("vault_autosync.dispatcher_failed")
    finally:
        await engine.dispose()


@procrastinate_app.task(queue="memory", retry=_procrastinate.RetryStrategy(max_attempts=2))
async def vault_autosync_user(user_id: str, tenant_id: str) -> None:
    """Synthesize and upsert ai_extracted vault notes for one user."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    try:
        async with factory() as db:
            user_uuid = uuid.UUID(user_id)
            tenant_uuid = uuid.UUID(tenant_id)
            await set_tenant_context(db, tenant_uuid)
            await _run(db=db, user_id=user_uuid, tenant_id=tenant_uuid, settings=settings)
    except Exception:
        logger.exception("vault_autosync.user_failed", user_id=user_id)
    finally:
        await engine.dispose()


async def _run(
    *, db: AsyncSession, user_id: uuid.UUID, tenant_id: uuid.UUID, settings: Any
) -> None:
    since = datetime.now(UTC) - _WINDOW
    result = await db.execute(
        select(Episode)
        .where(
            Episode.user_id == user_id,
            Episode.created_at >= since,
            Episode.source_type != "note",  # don't re-promote existing vault notes
        )
        .order_by(Episode.created_at.desc())
        .limit(_MAX_EPISODES)
    )
    episodes = result.scalars().all()
    if not episodes:
        logger.debug("vault_autosync.no_episodes", user_id=str(user_id))
        return

    router = PrivacyRouter(settings)
    proposals = await _synthesize(episodes, router, tenant_id)
    if not proposals:
        logger.debug("vault_autosync.no_proposals", user_id=str(user_id))
        return

    stats = await _persist_proposals(
        db=db, user_id=user_id, tenant_id=tenant_id, proposals=proposals
    )
    logger.info(
        "vault_autosync.complete",
        user_id=str(user_id),
        created=stats["created"],
        updated=stats["updated"],
        skipped_manual=stats["skipped_manual"],
    )


async def _synthesize(
    episodes: list[Episode], router: PrivacyRouter, tenant_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Ask the LLM to distill note-worthy entities. Returns a list of proposals."""
    snippets = "\n\n".join(f"[{e.source_type}] {e.content_text}" for e in reversed(episodes))
    messages = [
        {"role": "system", "content": _SYNTHESIS_SYSTEM_PROMPT},
        {"role": "user", "content": f"Recent memory:\n\n{snippets}"},
    ]
    tokens: list[str] = []
    async for tok in router.chat(messages=messages, tier=ModelTier.PREMIUM, tenant_id=tenant_id):
        tokens.append(tok)
    raw = "".join(tokens).strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("vault_autosync.json_parse_failed", raw=raw[:200])
        return []
    notes = data.get("notes", [])
    return notes[:_MAX_NOTES_PER_RUN] if isinstance(notes, list) else []


async def _persist_proposals(
    *,
    db: AsyncSession,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    proposals: list[dict[str, Any]],
) -> dict[str, int]:
    """Create or update ai_extracted notes. Never touches manual notes. Testable
    without the LLM."""
    svc = NoteService(db)
    created = updated = skipped_manual = 0

    for p in proposals:
        title = str(p.get("title", "")).strip()
        content = str(p.get("content", "")).strip()
        if not title or not content:
            continue
        tags = [str(t) for t in (p.get("tags") or [])]

        existing = await svc.get_active_by_title(user_id, title)
        if existing is not None:
            if existing.source_type != "ai_extracted":
                skipped_manual += 1  # respect the user's curated note
                continue
            await svc.update_note(
                tenant_id=tenant_id, note_id=existing.id, content=content, tags=tags
            )
            updated += 1
            continue

        try:
            await svc.create_note(
                tenant_id=tenant_id,
                user_id=user_id,
                title=title,
                content=content,
                tags=tags,
                source_type="ai_extracted",
            )
            created += 1
        except DuplicateNoteError:
            # Race: created between the check and insert — treat as update.
            again = await svc.get_active_by_title(user_id, title)
            if again is not None and again.source_type == "ai_extracted":
                await svc.update_note(
                    tenant_id=tenant_id, note_id=again.id, content=content, tags=tags
                )
                updated += 1

    return {"created": created, "updated": updated, "skipped_manual": skipped_manual}
