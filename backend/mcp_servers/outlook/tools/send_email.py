"""Send email via Microsoft Graph API. WRITE_EXTERNAL — only called after approval."""

from __future__ import annotations

import os
from typing import Any

import httpx

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


async def send_email(
    params: dict[str, Any],
    access_token: str | None,
) -> dict[str, Any]:
    if os.environ.get("MOCK_OUTLOOK", "false").lower() == "true" or access_token is None:
        return {
            "sent": True,
            "mock": True,
            "to": params.get("to"),
            "subject": params.get("subject"),
        }

    payload: dict[str, Any] = {
        "message": {
            "subject": params.get("subject", ""),
            "body": {"contentType": "Text", "content": params.get("body", "")},
            "toRecipients": [{"emailAddress": {"address": params["to"]}}],
        },
        "saveToSentItems": True,
    }
    if cc := params.get("cc"):
        payload["message"]["ccRecipients"] = [
            {"emailAddress": {"address": a}} for a in (cc if isinstance(cc, list) else [cc])
        ]
    if attachments := (params.get("attachments") or []):
        payload["message"]["attachments"] = [
            {
                "@odata.type": "#microsoft.graph.fileAttachment",
                "name": att.get("filename", "allegato"),
                "contentType": att.get("mime_type", "application/octet-stream"),
                "contentBytes": att["content_b64"],
            }
            for att in attachments
        ]

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{GRAPH_BASE}/me/sendMail",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        resp.raise_for_status()

    return {"sent": True, "to": params["to"], "subject": params.get("subject")}
