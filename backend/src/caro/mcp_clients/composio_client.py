"""
Composio Integration Client — wraps the Composio SDK (v0.13+) for 100+ app integrations.

Per-user OAuth model:
  - Server-side API key in COMPOSIO_API_KEY (.env) — unlocks the Composio account.
  - Each user connects their own accounts (GitHub, Notion, etc.) via OAuth.
  - Composio stores the tokens; we pass user_id on every tool call.
  - When a tool fails because no account is connected, we initiate the OAuth flow
    and return a redirect URL to the frontend.

Tool discovery uses auth_configs (shows all available toolkits). Execution uses
connected_accounts per user (only works after the user has completed OAuth).

All SDK calls run in a thread executor — the SDK is synchronous.
Failures are cached for 5 minutes to avoid hammering the API.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

_SCHEMA_CACHE: dict[str, tuple[list[dict[str, Any]], float]] = {}
_APPS_CACHE: dict[str, tuple[list[str], float]] = {}
_AUTH_CONFIG_CACHE: dict[str, tuple[dict[str, str], float]] = {}  # api_key_prefix → {slug: id}
_CACHE_TTL = 300.0  # 5 minutes


class ComposioConnectionRequiredError(Exception):
    """Raised when a Composio tool call fails because the user hasn't connected that app."""

    def __init__(self, toolkit: str) -> None:
        self.toolkit = toolkit
        super().__init__(f"No connected account for toolkit '{toolkit}'")


def get_server_api_key() -> str | None:
    """Return the server-wide Composio API key from settings, or None if not set."""
    from caro.config import get_settings

    key = get_settings().composio_api_key
    return key or None


# ── Auth config helpers (toolkit slug → auth_config_id) ──────────────────────


def _sync_fetch_auth_configs(api_key: str) -> dict[str, str]:
    """Return {toolkit_slug: auth_config_id} for all ENABLED auth configs."""
    import httpx

    r = httpx.get(
        "https://backend.composio.dev/api/v3/auth_configs",
        headers={"x-api-key": api_key},
        timeout=10,
    )
    r.raise_for_status()
    return {
        item["toolkit"]["slug"]: item["id"]
        for item in r.json().get("items", [])
        if item.get("status") == "ENABLED" and item.get("toolkit", {}).get("slug")
    }


async def _get_auth_configs(api_key: str) -> dict[str, str]:
    cache_key = api_key[:8]
    cached = _AUTH_CONFIG_CACHE.get(cache_key)
    if cached and (time.monotonic() - cached[1]) < _CACHE_TTL:
        return cached[0]
    try:
        loop = asyncio.get_event_loop()
        configs = await loop.run_in_executor(None, _sync_fetch_auth_configs, api_key)
        _AUTH_CONFIG_CACHE[cache_key] = (configs, time.monotonic())
        return configs
    except Exception:
        logger.warning("composio.auth_configs_fetch_failed")
        _AUTH_CONFIG_CACHE[cache_key] = ({}, time.monotonic())
        return {}


# ── Tool schema discovery (all available toolkits via auth_configs) ───────────


async def get_connected_apps(api_key: str) -> list[str]:
    """
    Return list of toolkit slugs that are available (ENABLED auth_configs).
    These are the tools the agent can potentially use — execution only works
    after the user has connected their personal account for each toolkit.
    Results (and failures) are cached for 5 minutes.
    """
    cache_key = api_key[:8]
    cached = _APPS_CACHE.get(cache_key)
    if cached and (time.monotonic() - cached[1]) < _CACHE_TTL:
        return cached[0]

    try:
        configs = await _get_auth_configs(api_key)
        apps = list(configs.keys())
        _APPS_CACHE[cache_key] = (apps, time.monotonic())
        if apps:
            logger.info("composio.available_toolkits", count=len(apps))
        return apps
    except Exception:
        logger.warning("composio.get_connected_apps_failed — caching empty for 5 min")
        _APPS_CACHE[cache_key] = ([], time.monotonic())
        return []


_PRIORITY_ACTIONS: dict[str, list[str]] = {
    "github": [
        "GITHUB_LIST_REPOSITORIES_FOR_THE_AUTHENTICATED_USER",
        "GITHUB_GET_THE_AUTHENTICATED_USER",
        "GITHUB_LIST_REPOSITORY_ISSUES",
        "GITHUB_CREATE_AN_ISSUE",
        "GITHUB_CREATE_A_PULL_REQUEST",
    ],
    "notion": [
        "NOTION_SEARCH",
        "NOTION_RETRIEVE_A_PAGE",
        "NOTION_CREATE_PAGE",
        "NOTION_UPDATE_PAGE",
    ],
    "linear": [
        "LINEAR_CREATE_ISSUE",
        "LINEAR_LIST_ISSUES",
        "LINEAR_GET_ISSUE",
        "LINEAR_UPDATE_ISSUE",
    ],
    "jira": [
        "JIRA_GET_ALL_ISSUES_FOR_PROJECT",
        "JIRA_CREATE_ISSUE",
        "JIRA_GET_ISSUE",
        "JIRA_UPDATE_ISSUE",
    ],
    "asana": [
        "ASANA_GET_TASKS_FOR_A_PROJECT",
        "ASANA_CREATE_TASK",
        "ASANA_UPDATE_TASK",
    ],
    "hubspot": [
        "HUBSPOT_LIST_CONTACTS",
        "HUBSPOT_CREATE_CONTACT",
        "HUBSPOT_GET_CONTACT",
    ],
    "googledrive": [
        "GOOGLEDRIVE_LIST_FILES",
        "GOOGLEDRIVE_FIND_FILE",
        "GOOGLEDRIVE_UPLOAD_FILE",
    ],
    "slack": [
        "SLACK_LIST_CHANNELS",
        "SLACK_SENDS_A_MESSAGE_TO_A_SLACK_CHANNEL",
    ],
    "airtable": [
        "AIRTABLE_LIST_TABLE_RECORDS",
        "AIRTABLE_CREATE_TABLE_RECORD",
    ],
    "trello": [
        "TRELLO_GET_BOARDS",
        "TRELLO_CREATE_CARD",
    ],
    "clickup": [
        "CLICKUP_GET_TASKS",
        "CLICKUP_CREATE_TASK",
    ],
    "monday": [
        "MONDAY_LIST_ITEMS_IN_BOARD",
        "MONDAY_CREATE_ITEM",
    ],
    "salesforce": [
        "SALESFORCE_GET_OBJECTS",
        "SALESFORCE_CREATE_RECORD",
    ],
    "confluence": [
        "CONFLUENCE_GET_SPACES",
        "CONFLUENCE_CREATE_PAGE",
    ],
    "dropbox": [
        "DROPBOX_LIST_FOLDER",
        "DROPBOX_UPLOAD_FILE",
    ],
    "gitlab": [
        "GITLAB_LIST_PROJECTS",
        "GITLAB_CREATE_ISSUE",
    ],
    "figma": [
        "FIGMA_GET_FILES",
        "FIGMA_GET_FILE",
    ],
    "zoom": [
        "ZOOM_LIST_MEETINGS",
        "ZOOM_CREATE_MEETING",
    ],
    "calendly": [
        "CALENDLY_LIST_SCHEDULED_EVENTS",
        "CALENDLY_GET_SCHEDULED_EVENT",
    ],
    "linkedin": [
        "LINKEDIN_CREATE_ARTICLE_OR_URL_SHARE",
    ],
    "discord": [
        "DISCORD_LIST_GUILDS",
        "DISCORD_SEND_MESSAGE",
    ],
}


def _sync_get_tool_schemas(api_key: str, toolkits: list[str]) -> list[dict[str, Any]]:
    from composio import Composio

    client = Composio(api_key=api_key)
    schemas: list[dict[str, Any]] = []
    for toolkit in toolkits:
        priority = _PRIORITY_ACTIONS.get(toolkit)
        try:
            if priority:
                # Fetch by specific action names — avoids alphabetical luck.
                tools = client.tools.get("default", tools=priority)
            else:
                tools = client.tools.get("default", toolkits=[toolkit], limit=2)
            schemas.extend(list(tools))
        except Exception:
            pass
    return schemas


async def get_composio_tool_schemas(
    api_key: str,
    connected_apps: list[str] | None = None,
) -> list[dict[str, Any]]:
    """
    Return OpenAI-compatible tool schemas for the given toolkits.
    Returns [] when no toolkits are available.
    Results (and failures) are cached for 5 minutes.
    """
    if not connected_apps:
        return []

    cache_key = f"{api_key[:8]}:{','.join(sorted(connected_apps))}"
    cached = _SCHEMA_CACHE.get(cache_key)
    if cached and (time.monotonic() - cached[1]) < _CACHE_TTL:
        return cached[0]

    try:
        loop = asyncio.get_event_loop()
        schemas = await loop.run_in_executor(None, _sync_get_tool_schemas, api_key, connected_apps)
        _SCHEMA_CACHE[cache_key] = (schemas, time.monotonic())
        logger.debug("composio.schemas_loaded", count=len(schemas))
        return schemas
    except Exception:
        logger.warning("composio.schema_load_failed — caching empty for 5 min")
        _SCHEMA_CACHE[cache_key] = ([], time.monotonic())
        return []


# ── Per-user connection status ────────────────────────────────────────────────


def _sync_get_user_toolkits(api_key: str, user_id: str) -> list[str]:
    import httpx

    r = httpx.get(
        "https://backend.composio.dev/api/v3/connected_accounts",
        headers={"x-api-key": api_key},
        params={"user_ids": [user_id], "statuses": ["ACTIVE"], "limit": 100},
        timeout=10,
    )
    r.raise_for_status()
    return [
        item["toolkit"]["slug"]
        for item in r.json().get("items", [])
        if item.get("toolkit", {}).get("slug")
    ]


async def get_user_connected_toolkits(api_key: str, user_id: str) -> list[str]:
    """Return list of toolkits the specific user has actively connected via OAuth."""
    try:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _sync_get_user_toolkits, api_key, user_id)
    except Exception:
        return []


# ── OAuth connection initiation ───────────────────────────────────────────────


def _sync_initiate_connection(
    api_key: str, toolkit_slug: str, user_id: str, callback_url: str
) -> str | None:
    """Start OAuth flow for a toolkit. Returns the redirect URL or None on failure."""
    import httpx

    # Look up auth_config_id for this toolkit
    r = httpx.get(
        "https://backend.composio.dev/api/v3/auth_configs",
        headers={"x-api-key": api_key},
        params={"toolkit_slugs": [toolkit_slug]},
        timeout=10,
    )
    r.raise_for_status()
    items = [
        item
        for item in r.json().get("items", [])
        if item.get("toolkit", {}).get("slug") == toolkit_slug
    ]
    if not items:
        return None
    auth_config_id = items[0]["id"]

    # SDK's initiate() is deprecated — use the v3 link endpoint directly.
    r2 = httpx.post(
        "https://backend.composio.dev/api/v3/connected_accounts/link",
        headers={"x-api-key": api_key, "Content-Type": "application/json"},
        json={"auth_config_id": auth_config_id, "user_id": user_id, "callback_url": callback_url},
        timeout=10,
    )
    r2.raise_for_status()
    return r2.json().get("redirect_url")


async def initiate_connection(
    api_key: str,
    toolkit_slug: str,
    user_id: str,
    callback_url: str,
) -> str | None:
    """
    Initiate Composio OAuth for a toolkit for a specific user.
    Returns the redirect URL to send the user to, or None on failure.
    """
    try:
        loop = asyncio.get_event_loop()
        url = await loop.run_in_executor(
            None, _sync_initiate_connection, api_key, toolkit_slug, user_id, callback_url
        )
        if url:
            logger.info("composio.connection_initiated", toolkit=toolkit_slug, user=user_id[:8])
        return url
    except Exception:
        logger.exception("composio.initiate_failed", toolkit=toolkit_slug)
        return None


# ── Tool execution ────────────────────────────────────────────────────────────


def _sync_execute_action(
    api_key: str, action_name: str, params: dict[str, Any], user_id: str
) -> str:
    import json

    from composio import Composio

    client = Composio(api_key=api_key)
    result = client.tools.execute(
        action_name,
        arguments=params,
        user_id=user_id,
        dangerously_skip_version_check=True,
    )
    return json.dumps(result) if not isinstance(result, str) else result


async def execute_composio_action(
    api_key: str,
    action_name: str,
    params: dict[str, Any],
    user_id: str = "default",
) -> str:
    """
    Execute a Composio action for a specific user.
    Raises ComposioConnectionRequiredError if the user hasn't connected that app.
    """
    try:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None, _sync_execute_action, api_key, action_name, params, user_id
        )
    except Exception as e:
        err = str(e)
        if "ConnectedAccountNotFound" in err or "No connected account" in err:
            toolkit = action_name.split("_")[0].lower()
            raise ComposioConnectionRequiredError(toolkit) from e
        logger.exception("composio.action_failed", action=action_name)
        return f"[ERROR] Composio action '{action_name}' failed: {e}"
