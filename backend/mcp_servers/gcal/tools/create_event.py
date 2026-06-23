"""Google Calendar — create an event (WRITE_EXTERNAL, approval-gated)."""

from __future__ import annotations

import os
from typing import Any

from mcp_servers.gcal.tools._gtime import to_gtime as _to_gtime

_API = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


async def create_event(
    params: dict[str, Any],
    token: str | None,
) -> dict[str, Any]:
    """Create a calendar event. Called only after user approval."""
    if os.environ.get("MOCK_GCAL", "false").lower() == "true" or not token:
        return {"created": True, "mock": True, "title": params.get("title")}

    import httpx

    body: dict[str, Any] = {
        "summary": params.get("title", ""),
        "start": _to_gtime(params["start"]),
        "end": _to_gtime(params["end"]),
    }
    if params.get("description"):
        body["description"] = params["description"]
    if params.get("location"):
        body["location"] = params["location"]
    if params.get("attendees"):
        body["attendees"] = [{"email": a} for a in params["attendees"]]

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            _API,
            headers={"Authorization": f"Bearer {token}"},
            json=body,
        )
        resp.raise_for_status()
        data = resp.json()
        return {
            "created": True,
            "event_id": data.get("id"),
            "html_link": data.get("htmlLink", ""),
        }
