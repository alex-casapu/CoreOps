"""Google Calendar — move/reschedule an event (WRITE_EXTERNAL, approval-gated)."""

from __future__ import annotations

import os
from typing import Any

from mcp_servers.gcal.tools._gtime import to_gtime as _to_gtime

_API = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


async def move_event(
    params: dict[str, Any],
    token: str | None,
) -> dict[str, Any]:
    """Change an event's start/end. Called only after user approval."""
    event_id = params.get("event_id") or params.get("id", "")
    if os.environ.get("MOCK_GCAL", "false").lower() == "true" or not token:
        return {"moved": True, "mock": True, "event_id": event_id}

    import httpx

    patch: dict[str, Any] = {}
    if params.get("start"):
        patch["start"] = _to_gtime(params["start"])
    if params.get("end"):
        patch["end"] = _to_gtime(params["end"])

    async with httpx.AsyncClient() as client:
        resp = await client.patch(
            f"{_API}/{event_id}",
            headers={"Authorization": f"Bearer {token}"},
            json=patch,
        )
        resp.raise_for_status()
        data = resp.json()
        return {"moved": True, "event_id": data.get("id")}
