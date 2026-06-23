"""
Onboarding API — persists the answers collected by the /onboarding wizard.

POST /api/onboarding/start  → store key contacts, main topics, digest frequency
as user-profile facts so the agent (and the briefing) can use them.
"""

from __future__ import annotations

import structlog
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from caro.auth.dependencies import get_current_user
from caro.db.rls import set_tenant_context
from caro.db.session import get_db_session
from caro.identity.models import User
from caro.memory.service import MemoryService

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])


class OnboardingStartRequest(BaseModel):
    key_contacts: list[str] = Field(default_factory=list)
    main_topics: list[str] = Field(default_factory=list)
    digest_frequency: str = "daily"


@router.post("/start")
async def start_onboarding(
    payload: OnboardingStartRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    """Save the onboarding answers as profile facts (upsert, idempotent)."""
    await set_tenant_context(db, current_user.tenant_id)

    svc = MemoryService(db)
    entries: list[tuple[str, object]] = [
        ("key_contacts", payload.key_contacts),
        ("main_topics", payload.main_topics),
        ("digest_frequency", payload.digest_frequency),
    ]
    for key, value in entries:
        if not value:
            continue
        await svc.update_user_profile(
            tenant_id=current_user.tenant_id,
            user_id=current_user.id,
            profile_key=key,
            profile_value=value,
            confidence_signal={"source": "explicit", "strength": "definitive"},
            source_refs=[{"type": "onboarding", "id": "start"}],
        )

    logger.info("onboarding.completed", user_id=str(current_user.id))
    return {"status": "ok"}
