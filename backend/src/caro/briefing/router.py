"""
Briefing API — the data behind the /home "Briefing Room" screen.

Endpoint:
  GET /api/briefing/today  -> greeting, pending actions, calendar, profile highlights

Surfaces pending actions, profile facts, and (when a Google connector is
active) the next 48h of calendar events. has_google_connected reflects
whether an active Google/Gmail/GCal connector exists.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

import structlog
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from caro.action_gate.models import ActionStatus, PendingAction
from caro.auth.dependencies import get_current_user
from caro.db.rls import set_tenant_context
from caro.db.session import get_db_session
from caro.identity.models import Connector, ConnectorStatus, User
from caro.memory.models import UserProfile

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/briefing", tags=["briefing"])


class PendingActionSummary(BaseModel):
    id: str
    action_type: str
    payload_preview: dict[str, str]
    created_at: str


class Briefing(BaseModel):
    generated_at: str
    greeting_name: str
    pending_count: int
    pending_actions: list[PendingActionSummary]
    calendar_events: list[dict[str, Any]]
    profile_highlights: dict[str, Any]
    has_google_connected: bool


# Keys surfaced in the action card preview on the home screen.
_PREVIEW_KEYS = ("to", "subject", "title", "channel", "text", "body")

# Provider values that count as "Google connected". Compared as plain strings
# because the DB enum may not carry every value the Python enum defines.
_GOOGLE_PROVIDERS = {"google", "gmail", "gcal"}


def _first_name(name: str) -> str:
    return name.split()[0] if name.strip() else "there"


@router.get("/today", response_model=Briefing)
async def get_today(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> Briefing:
    """Assemble the home-screen briefing for the authenticated user."""
    await set_tenant_context(db, current_user.tenant_id)

    # ── Pending actions awaiting approval ──────────────────────────────────────
    pa_result = await db.execute(
        select(PendingAction)
        .where(
            PendingAction.user_id == current_user.id,
            PendingAction.status == ActionStatus.PENDING,
        )
        .order_by(PendingAction.created_at.desc())
    )
    pending = pa_result.scalars().all()

    pending_actions = [
        PendingActionSummary(
            id=str(a.id),
            action_type=a.action_type,
            payload_preview={
                k: str(a.payload[k])
                for k in _PREVIEW_KEYS
                if a.payload.get(k) not in (None, "")
            },
            created_at=a.created_at.isoformat(),
        )
        for a in pending
    ]

    # ── Profile highlights (drives new-user onboarding detection) ──────────────
    prof_result = await db.execute(
        select(UserProfile)
        .where(UserProfile.user_id == current_user.id)
        .order_by(UserProfile.updated_at.desc())
    )
    profiles = prof_result.scalars().all()
    profile_highlights: dict[str, Any] = {p.profile_key: p.profile_value for p in profiles}
    # Never leave this empty — the frontend treats an empty dict as "needs
    # onboarding" and redirects. Fall back to the user's name so the briefing
    # renders for users who haven't built up a profile yet.
    if not profile_highlights:
        profile_highlights = {"name": current_user.name}

    # ── Google connector status ────────────────────────────────────────────────
    conn_result = await db.execute(
        select(Connector.provider).where(
            Connector.user_id == current_user.id,
            Connector.status == ConnectorStatus.active,
        )
    )
    has_google_connected = any(
        str(p.value if hasattr(p, "value") else p) in _GOOGLE_PROVIDERS
        for p in conn_result.scalars().all()
    )

    # ── Upcoming calendar events (next 48h, shown on the home screen) ──────────
    calendar_events: list[dict[str, Any]] = []
    if has_google_connected:
        try:
            from caro.skills.calendar_view import calendar_view_skill
            from caro.tool_runner.runner import UserContext, get_tool_runner

            events = await calendar_view_skill(
                user_context=UserContext(user_id=current_user.id, tenant_id=current_user.tenant_id),
                runner=get_tool_runner(),
                db=db,
                days_ahead=2,
            )
            calendar_events = [asdict(e) for e in events]
        except Exception:
            # Calendar is best-effort: the briefing must render even if Google
            # is briefly unreachable or the token needs re-auth.
            logger.warning("briefing.calendar_fetch_failed", user_id=str(current_user.id))

    return Briefing(
        generated_at=datetime.now(UTC).isoformat(),
        greeting_name=_first_name(current_user.name),
        pending_count=len(pending_actions),
        pending_actions=pending_actions,
        calendar_events=calendar_events,
        profile_highlights=profile_highlights,
        has_google_connected=has_google_connected,
    )
