# ADR-020 — Composio Integration Layer

**Date**: 2026-05-28  
**Status**: Accepted

## Context

Building each integration by hand (Gmail, Outlook, Slack, IMAP, GCal) is unsustainable.
Composio provides 100+ pre-built OAuth integrations as typed tool schemas. The user's API
key is stored encrypted and the tools are dynamically loaded and registered in the ToolRunner.

## Decision

1. **`composio-core` dependency**: added to `pyproject.toml`. SDK provides `ComposioToolSet`
   with `get_tools()`, `get_connected_accounts()`, `execute_action()`.

2. **`ConnectorProvider.composio`** enum value: added via migration `i5j6k7l8m9n0`. The
   Composio API key is stored encrypted in `Connector.oauth_token_encrypted` using the same
   Fernet key as all other providers.

3. **`mcp_clients/composio_client.py`**: wraps the SDK with:
   - `get_api_key()`: fetches + decrypts the API key from the Connector table
   - `get_composio_tool_schemas()`: returns schemas (cached 5 min) for connected apps
   - `get_connected_apps()`: lists app names connected to this Composio account
   - `validate_api_key()`: validates key before storing
   - `execute_composio_action()`: executes an action, returns JSON string
   - `register_composio_tools()`: dynamically registers tools in the ToolRunner with
     `is_dangerous=True → RiskLevel.WRITE_EXTERNAL` (requires PendingAction approval)

4. **Connector routes** (`/api/connectors/composio/*`):
   - `POST /connect`: validate API key, encrypt, store
   - `GET /apps`: list connected apps
   - `DELETE /disconnect`: revoke connector

5. **`run_tools` integration**: when `composio` is in `connected_providers`, registers
   Composio tools and passes schemas forward in state to `generate_response`.

6. **Tool summary in system prompt**: `get_composio_tool_summary()` formats up to 20
   Composio tool schemas as a `## Composio integrations` section.

7. **Prompt injection guard**: Composio tool results pass through `sanitize_tool_result()`
   before being injected into the LLM context (inherited from F5 infrastructure).

## Consequences

- Users can connect any of 100+ apps via Composio without us building dedicated connectors.
- WRITE_EXTERNAL risk level ensures dangerous Composio actions require explicit user approval.
- 5-minute schema cache prevents per-request SDK round-trips.
- Cap of 20 tools in the system prompt prevents context overflow.
- API key is stored encrypted — same security model as Gmail/Slack tokens.
