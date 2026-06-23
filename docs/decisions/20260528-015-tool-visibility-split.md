# ADR-015 — Connector-aware tool visibility split

**Date**: 2026-05-28  
**Status**: Accepted

## Context

The LLM system prompt previously described capabilities (email, calendar, Slack) unconditionally, even when the user had no connector configured for that integration. This caused the model to suggest actions it could not actually perform, leading to confusing "connect your account" flows mid-conversation.

Additionally, with the planned addition of Composio (100+ integrations) and auto-fetch, the number of available tools will grow substantially. Showing all tools to every user regardless of their connected accounts wastes context window tokens and reduces response accuracy.

## Decision

Introduce two new modules:

1. **`orchestrator/tool_definitions.py`** — `get_tool_summary(connected_providers)` returns a Markdown capability description that only includes tools for the user's active connectors. Always-available tools (memory, HTTP, Python exec) are always included.

2. **`orchestrator/injection_guard.py`** — `sanitize_tool_result(result, tool_name)` wraps tool results containing injection patterns in `[UNTRUSTED CONTENT]` markers before they are injected into the LLM context.

The `OrchestratorState` gains a `connected_providers: list[str]` field populated by `retrieve_context` (where the DB is already open). `generate_response` reads this field to build the tool summary.

## Consequences

- LLM responses are more accurate about what it can do for this specific user.
- System prompt token usage scales with the number of connected accounts (not total available integrations).
- External data (emails, Slack messages) is sanitized before reaching the LLM — defence in depth against prompt injection.
- `OrchestratorState` grows by one field; existing initialisation in `runtime.py` must supply `connected_providers: []` as default.
