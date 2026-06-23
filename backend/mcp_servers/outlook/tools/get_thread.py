"""Get a full email thread (conversation) from Microsoft Graph."""

from __future__ import annotations

import os
from typing import Any

import httpx

_MOCK_THREAD = {
    "thread_id": "mock-thread-1",
    "messages": [
        {
            "id": "mock-outlook-1",
            "from": "boss@contoso.com",
            "subject": "Q2 Review",
            "date": "2026-05-25",
            "body": "Please review the Q2 numbers before Friday and share your analysis.",
        },
    ],
}

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


async def get_thread(
    params: dict[str, Any],
    access_token: str | None,
) -> dict[str, Any]:
    if os.environ.get("MOCK_OUTLOOK", "false").lower() == "true" or access_token is None:
        return _MOCK_THREAD

    message_id = params.get("message_id") or params.get("thread_id", "")
    async with httpx.AsyncClient() as client:
        # Get the conversation ID from the message
        msg_resp = await client.get(
            f"{GRAPH_BASE}/me/messages/{message_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"$select": "id,conversationId,from,subject,receivedDateTime,body"},
        )
        msg_resp.raise_for_status()
        msg = msg_resp.json()
        conv_id = msg.get("conversationId", "")

        # Get all messages in the conversation
        thread_resp = await client.get(
            f"{GRAPH_BASE}/me/messages",
            headers={"Authorization": f"Bearer {access_token}"},
            params={
                "$filter": f"conversationId eq '{conv_id}'",
                "$select": "id,from,subject,receivedDateTime,body",
                "$orderby": "receivedDateTime asc",
            },
        )
        thread_resp.raise_for_status()
        thread_data = thread_resp.json()

    messages = []
    for m in thread_data.get("value", []):
        messages.append(
            {
                "id": m["id"],
                "from": m.get("from", {}).get("emailAddress", {}).get("address", ""),
                "subject": m.get("subject", ""),
                "date": m.get("receivedDateTime", "")[:10],
                "body": m.get("body", {}).get("content", ""),
            }
        )
    return {"thread_id": conv_id, "messages": messages}
