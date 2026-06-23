"""Send email via SMTP. WRITE_EXTERNAL — only called after approval."""

from __future__ import annotations

import base64
import os
from email.encoders import encode_base64
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any

import aiosmtplib

_MOCK_SENT: dict[str, Any] = {"sent": True, "mock": True}


async def send_email(
    params: dict[str, Any],
    creds: dict[str, Any] | None,
) -> dict[str, Any]:
    if os.environ.get("MOCK_IMAP", "false").lower() == "true" or creds is None:
        return {**_MOCK_SENT, "to": params.get("to"), "subject": params.get("subject")}

    smtp_host = creds["smtp_host"]
    smtp_port = int(creds.get("smtp_port", 587))
    username = creds["username"]
    password = creds["password"]

    attachments = params.get("attachments") or []
    # "mixed" when there are file parts, otherwise a simple alternative body.
    msg = MIMEMultipart("mixed" if attachments else "alternative")
    msg["From"] = username
    msg["To"] = params["to"]
    msg["Subject"] = params.get("subject", "")
    if cc := params.get("cc"):
        msg["Cc"] = cc if isinstance(cc, str) else ", ".join(cc)
    msg.attach(MIMEText(params.get("body", ""), "plain", "utf-8"))
    for att in attachments:
        maintype, _, subtype = str(att.get("mime_type", "application/octet-stream")).partition("/")
        part = MIMEBase(maintype or "application", subtype or "octet-stream")
        part.set_payload(base64.b64decode(att["content_b64"]))
        encode_base64(part)
        part.add_header(
            "Content-Disposition", "attachment", filename=att.get("filename", "allegato")
        )
        msg.attach(part)

    await aiosmtplib.send(
        msg,
        hostname=smtp_host,
        port=smtp_port,
        username=username,
        password=password,
        start_tls=True,
    )
    return {"sent": True, "to": params["to"], "subject": params.get("subject")}
