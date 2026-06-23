"""
embed_note job — bridges a vault Note into episodic memory.

Runs asynchronously after every note write (Invariante 4). It embeds the full
note (title + content) and upserts a single Episode with source_type='note',
source_id=note.id and importance_score=0.9 so the note wins over conversational
episodes (default 0.5) at equal semantic relevance.

Idempotency / ordering: the job receives note_updated_at and only writes if it
is newer than the timestamp recorded on the existing episode. Three rapid saves
schedule three jobs that may run out of order — the guard makes a stale job a
no-op instead of clobbering newer data.
"""

from __future__ import annotations

import uuid
from typing import Any

import procrastinate as _procrastinate
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Populate SQLAlchemy metadata before any session opens in the worker process.
import caro.identity.models as _identity_models  # noqa: F401
import caro.memory.models as _memory_models  # noqa: F401
import caro.vault.models as _vault_models  # noqa: F401
from caro.config import get_settings
from caro.db.rls import set_tenant_context
from caro.jobs.app import procrastinate_app
from caro.memory.models import Episode
from caro.privacy_router.client import PrivacyRouter
from caro.vault.models import Note

logger = structlog.get_logger(__name__)

_NOTE_IMPORTANCE = 0.9


@procrastinate_app.task(queue="memory", retry=_procrastinate.RetryStrategy(max_attempts=3))
async def embed_note(note_id: str, tenant_id: str, note_updated_at: str) -> None:
    """Embed a note and upsert its episode. Errors are logged, never re-raised."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    try:
        async with factory() as db:
            tenant_uuid = uuid.UUID(tenant_id)
            note_uuid = uuid.UUID(note_id)
            await set_tenant_context(db, tenant_uuid)
            await _run(
                db=db,
                note_id=note_uuid,
                tenant_id=tenant_uuid,
                note_updated_at=note_updated_at,
                settings=settings,
            )
    except Exception:
        logger.exception("embed_note.failed", note_id=note_id)
    finally:
        await engine.dispose()


async def _run(
    *,
    db: AsyncSession,
    note_id: uuid.UUID,
    tenant_id: uuid.UUID,
    note_updated_at: str,
    settings: Any,
) -> None:
    note = (
        await db.execute(select(Note).where(Note.id == note_id))
    ).scalar_one_or_none()
    if note is None:
        logger.debug("embed_note.note_missing", note_id=str(note_id))
        return

    # Find an existing episode for this note (one per note).
    existing = (
        await db.execute(
            select(Episode).where(
                Episode.source_id == note_id, Episode.source_type == "note"
            )
        )
    ).scalar_one_or_none()

    # Ordering guard: skip if a newer version already landed.
    if existing is not None and existing.metadata_:
        stored = existing.metadata_.get("note_updated_at")
        if stored is not None and stored >= note_updated_at:
            logger.debug("embed_note.stale_skip", note_id=str(note_id))
            return

    router = PrivacyRouter(settings)
    embed_text = f"{note.title}\n\n{note.content}"
    try:
        embedding = await router.embed(embed_text)
    except Exception:
        logger.warning("embed_note.embed_failed", note_id=str(note_id))
        embedding = None

    metadata = {
        "note_updated_at": note_updated_at,
        "title": note.title,
        "note_source_type": note.source_type,  # "manual" | "ai_extracted"
    }

    if existing is None:
        db.add(
            Episode(
                tenant_id=tenant_id,
                user_id=note.user_id,
                content_text=embed_text,
                content_embedding=embedding,
                source_type="note",
                source_id=note_id,
                metadata_=metadata,
                importance_score=_NOTE_IMPORTANCE,
            )
        )
    else:
        existing.content_text = embed_text
        existing.content_embedding = embedding
        existing.metadata_ = metadata
        existing.importance_score = _NOTE_IMPORTANCE

    await db.commit()
    logger.info("embed_note.complete", note_id=str(note_id), created=existing is None)
