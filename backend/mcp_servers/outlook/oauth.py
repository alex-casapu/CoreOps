"""Microsoft OAuth 2.0 helpers for Outlook/Graph API."""

from __future__ import annotations

import logging
from urllib.parse import urlencode

import httpx

logger = logging.getLogger(__name__)

GRAPH_SCOPES = ["Mail.Read", "Mail.Send", "offline_access", "User.Read"]
AUTHORITY = "https://login.microsoftonline.com/common"
TOKEN_URL = f"{AUTHORITY}/oauth2/v2.0/token"
AUTH_URL = f"{AUTHORITY}/oauth2/v2.0/authorize"


def build_auth_url(client_id: str, redirect_uri: str, state: str) -> str:
    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "scope": " ".join(GRAPH_SCOPES),
        "response_mode": "query",
        "state": state,
        "access_type": "offline",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


async def exchange_code(
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
) -> dict[str, object]:
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
                "scope": " ".join(GRAPH_SCOPES),
            },
        )
        if not resp.is_success:
            body = resp.text
            logger.error("Microsoft token exchange failed %s — body: %s", resp.status_code, body)
            resp.raise_for_status()
        return resp.json()  # type: ignore[no-any-return]


async def refresh_token(
    refresh_tok: str,
    client_id: str,
    client_secret: str,
) -> dict[str, object]:
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_tok,
                "grant_type": "refresh_token",
                "scope": " ".join(GRAPH_SCOPES),
            },
        )
        resp.raise_for_status()
        return resp.json()  # type: ignore[no-any-return]
