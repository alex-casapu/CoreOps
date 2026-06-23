"""Gmail tool — mark_read (WRITE_INTERNAL).

Removes the UNREAD label from a message so it stops resurfacing as new on every
monitor run. Internal mailbox state change — no external side effect, no approval
gate.
"""

from __future__ import annotations

import os
from typing import Any


async def mark_read(
    params: dict[str, Any],
    credentials: Any,
) -> dict[str, Any]:
    message_id = params.get("message_id") or params.get("id") or ""
    if not message_id:
        return {"ok": False, "error": "message_id required"}

    if os.environ.get("MOCK_GMAIL", "false").lower() == "true":
        return {"ok": True, "id": message_id, "mock": True}

    import asyncio

    import google_auth_httplib2  # type: ignore[import-untyped]
    import httplib2  # type: ignore[import-untyped]
    from googleapiclient.discovery import build  # type: ignore[import-untyped]

    http = google_auth_httplib2.AuthorizedHttp(credentials, http=httplib2.Http(timeout=30))
    service = build("gmail", "v1", http=http)

    await asyncio.to_thread(
        service.users()
        .messages()
        .modify(userId="me", id=message_id, body={"removeLabelIds": ["UNREAD"]})
        .execute
    )
    return {"ok": True, "id": message_id}
