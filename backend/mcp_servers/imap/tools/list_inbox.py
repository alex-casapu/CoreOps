"""List recent inbox messages via IMAP."""

from __future__ import annotations

import email as _email
import os
from typing import Any

import aioimaplib

_MOCK_INBOX = [
    {
        "id": "1",
        "from": "friend@example.com",
        "subject": "Lunch tomorrow?",
        "date": "2026-05-25",
        "snippet": "Are you free for lunch tomorrow around noon?",
        "unread": True,
    },
    {
        "id": "2",
        "from": "newsletter@news.com",
        "subject": "Weekly digest",
        "date": "2026-05-24",
        "snippet": "Your weekly news digest is ready.",
        "unread": False,
    },
]


async def list_inbox(
    params: dict[str, Any],
    creds: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    if os.environ.get("MOCK_IMAP", "false").lower() == "true" or creds is None:
        return _MOCK_INBOX

    host = creds["imap_host"]
    port = int(creds.get("imap_port", 993))
    username = creds["username"]
    password = creds["password"]
    limit = int(params.get("limit", 20))

    client = aioimaplib.IMAP4_SSL(host=host, port=port)
    await client.wait_hello_from_server()
    await client.login(username, password)
    await client.select("INBOX")

    _, data = await client.search("ALL")
    msg_ids = data[0].split()
    # Take the last `limit` messages (most recent)
    msg_ids = msg_ids[-limit:][::-1]

    results = []
    for uid in msg_ids:
        _, fetch_data = await client.fetch(uid, "(RFC822.HEADER FLAGS)")
        if not fetch_data or fetch_data[0] is None:
            continue
        # find the bytes part
        raw = next(
            (part for part in fetch_data if isinstance(part, bytes) and len(part) > 10),
            None,
        )
        if raw is None:
            continue
        msg = _email.message_from_bytes(raw)
        flags_line = next(
            (part.decode() for part in fetch_data if isinstance(part, bytes) and b"FLAGS" in part),
            "",
        )
        unread = "\\Seen" not in flags_line
        results.append(
            {
                "id": uid.decode() if isinstance(uid, bytes) else str(uid),
                "from": msg.get("From", ""),
                "subject": msg.get("Subject", ""),
                "date": msg.get("Date", "")[:16],
                "snippet": "",  # headers only — body fetched in get_thread
                "unread": unread,
            }
        )

    await client.logout()
    return results
