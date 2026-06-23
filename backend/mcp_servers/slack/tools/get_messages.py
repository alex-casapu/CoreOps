"""Slack — get recent messages from a channel or across all channels."""

from __future__ import annotations

import os
from typing import Any

MOCK_MESSAGES: list[dict[str, Any]] = [
    {
        "channel": "general",
        "user": "U001",
        "text": "Ciao a tutti! Riunione domani alle 10.",
        "ts": "1716700000.000100",
    },
    {
        "channel": "engineering",
        "user": "U002",
        "text": "Ho pushato la fix per il bug del deploy.",
        "ts": "1716699000.000200",
    },
]


async def get_messages(
    params: dict[str, Any],
    token: str | None,
) -> list[dict[str, Any]]:
    """
    Return recent messages from Slack.

    params:
        channel_id: (optional) specific channel ID; if omitted fetches from
                    the first few joined channels
        limit:      max messages per channel (default 10)
    """
    if os.environ.get("MOCK_SLACK", "false").lower() == "true" or not token:
        return MOCK_MESSAGES

    import httpx

    limit = int(params.get("limit", 10))
    channel_id: str | None = params.get("channel_id")

    async with httpx.AsyncClient() as client:
        headers = {"Authorization": f"Bearer {token}"}

        if channel_id:
            channel_ids = [channel_id]
        else:
            # Fetch the user's joined channels (im + public + private)
            ch_resp = await client.get(
                "https://slack.com/api/conversations.list",
                headers=headers,
                params={
                    "types": "public_channel,private_channel,im",
                    "exclude_archived": "true",
                    "limit": 5,
                },
            )
            ch_resp.raise_for_status()
            ch_data = ch_resp.json()
            channel_ids = [c["id"] for c in ch_data.get("channels", [])]

        messages: list[dict[str, Any]] = []
        for cid in channel_ids:
            hist_resp = await client.get(
                "https://slack.com/api/conversations.history",
                headers=headers,
                params={"channel": cid, "limit": limit},
            )
            if not hist_resp.is_success:
                continue
            hist_data = hist_resp.json()
            if not hist_data.get("ok"):
                continue
            for msg in hist_data.get("messages", []):
                if msg.get("type") == "message" and msg.get("text"):
                    messages.append(
                        {
                            "channel_id": cid,
                            "user": msg.get("user", "unknown"),
                            "text": msg["text"],
                            "ts": msg.get("ts", ""),
                        }
                    )

        # Most recent first
        messages.sort(key=lambda m: m.get("ts", ""), reverse=True)
        return messages[:limit]
