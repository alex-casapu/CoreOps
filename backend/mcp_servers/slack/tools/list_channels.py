"""Slack — list channels."""

from __future__ import annotations

import os
from typing import Any

MOCK_CHANNELS: list[dict[str, Any]] = [
    {"id": "C001", "name": "general"},
    {"id": "C002", "name": "engineering"},
    {"id": "C003", "name": "random"},
]


async def list_channels(
    params: dict[str, Any],
    token: str | None,
) -> list[dict[str, Any]]:
    """Return a list of Slack channels."""
    if os.environ.get("MOCK_SLACK", "false").lower() == "true" or not token:
        return MOCK_CHANNELS

    import httpx

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            "https://slack.com/api/conversations.list",
            headers={"Authorization": f"Bearer {token}"},
            params={"types": "public_channel,private_channel", "limit": 20},
        )
        resp.raise_for_status()
        data = resp.json()
        return [{"id": c["id"], "name": c["name"]} for c in data.get("channels", [])]
