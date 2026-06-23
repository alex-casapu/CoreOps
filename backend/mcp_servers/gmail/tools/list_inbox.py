"""Gmail tool — list_inbox (READ_ONLY)."""

from __future__ import annotations

import os
from datetime import date
from typing import Any

_MOCK_INBOX = [
    {
        "id": "mock-001",
        "thread_id": "thread-001",
        "from": "mario.rossi@example.com",
        "subject": "Riunione domani alle 10",
        "snippet": "Confermo la riunione di domani mattina...",
        "date": str(date.today()),
        "unread": True,
    },
    {
        "id": "mock-002",
        "thread_id": "thread-002",
        "from": "luca.bianchi@partner.com",
        "subject": "Proposta contratto Q3",
        "snippet": "In allegato trovi la bozza del contratto...",
        "date": str(date.today()),
        "unread": True,
    },
    {
        "id": "mock-003",
        "thread_id": "thread-003",
        "from": "newsletter@medium.com",
        "subject": "Top stories for you",
        "snippet": "This week in tech...",
        "date": str(date.today()),
        "unread": False,
    },
]


async def list_inbox(
    params: dict[str, Any],
    credentials: Any,
) -> list[dict[str, Any]]:
    """
    Fetch inbox emails for today (or a given date_range).
    Returns a list of email summaries.

    In MOCK_GMAIL mode, returns static fixture data.
    """
    if os.environ.get("MOCK_GMAIL", "false").lower() == "true":
        return _MOCK_INBOX

    import asyncio

    import google_auth_httplib2  # type: ignore[import-untyped]
    import httplib2  # type: ignore[import-untyped]
    from googleapiclient.discovery import build  # type: ignore[import-untyped]

    date_range = params.get("date_range", "today")
    if date_range == "today":
        query = f"after:{date.today().strftime('%Y/%m/%d')} in:inbox"
    else:
        query = f"in:inbox {date_range}"

    # google.oauth2.credentials.Credentials (google-auth) does NOT have .authorize().
    # Use google_auth_httplib2.AuthorizedHttp as the bridge to the httplib2 transport.
    http = google_auth_httplib2.AuthorizedHttp(credentials, http=httplib2.Http(timeout=30))
    service = build("gmail", "v1", http=http)

    response = await asyncio.to_thread(
        service.users().messages().list(userId="me", q=query, maxResults=20).execute
    )
    messages = response.get("messages", [])

    emails = []
    for msg in messages:
        detail = await asyncio.to_thread(
            service.users().messages().get(userId="me", id=msg["id"], format="metadata").execute
        )
        headers = {h["name"]: h["value"] for h in detail.get("payload", {}).get("headers", [])}
        emails.append(
            {
                "id": msg["id"],
                "thread_id": detail.get("threadId", ""),
                "from": headers.get("From", ""),
                "subject": headers.get("Subject", "(no subject)"),
                "snippet": detail.get("snippet", ""),
                "date": headers.get("Date", ""),
                "unread": "UNREAD" in detail.get("labelIds", []),
            }
        )
    return emails
