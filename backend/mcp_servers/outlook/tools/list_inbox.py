"""List recent inbox messages via Microsoft Graph API."""

from __future__ import annotations

import os
from typing import Any

import httpx

_MOCK_INBOX = [
    {
        "id": "mock-outlook-1",
        "from": "boss@contoso.com",
        "subject": "Q2 Review",
        "date": "2026-05-25",
        "snippet": "Please review the Q2 numbers before Friday.",
        "unread": True,
    },
    {
        "id": "mock-outlook-2",
        "from": "team@contoso.com",
        "subject": "Team sync tomorrow",
        "date": "2026-05-24",
        "snippet": "Reminder: team sync at 10am.",
        "unread": False,
    },
]

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


async def list_inbox(
    params: dict[str, Any],
    access_token: str | None,
) -> list[dict[str, Any]]:
    if os.environ.get("MOCK_OUTLOOK", "false").lower() == "true" or access_token is None:
        return _MOCK_INBOX

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{GRAPH_BASE}/me/messages",
            headers={"Authorization": f"Bearer {access_token}"},
            params={
                "$top": params.get("limit", 20),
                "$select": "id,from,subject,receivedDateTime,bodyPreview,isRead",
                "$orderby": "receivedDateTime desc",
                "$filter": "parentFolderId eq 'inbox'",
            },
        )
        resp.raise_for_status()
        data = resp.json()

    messages = []
    for m in data.get("value", []):
        messages.append(
            {
                "id": m["id"],
                "from": m.get("from", {}).get("emailAddress", {}).get("address", ""),
                "subject": m.get("subject", ""),
                "date": m.get("receivedDateTime", "")[:10],
                "snippet": m.get("bodyPreview", "")[:200],
                "unread": not m.get("isRead", True),
            }
        )
    return messages
