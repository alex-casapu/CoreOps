"""Google Calendar — delete an event (WRITE_EXTERNAL, approval-gated)."""

from __future__ import annotations

import os
from typing import Any

_API = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


async def delete_event(
    params: dict[str, Any],
    token: str | None,
) -> dict[str, Any]:
    """Delete an event by its id. Called only after user approval."""
    event_id = params.get("event_id") or params.get("id", "")
    if os.environ.get("MOCK_GCAL", "false").lower() == "true" or not token:
        return {"deleted": True, "mock": True, "event_id": event_id}

    import httpx

    async with httpx.AsyncClient() as client:
        resp = await client.delete(
            f"{_API}/{event_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        # 410 = already deleted → treat as success (idempotent)
        if resp.status_code not in (200, 204, 410):
            resp.raise_for_status()
        return {"deleted": True, "event_id": event_id}
