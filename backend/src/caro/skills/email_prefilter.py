"""
email_prefilter — cheap, deterministic noise filter run before the LLM analysis
in the proactive email monitor.

Returns True for emails that are almost certainly not worth a proactive nudge
(newsletters, automated notifications, no-reply senders), so we skip the LLM
call for them. Conservative by design: when in doubt, return False (let the LLM
decide).
"""

from __future__ import annotations

from typing import Any

# Sender patterns that almost always indicate automated / bulk mail.
_NOISE_SENDER_FRAGMENTS = (
    "no-reply",
    "noreply",
    "no_reply",
    "donotreply",
    "do-not-reply",
    "mailer-daemon",
    "notifications@",
    "notification@",
    "newsletter",
    "mailchimp",
    "sendgrid",
    "marketing@",
    "updates@",
    "automated@",
    "bounce",
    "postmaster@",
)

# Subject fragments typical of bulk / transactional noise.
_NOISE_SUBJECT_FRAGMENTS = (
    "unsubscribe",
    "newsletter",
    "verify your email",
    "password reset",
    "receipt",
    "order confirmation",
    "your invoice",
    "promotional",
    "% off",
    "sale ends",
)


def is_noise(email: dict[str, Any]) -> bool:
    """Return True if the email is clearly automated/bulk noise."""
    sender = str(email.get("from_", "")).lower()
    subject = str(email.get("subject", "")).lower()

    if any(frag in sender for frag in _NOISE_SENDER_FRAGMENTS):
        return True
    return any(frag in subject for frag in _NOISE_SUBJECT_FRAGMENTS)
