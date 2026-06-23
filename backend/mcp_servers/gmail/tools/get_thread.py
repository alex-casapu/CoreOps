"""Gmail tool — get_thread (READ_ONLY)."""

from __future__ import annotations

import os
from typing import Any

_MOCK_THREADS: dict[str, dict[str, Any]] = {
    "thread-001": {
        "thread_id": "thread-001",
        "subject": "Riunione domani alle 10",
        "messages": [
            {
                "id": "mock-001",
                "from": "mario.rossi@example.com",
                "body": "Ciao, confermo la riunione di domani alle 10. Ci vediamo in ufficio.",
                "date": "2026-05-25T09:00:00Z",
            }
        ],
    },
    "thread-002": {
        "thread_id": "thread-002",
        "subject": "Proposta contratto Q3",
        "messages": [
            {
                "id": "mock-002",
                "from": "luca.bianchi@partner.com",
                "body": (
                    "In allegato la bozza del contratto per Q3. "
                    "Potresti darci una risposta entro venerdì?"
                ),
                "date": "2026-05-25T08:30:00Z",
            }
        ],
    },
}


def _extract_body(payload: dict[str, Any]) -> str:
    """Extract the plain-text body from a Gmail message payload.

    Robust to: non-multipart messages (body in payload.body.data), nested
    multipart parts, and HTML-only messages (tags stripped as a fallback).
    The old version only looked at top-level text/plain parts, so simple
    single-part emails came back empty.
    """
    import base64
    import re

    def _decode(data: str) -> str:
        return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")

    plain: str = ""
    html: str = ""

    def _walk(part: dict[str, Any]) -> None:
        nonlocal plain, html
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime == "text/plain" and not plain:
            plain = _decode(data)
        elif data and mime == "text/html" and not html:
            html = _decode(data)
        for sub in part.get("parts", []) or []:
            _walk(sub)

    _walk(payload)

    if plain.strip():
        return plain
    if html.strip():
        return re.sub(r"<[^>]+>", " ", html)
    # Last resort: a single-part message stores its body directly on payload.
    data = payload.get("body", {}).get("data")
    return _decode(data) if data else ""


async def get_thread(
    params: dict[str, Any],
    credentials: Any,
) -> dict[str, Any]:
    """Fetch a full email thread by thread_id."""
    thread_id = params.get("thread_id", "")

    if os.environ.get("MOCK_GMAIL", "false").lower() == "true":
        return _MOCK_THREADS.get(thread_id, {"thread_id": thread_id, "messages": []})

    import asyncio

    import google_auth_httplib2  # type: ignore[import-untyped]
    import httplib2  # type: ignore[import-untyped]
    from googleapiclient.discovery import build  # type: ignore[import-untyped]

    # google.oauth2.credentials.Credentials (google-auth) does NOT have .authorize().
    # Use google_auth_httplib2.AuthorizedHttp as the bridge to the httplib2 transport.
    http = google_auth_httplib2.AuthorizedHttp(credentials, http=httplib2.Http(timeout=30))
    service = build("gmail", "v1", http=http)

    response = await asyncio.to_thread(
        service.users().threads().get(userId="me", id=thread_id).execute
    )

    messages = []
    for msg in response.get("messages", []):
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        body = _extract_body(msg.get("payload", {}))
        messages.append(
            {
                "id": msg["id"],
                "from": headers.get("From", ""),
                "body": body[:2000],
                "date": headers.get("Date", ""),
            }
        )

    return {
        "thread_id": thread_id,
        "subject": "",
        "messages": messages,
    }
