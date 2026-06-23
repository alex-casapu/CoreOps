"""Slack — send a message (WRITE_EXTERNAL, always goes through PendingAction gate)."""

from __future__ import annotations

from typing import Any


async def send_message(
    params: dict[str, Any],
    token: str | None,
) -> dict[str, Any]:
    """
    Post a message to a Slack channel.

    This handler is only called after user approval via PendingAction.
    Params: {"channel": "#general", "text": "Hello team!"}
    """
    if not token:
        return {"ok": False, "error": "no_token"}

    import httpx

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            "https://slack.com/api/chat.postMessage",
            headers={"Authorization": f"Bearer {token}"},
            json={"channel": params.get("channel", ""), "text": params.get("text", "")},
        )
        resp.raise_for_status()
        return resp.json()  # type: ignore[no-any-return]
