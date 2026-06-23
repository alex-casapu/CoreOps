"""Google Calendar — get a single event by id (READ_ONLY)."""

from __future__ import annotations

import os
from typing import Any

_API = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


async def get_event(
    params: dict[str, Any],
    token: str | None,
) -> dict[str, Any]:
    """Fetch one event by its id."""
    event_id = params.get("event_id") or params.get("id", "")
    if os.environ.get("MOCK_GCAL", "false").lower() == "true" or not token:
        return {"id": event_id, "title": "Mock event", "mock": True}

    import httpx

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_API}/{event_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        e = resp.json()
        return {
            "id": e["id"],
            "title": e.get("summary", "(Senza titolo)"),
            "start": e["start"].get("dateTime", e["start"].get("date", "")),
            "end": e["end"].get("dateTime", e["end"].get("date", "")),
            "attendees": [a.get("email", "") for a in e.get("attendees", [])],
            "location": e.get("location", ""),
            "description": e.get("description", ""),
        }
