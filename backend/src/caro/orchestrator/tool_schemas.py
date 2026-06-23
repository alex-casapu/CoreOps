"""
OpenAI-compatible JSON tool schemas for the ReAct orchestrator.

These are passed directly to chat_with_tools() so the LLM can decide
which tools to call — replacing the old keyword-routing approach.

Design principles:
- READ tools return data directly (safe, no approval needed)
- WRITE tools always return a receipt with status="pending_approval"
  so the LLM is grounded in what actually happened and cannot say
  "I sent it" when only a draft was created.
- Tool names follow <domain>_<action> convention.
"""

from __future__ import annotations

# ── Schema definitions ────────────────────────────────────────────────────────

EMAIL_READ_INBOX = {
    "type": "function",
    "function": {
        "name": "email_read_inbox",
        "description": (
            "Read and triage today's inbox. Returns a list of emails with "
            "sender, subject, snippet, and priority. Use when the user wants "
            "to check, read, or get a summary of their email."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "date_range": {
                    "type": "string",
                    "enum": ["today", "this_week"],
                    "description": "Time window to fetch. Defaults to 'today'.",
                },
            },
            "required": [],
        },
    },
}

EMAIL_SEND = {
    "type": "function",
    "function": {
        "name": "email_send",
        "description": (
            "Draft and stage an email for the user's approval. "
            "IMPORTANT: This does NOT send immediately — it creates a draft "
            "that the user must approve before it is sent. "
            "The response will include status='pending_approval' and the draft content. "
            "Always tell the user the draft is ready for their review."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "to": {
                    "type": "string",
                    "description": "Recipient email address.",
                },
                "subject": {
                    "type": "string",
                    "description": "Email subject line.",
                },
                "body": {
                    "type": "string",
                    "description": "Full email body text.",
                },
                "thread_id": {
                    "type": "string",
                    "description": "Optional. Thread ID for replies.",
                },
            },
            "required": ["to", "subject", "body"],
        },
    },
}

CALENDAR_READ = {
    "type": "function",
    "function": {
        "name": "calendar_read",
        "description": (
            "Read calendar events for a given time range. Returns events with "
            "title, start/end time, attendees, and location."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "time_min": {
                    "type": "string",
                    "description": "ISO 8601 start datetime, e.g. '2026-05-30T00:00:00'.",
                },
                "time_max": {
                    "type": "string",
                    "description": "ISO 8601 end datetime.",
                },
            },
            "required": [],
        },
    },
}

CALENDAR_CREATE = {
    "type": "function",
    "function": {
        "name": "calendar_create",
        "description": (
            "Stage a new calendar event for user approval. "
            "IMPORTANT: Does NOT create the event immediately — creates a draft "
            "that the user must approve. Response includes status='pending_approval'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Event title."},
                "start": {
                    "type": "string",
                    "description": "ISO 8601 start datetime.",
                },
                "end": {
                    "type": "string",
                    "description": "ISO 8601 end datetime.",
                },
                "attendees": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of attendee email addresses.",
                },
                "description": {
                    "type": "string",
                    "description": "Optional event description or agenda.",
                },
                "location": {
                    "type": "string",
                    "description": "Optional location or video call link.",
                },
            },
            "required": ["title", "start", "end"],
        },
    },
}

SLACK_READ = {
    "type": "function",
    "function": {
        "name": "slack_read",
        "description": (
            "Read recent Slack messages. Returns messages with channel, sender, and text."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Max number of messages to return (default 15).",
                },
            },
            "required": [],
        },
    },
}

SLACK_SEND = {
    "type": "function",
    "function": {
        "name": "slack_send",
        "description": (
            "Stage a Slack message for user approval. "
            "Does NOT send immediately — creates a draft for review. "
            "Response includes status='pending_approval'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "channel": {"type": "string", "description": "Channel name or ID."},
                "text": {"type": "string", "description": "Message text."},
            },
            "required": ["channel", "text"],
        },
    },
}

MEMORY_SAVE = {
    "type": "function",
    "function": {
        "name": "memory_save",
        "description": (
            "Store an explicit fact, reminder, or preference in the user's long-term memory. "
            "Use when the user says 'remember that', 'note that', or gives explicit information "
            "they want recalled later."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "key": {
                    "type": "string",
                    "description": "Short identifier for the fact, e.g. 'preferred_meeting_time'.",
                },
                "value": {
                    "type": "string",
                    "description": "The fact or value to store.",
                },
            },
            "required": ["key", "value"],
        },
    },
}

# ── Provider → available schemas ──────────────────────────────────────────────

_PROVIDER_SCHEMAS: dict[str, list[dict]] = {
    "gmail": [EMAIL_READ_INBOX, EMAIL_SEND],
    "outlook": [EMAIL_READ_INBOX, EMAIL_SEND, CALENDAR_READ, CALENDAR_CREATE],
    "imap": [EMAIL_READ_INBOX],
    "google": [EMAIL_READ_INBOX, EMAIL_SEND, CALENDAR_READ, CALENDAR_CREATE],
    "gcal": [CALENDAR_READ, CALENDAR_CREATE],
    "slack": [SLACK_READ, SLACK_SEND],
}

# Always available regardless of connectors
_ALWAYS_SCHEMAS = [MEMORY_SAVE]


def get_tool_schemas(connected_providers: list[str]) -> list[dict]:
    """
    Return OpenAI-compatible tool schemas for the user's active connectors.
    Passed directly to chat_with_tools() so the LLM natively decides what to call.
    """
    schemas: list[dict] = list(_ALWAYS_SCHEMAS)
    seen_names: set[str] = {s["function"]["name"] for s in schemas}

    for provider in connected_providers:
        provider_str = str(provider.value if hasattr(provider, "value") else provider)
        for schema in _PROVIDER_SCHEMAS.get(provider_str, []):
            name = schema["function"]["name"]
            if name not in seen_names:
                schemas.append(schema)
                seen_names.add(name)

    return schemas
