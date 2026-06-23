"""Fetch a full email by UID via IMAP."""

from __future__ import annotations

import email as _email
import os
from typing import Any

import aioimaplib

_MOCK_THREAD = {
    "thread_id": "1",
    "messages": [
        {
            "id": "1",
            "from": "friend@example.com",
            "subject": "Lunch tomorrow?",
            "date": "2026-05-25",
            "body": "Are you free for lunch tomorrow around noon? Let me know!",
        }
    ],
}


def _decode_body(msg: _email.message.Message) -> str:
    """Extract plaintext body from a MIME message."""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True)
                charset = part.get_content_charset() or "utf-8"
                return payload.decode(charset, errors="replace") if payload else ""
    else:
        payload = msg.get_payload(decode=True)
        charset = msg.get_content_charset() or "utf-8"
        return payload.decode(charset, errors="replace") if payload else ""
    return ""


async def get_thread(
    params: dict[str, Any],
    creds: dict[str, Any] | None,
) -> dict[str, Any]:
    if os.environ.get("MOCK_IMAP", "false").lower() == "true" or creds is None:
        return _MOCK_THREAD

    uid = str(params.get("message_id") or params.get("thread_id", "1"))
    host = creds["imap_host"]
    port = int(creds.get("imap_port", 993))
    username = creds["username"]
    password = creds["password"]

    client = aioimaplib.IMAP4_SSL(host=host, port=port)
    await client.wait_hello_from_server()
    await client.login(username, password)
    await client.select("INBOX")

    _, fetch_data = await client.fetch(uid, "(RFC822)")
    raw = next(
        (part for part in fetch_data if isinstance(part, bytes) and len(part) > 50),
        None,
    )
    await client.logout()

    if raw is None:
        return {"thread_id": uid, "messages": []}

    msg = _email.message_from_bytes(raw)
    return {
        "thread_id": uid,
        "messages": [
            {
                "id": uid,
                "from": msg.get("From", ""),
                "subject": msg.get("Subject", ""),
                "date": msg.get("Date", "")[:16],
                "body": _decode_body(msg),
            }
        ],
    }
