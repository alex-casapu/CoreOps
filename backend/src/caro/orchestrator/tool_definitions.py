"""
Tool definitions — connector-aware capability descriptions for the LLM system prompt.

The LLM sees only the tools corresponding to the user's active connectors.
This keeps the system prompt lean and prevents the model from suggesting
actions the user cannot take (e.g. "check your email" when no email account
is connected).

Note: Caro uses skill-dispatch (not OpenAI-style function calling), so
"tool definitions" here are human-readable capability descriptions injected
into the system prompt, not JSON schemas.
"""

from __future__ import annotations

# Always-available capabilities (no connector required)
_ALWAYS_AVAILABLE = """\
- **memory_note**: Store an explicit fact or reminder in long-term memory
- **web_search / http_request**: Fetch information from the web or any HTTP API
- **python_exec**: Run a Python snippet (data processing, calculations, etc.)
- **subagent_analysis**: Delegate a complex multi-step data analysis to a subordinate \
agent (READ-ONLY access, max 5 tool calls). Use for tasks like "analyse all emails from \
this week and suggest what to delegate"."""

# Per-provider capability descriptions
_PROVIDER_TOOLS: dict[str, str] = {
    "gmail": "- **email_read**: Read inbox, search threads, and fetch email content (Gmail)",
    "outlook": (
        "- **email_read**: Read inbox, search threads, and fetch email content (Outlook)\n"
        "- **calendar_read**: Read calendar events and availability (Outlook)\n"
        "- **calendar_create**: Create or update calendar events (Outlook)"
    ),
    "imap": "- **email_read**: Read inbox and fetch email content (IMAP)",
    "gcal": (
        "- **calendar_read**: Read calendar events and check availability (Google Calendar)\n"
        "- **calendar_create**: Create or update calendar events (Google Calendar)"
    ),
    "slack": (
        "- **slack_read**: Read recent Slack messages and channel history\n"
        "- **slack_send**: Send a Slack message (requires approval)"
    ),
}

# Write tools that require approval — shown only when relevant provider is connected
_WRITE_TOOLS: dict[str, str] = {
    "gmail": "- **email_send**: Draft and send an email (requires your approval before sending)",
    "outlook": "- **email_send**: Draft and send an email (requires your approval before sending)",
    "imap": "- **email_send**: Draft and send an email (requires your approval before sending)",
}


def get_tool_summary(connected_providers: list[str]) -> str:
    """
    Return a Markdown section listing capabilities available for this user's connectors.

    Injected into the system prompt by generate_response so the LLM knows what
    it can and cannot do for this specific user.
    """
    if not connected_providers:
        return (
            "## Available tools\n\n" + _ALWAYS_AVAILABLE + "\n\n"
            "_No external accounts connected yet. "
            "The user can connect email, calendar, and Slack via the account settings._"
        )

    lines: list[str] = [_ALWAYS_AVAILABLE]
    seen: set[str] = set()

    for provider in connected_providers:
        description = _PROVIDER_TOOLS.get(provider)
        if description and description not in seen:
            lines.append(description)
            seen.add(description)

        write_desc = _WRITE_TOOLS.get(provider)
        if write_desc and write_desc not in seen:
            lines.append(write_desc)
            seen.add(write_desc)

    return "## Available tools\n\n" + "\n".join(lines)


def get_composio_tool_summary(tool_schemas: list[dict]) -> str:
    """
    Format Composio tool schemas as a capability section for the system prompt.
    Caps at 20 tools to avoid prompt overflow.
    """
    if not tool_schemas:
        return ""
    lines = ["## Composio integrations\n"]
    for schema in tool_schemas[:20]:
        name = schema.get("name", "")
        desc = schema.get("description", "")
        dangerous = schema.get("is_dangerous", False)
        approval = " _(requires approval)_" if dangerous else ""
        lines.append(f"- **composio.{name}**{approval}: {desc}")
    return "\n".join(lines)
