"""Google Calendar — list upcoming events."""

from __future__ import annotations

import os
from typing import Any

MOCK_EVENTS: list[dict[str, Any]] = [
    {
        "id": "evt-001",
        "title": "Weekly standup",
        "start": "2026-05-26T10:00:00Z",
        "end": "2026-05-26T10:30:00Z",
        "attendees": [],
    },
    {
        "id": "evt-002",
        "title": "Product review",
        "start": "2026-05-27T14:00:00Z",
        "end": "2026-05-27T15:00:00Z",
        "attendees": ["alice@example.com"],
    },
]


async def list_events(
    params: dict[str, Any],
    token: str | None,
) -> list[dict[str, Any]]:
    """Return upcoming calendar events."""
    if os.environ.get("MOCK_GCAL", "false").lower() == "true" or not token:
        return MOCK_EVENTS

    from datetime import UTC, datetime

    import httpx

    # Google requires a valid RFC3339 timeMin when orderBy=startTime; default to
    # "now" so an empty/missing value doesn't trigger a 400.
    time_min = params.get("time_min") or datetime.now(UTC).isoformat()

    query: dict[str, Any] = {
        "maxResults": params.get("max_results", 10),
        "orderBy": "startTime",
        "singleEvents": "true",
        "timeMin": time_min,
    }
    if params.get("time_max"):
        query["timeMax"] = params["time_max"]

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            "https://www.googleapis.com/calendar/v3/calendars/primary/events",
            headers={"Authorization": f"Bearer {token}"},
            params=query,
        )
        resp.raise_for_status()
        data = resp.json()
        return [
            {
                "id": e["id"],
                "title": e.get("summary", "(Senza titolo)"),
                "start": e["start"].get("dateTime", e["start"].get("date", "")),
                "end": e["end"].get("dateTime", e["end"].get("date", "")),
                "attendees": [a.get("email", "") for a in e.get("attendees", [])],
                "location": e.get("location", ""),
            }
            for e in data.get("items", [])
        ]
