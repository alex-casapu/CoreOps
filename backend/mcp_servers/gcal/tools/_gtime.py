"""Shared Google Calendar time helpers."""

from __future__ import annotations

import os

# Default IANA timezone used when the LLM supplies a naive dateTime (no offset).
DEFAULT_TZ = os.environ.get("CALENDAR_TZ", "Europe/Rome")


def to_gtime(value: str) -> dict[str, str]:
    """Map an ISO string to a Google start/end object.

    All-day events use ``date`` (YYYY-MM-DD); timed events use ``dateTime``.
    A naive dateTime (no ``Z`` and no ``+HH:MM``/``-HH:MM`` offset) gets an
    explicit ``timeZone`` — Google rejects naive dateTimes otherwise
    ("Missing time zone definition").
    """
    if len(value) == 10 and value.count("-") == 2:
        return {"date": value}
    has_offset = value.endswith("Z") or "+" in value[10:] or "-" in value[11:]
    if has_offset:
        return {"dateTime": value}
    return {"dateTime": value, "timeZone": DEFAULT_TZ}
