"""Slack OAuth 2.0 helpers.

We request *user* token scopes (user_scope) rather than bot token scopes
(scope) so no bot user is required in the Slack app configuration.  The
returned token is the user's own OAuth token, meaning all actions happen
on behalf of the authenticated user — appropriate for a personal assistant.

After exchange the caller receives a dict with at minimum:
    {"access_token": "<user-token>", "team": {...}, "authed_user": {...}}
"""

from __future__ import annotations

import logging
from urllib.parse import urlencode

import httpx

logger = logging.getLogger(__name__)

# User-token scopes — do NOT require a bot user in the Slack app settings.
SLACK_USER_SCOPES = [
    "channels:history",
    "channels:read",
    "chat:write",
    "users:read",
    "groups:read",
    "groups:history",
    "im:read",
    "im:history",
]
SLACK_AUTH_URL = "https://slack.com/oauth/v2/authorize"
SLACK_TOKEN_URL = "https://slack.com/api/oauth.v2.access"


def build_auth_url(client_id: str, redirect_uri: str, state: str) -> str:
    params = {
        "client_id": client_id,
        # user_scope → Slack issues a user token, no bot user needed
        "user_scope": ",".join(SLACK_USER_SCOPES),
        "redirect_uri": redirect_uri,
        "state": state,
    }
    return f"{SLACK_AUTH_URL}?{urlencode(params)}"


async def exchange_code(
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
) -> dict[str, object]:
    """Exchange an OAuth authorization code for a user access token.

    Tries two strategies:
    1. Basic Auth (client_id:client_secret in Authorization header) — preferred by Slack docs
    2. Credentials in POST body — fallback
    """
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
        # Strategy 1: Basic Auth header (Slack recommends this)
        resp = await client.post(
            SLACK_TOKEN_URL,
            data={
                "code": code,
                "redirect_uri": redirect_uri,
            },
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
            },
            auth=(client_id, client_secret),
        )
        resp.raise_for_status()
        data: dict[str, object] = resp.json()
        logger.debug("Slack oauth.v2.access response (basic-auth): %s", data)

        if not data.get("ok"):
            # Fallback: credentials in body (some proxies strip Authorization headers)
            logger.warning(
                "Slack exchange with Basic Auth failed (%s), retrying with body credentials",
                data.get("error"),
            )
            resp2 = await client.post(
                SLACK_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": redirect_uri,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            resp2.raise_for_status()
            data = resp2.json()
            logger.debug("Slack oauth.v2.access response (body-creds): %s", data)

        if not data.get("ok"):
            raise ValueError(f"Slack token exchange failed: {data.get('error')} | response: {data}")

        # For user-scoped installs, the token lives under authed_user.access_token.
        # Normalise so callers always find it at top-level "access_token".
        authed_user = data.get("authed_user")
        if isinstance(authed_user, dict) and "access_token" in authed_user:
            data = {**data, "access_token": authed_user["access_token"]}

        return data
