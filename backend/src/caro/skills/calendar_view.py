"""
calendar_view skill — read upcoming Google Calendar events for the briefing /
the calendar_read tool.

Returns lightweight EventView objects (the orchestrator's _calendar_read reads
.title / .start / .end / .attendees / .location). The module shipped missing a
definition the orchestrator imports, so this provides it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from caro.mcp_clients.gcal_client import _get_access_token
from caro.tool_runner.runner import ToolRunner, UserContext

logger = structlog.get_logger(__name__)


@dataclass
class EventView:
    id: str
    title: str
    start: str
    end: str
    attendees: list[str] = field(default_factory=list)
    location: str = ""


async def calendar_view_skill(
    user_context: UserContext,
    runner: ToolRunner,
    db: AsyncSession,
    days_ahead: int = 7,
) -> list[EventView]:
    """Return calendar events from now through `days_ahead` days, sorted by start."""
    from mcp_servers.gcal.tools.list_events import list_events  # type: ignore[import-not-found]

    token = await _get_access_token(db, user_context.user_id, user_context.tenant_id)

    now = datetime.now(UTC)
    raw = await list_events(
        {
            "time_min": now.isoformat(),
            "time_max": (now + timedelta(days=days_ahead)).isoformat(),
            "max_results": 25,
        },
        token,
    )

    return [
        EventView(
            id=e.get("id", ""),
            title=e.get("title", "(Senza titolo)"),
            start=e.get("start", ""),
            end=e.get("end", ""),
            attendees=e.get("attendees", []),
            location=e.get("location", ""),
        )
        for e in raw
    ]
