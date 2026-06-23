"""
IMAP/SMTP client helpers.

Known provider defaults — users can also supply custom host/port.
"""

from __future__ import annotations

from typing import Any

PROVIDER_DEFAULTS: dict[str, dict[str, Any]] = {
    "yahoo": {
        "imap_host": "imap.mail.yahoo.com",
        "imap_port": 993,
        "smtp_host": "smtp.mail.yahoo.com",
        "smtp_port": 587,
    },
    "icloud": {
        "imap_host": "imap.mail.me.com",
        "imap_port": 993,
        "smtp_host": "smtp.mail.me.com",
        "smtp_port": 587,
    },
    "fastmail": {
        "imap_host": "imap.fastmail.com",
        "imap_port": 993,
        "smtp_host": "smtp.fastmail.com",
        "smtp_port": 587,
    },
    "zoho": {
        "imap_host": "imap.zoho.eu",
        "imap_port": 993,
        "smtp_host": "smtp.zoho.eu",
        "smtp_port": 587,
    },
    # ProtonMail Bridge (local proxy)
    "proton": {
        "imap_host": "127.0.0.1",
        "imap_port": 1143,
        "smtp_host": "127.0.0.1",
        "smtp_port": 1025,
    },
}


def get_provider_defaults(provider_hint: str) -> dict[str, Any]:
    """Return IMAP/SMTP defaults for a known provider slug, or empty dict."""
    return PROVIDER_DEFAULTS.get(provider_hint.lower(), {})
