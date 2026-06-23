"""Gmail tool — send_email (WRITE_EXTERNAL).

This tool is NEVER called directly by the ToolRunner.
It is only registered so that when approved by the user via the Action Gate,
the ActionGateService calls runner._run() → this handler.
"""

from __future__ import annotations

import base64
import os
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any


def _normalize_body(body: str) -> str:
    """Turn literal escape sequences into real characters.

    LLMs often emit ``\\n`` (backslash + n) as visible text instead of a real
    newline, so the recipient sees ``\\n`` in the email. Email bodies never
    legitimately need a literal ``\\n``/``\\t``, so unescape them.
    """
    if "\\n" in body or "\\t" in body or "\\r" in body:
        body = body.replace("\\r\\n", "\n").replace("\\r", "\n")
        body = body.replace("\\n", "\n").replace("\\t", "\t")
    return body


async def send_email(
    params: dict[str, Any],
    credentials: Any,
) -> dict[str, Any]:
    """
    Send an email via Gmail API.
    Called ONLY after explicit user approval via ActionGateService.

    params:
      to: str
      subject: str
      body: str
      thread_id: str | None  (for replies)
      attachments: list[{filename, mime_type, content_b64}] | None
    """
    if os.environ.get("MOCK_GMAIL", "false").lower() == "true":
        return {
            "sent": True,
            "mock": True,
            "to": params.get("to"),
            "subject": params.get("subject"),
            "attachments": len(params.get("attachments") or []),
        }

    import asyncio

    import google_auth_httplib2  # type: ignore[import-untyped]
    import httplib2  # type: ignore[import-untyped]
    from googleapiclient.discovery import build  # type: ignore[import-untyped]

    to = params["to"]
    subject = params["subject"]
    body = _normalize_body(params["body"])
    thread_id = params.get("thread_id")
    attachments = params.get("attachments") or []

    msg: Any
    if attachments:
        msg = MIMEMultipart()
        msg.attach(MIMEText(body, _charset="utf-8"))
        for att in attachments:
            maintype, _, subtype = str(att.get("mime_type", "application/octet-stream")).partition(
                "/"
            )
            part = MIMEBase(maintype or "application", subtype or "octet-stream")
            part.set_payload(base64.b64decode(att["content_b64"]))
            from email.encoders import encode_base64

            encode_base64(part)
            part.add_header(
                "Content-Disposition",
                "attachment",
                filename=att.get("filename", "allegato"),
            )
            msg.attach(part)
    else:
        msg = MIMEText(body, _charset="utf-8")
    msg["to"] = to
    msg["subject"] = subject

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    payload: dict[str, Any] = {"raw": raw}
    if thread_id:
        payload["threadId"] = thread_id

    # google.oauth2.credentials.Credentials (google-auth) does NOT have .authorize().
    # Use google_auth_httplib2.AuthorizedHttp as the bridge to the httplib2 transport.
    # Run in a thread to avoid blocking the asyncio event loop.
    http = google_auth_httplib2.AuthorizedHttp(credentials, http=httplib2.Http(timeout=30))
    service = build("gmail", "v1", http=http)
    request = service.users().messages().send(userId="me", body=payload)
    sent = await asyncio.to_thread(request.execute)
    return {"sent": True, "message_id": sent.get("id")}
