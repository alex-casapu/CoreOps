"""
Memory Review API — lets users inspect and correct their stored memory.

Endpoints:
  GET  /api/memory/profile                      -> user profile key-value pairs
  GET  /api/memory/facts                        -> active facts (paginated)
  PATCH /api/memory/facts/{fact_id}             -> correct a fact (creates superseding fact)
  GET  /api/memory/preferences                  -> structured preferences with effective stability
  PATCH /api/memory/preferences/{pref_id}       -> pin / forget / correct a preference
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from caro.auth.dependencies import get_current_user
from caro.db.rls import set_tenant_context
from caro.db.session import get_db_session
from caro.identity.models import User
from caro.memory.models import Entity, Episode, Fact, Relationship, UserPreference, UserProfile
from caro.memory.service import MemoryService

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/memory", tags=["memory"])


# ── Schemas ───────────────────────────────────────────────────────────────────


class ProfileEntryOut(BaseModel):
    key: str
    value: Any
    confidence_signal: dict[str, Any]
    updated_at: datetime


class FactOut(BaseModel):
    id: uuid.UUID
    entity_id: uuid.UUID
    fact_key: str
    fact_value: Any
    source_refs: list[dict[str, Any]]
    valid_from: datetime


class FactCorrectionIn(BaseModel):
    new_value: Any
    reason: str = ""


class PreferenceOut(BaseModel):
    id: uuid.UUID
    pref_class: str
    pref_key: str
    pref_value: Any
    stability_score: float
    effective_stability: float
    source_type: str
    evidence_count: int
    last_confirmed_at: datetime
    pinned: bool
    forgotten: bool
    updated_at: datetime


class PreferencePatchIn(BaseModel):
    action: str  # "pin" | "forget" | "correct"
    value: Any = None  # required when action == "correct"


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.get("/profile", response_model=list[ProfileEntryOut])
async def get_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[ProfileEntryOut]:
    """Return all profile entries for the authenticated user."""
    await set_tenant_context(db, current_user.tenant_id)

    from caro.memory.service import _INTERNAL_PROFILE_KEYS

    result = await db.execute(
        select(UserProfile)
        .where(UserProfile.user_id == current_user.id)
        .order_by(UserProfile.updated_at.desc())
    )
    profiles = result.scalars().all()

    return [
        ProfileEntryOut(
            key=p.profile_key,
            value=p.profile_value,
            confidence_signal=p.confidence_signal,
            updated_at=p.updated_at,
        )
        for p in profiles
        if p.profile_key not in _INTERNAL_PROFILE_KEYS
    ]


@router.get("/facts", response_model=list[FactOut])
async def list_facts(
    limit: int = 50,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[FactOut]:
    """Return active (non-superseded) facts for the current tenant."""
    await set_tenant_context(db, current_user.tenant_id)

    mem_svc = MemoryService(db)
    facts = await mem_svc.list_facts_for_review(
        tenant_id=current_user.tenant_id, limit=min(limit, 200)
    )

    return [
        FactOut(
            id=f.id,
            entity_id=f.entity_id,
            fact_key=f.fact_key,
            fact_value=f.fact_value,
            source_refs=f.source_refs,
            valid_from=f.valid_from,
        )
        for f in facts
    ]


@router.patch("/facts/{fact_id}", response_model=FactOut)
async def correct_fact(
    fact_id: uuid.UUID,
    body: FactCorrectionIn,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> FactOut:
    """
    Correct a fact: marks the current one as superseded and creates a new one.
    """
    await set_tenant_context(db, current_user.tenant_id)

    result = await db.execute(
        select(Fact).where(
            Fact.id == fact_id,
            Fact.tenant_id == current_user.tenant_id,
            Fact.superseded_at.is_(None),
        )
    )
    old_fact = result.scalar_one_or_none()
    if old_fact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fact not found")

    mem_svc = MemoryService(db)
    new_fact = await mem_svc.upsert_fact(
        tenant_id=current_user.tenant_id,
        entity_id=old_fact.entity_id,
        fact_key=old_fact.fact_key,
        fact_value=body.new_value,
        source_refs=[
            {
                "type": "user_correction",
                "id": str(current_user.id),
                "excerpt": body.reason[:200] if body.reason else "Manual correction",
                "corrected_at": datetime.now(UTC).isoformat(),
            }
        ],
    )

    logger.info(
        "memory.fact_corrected",
        old_fact_id=str(fact_id),
        new_fact_id=str(new_fact.id),
        user_id=str(current_user.id),
    )

    return FactOut(
        id=new_fact.id,
        entity_id=new_fact.entity_id,
        fact_key=new_fact.fact_key,
        fact_value=new_fact.fact_value,
        source_refs=new_fact.source_refs,
        valid_from=new_fact.valid_from,
    )


# ── DELETE /all ───────────────────────────────────────────────────────────────


@router.delete("/all", status_code=status.HTTP_200_OK)
async def delete_all_memory(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    """
    Hard-delete all memory for the authenticated user:
    episodes, facts, entities (and their relationships), user profile entries,
    and user preferences.

    This is irreversible. Used by the /deletemem and /restart chat commands.
    """
    from sqlalchemy import delete

    await set_tenant_context(db, current_user.tenant_id)

    # Episodes
    ep_res = await db.execute(delete(Episode).where(Episode.user_id == current_user.id))
    # User profile
    prof_res = await db.execute(delete(UserProfile).where(UserProfile.user_id == current_user.id))
    # Facts (scoped to tenant — facts belong to entities, not directly to users)
    fact_res = await db.execute(delete(Fact).where(Fact.tenant_id == current_user.tenant_id))
    # Relationships
    rel_res = await db.execute(
        delete(Relationship).where(Relationship.tenant_id == current_user.tenant_id)
    )
    # Entities
    ent_res = await db.execute(delete(Entity).where(Entity.tenant_id == current_user.tenant_id))
    # User preferences (F3)
    pref_res = await db.execute(
        delete(UserPreference).where(
            UserPreference.user_id == current_user.id,
            UserPreference.tenant_id == current_user.tenant_id,
        )
    )

    await db.commit()

    counts = {
        "episodes": ep_res.rowcount or 0,
        "profile_entries": prof_res.rowcount or 0,
        "facts": fact_res.rowcount or 0,
        "relationships": rel_res.rowcount or 0,
        "entities": ent_res.rowcount or 0,
        "preferences": pref_res.rowcount or 0,
    }
    logger.warning(
        "memory.all_deleted",
        user_id=str(current_user.id),
        **counts,
    )
    return {"deleted": counts}


# ── Preferences ───────────────────────────────────────────────────────────────


def _pref_to_out(pref: UserPreference, effective_stability: float) -> PreferenceOut:
    return PreferenceOut(
        id=pref.id,
        pref_class=pref.pref_class,
        pref_key=pref.pref_key,
        pref_value=pref.pref_value,
        stability_score=pref.stability_score,
        effective_stability=round(effective_stability, 3),
        source_type=pref.source_type,
        evidence_count=pref.evidence_count,
        last_confirmed_at=pref.last_confirmed_at,
        pinned=pref.pinned,
        forgotten=pref.forgotten,
        updated_at=pref.updated_at,
    )


@router.get("/preferences", response_model=list[PreferenceOut])
async def list_preferences(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> list[PreferenceOut]:
    """Return all preferences for the current user with effective stability (decay applied)."""
    await set_tenant_context(db, current_user.tenant_id)
    mem_svc = MemoryService(db)
    scored = await mem_svc.list_preferences_for_review(
        tenant_id=current_user.tenant_id,
        user_id=current_user.id,
    )
    return [_pref_to_out(p, s) for p, s in scored]


@router.patch("/preferences/{pref_id}", response_model=PreferenceOut)
async def patch_preference(
    pref_id: uuid.UUID,
    body: PreferencePatchIn,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> PreferenceOut:
    """Pin, forget, or correct a preference."""
    await set_tenant_context(db, current_user.tenant_id)
    mem_svc = MemoryService(db)

    try:
        if body.action == "pin":
            pref = await mem_svc.pin_preference(pref_id, current_user.tenant_id)
        elif body.action == "forget":
            pref = await mem_svc.forget_preference(pref_id, current_user.tenant_id)
        elif body.action == "correct":
            if body.value is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="value is required for action 'correct'",
                )
            pref = await mem_svc.correct_preference(pref_id, current_user.tenant_id, body.value)
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unknown action '{body.action}'. Must be pin, forget, or correct.",
            )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e

    logger.info(
        "memory.preference_patched",
        pref_id=str(pref_id),
        action=body.action,
        user_id=str(current_user.id),
    )
    effective = mem_svc._effective_stability(pref)
    return _pref_to_out(pref, effective)
