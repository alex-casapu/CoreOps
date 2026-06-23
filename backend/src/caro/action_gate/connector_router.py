"""
Connector API — OAuth flow for Gmail and Outlook; credential storage for IMAP.

GET  /api/connectors/gmail/authorize    → redirect URL Google
GET  /api/connectors/gmail/callback     → exchange code for token, save encrypted
GET  /api/connectors/outlook/authorize  → redirect URL Microsoft
GET  /api/connectors/outlook/callback   → exchange code for token, save encrypted
POST /api/connectors/imap/connect       → store IMAP/SMTP credentials encrypted
GET  /api/connectors/status             → connector status for the current user
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from caro.auth.dependencies import get_current_user
from caro.config import get_settings
from caro.db.session import get_db_session as get_db
from caro.identity.models import Connector, ConnectorProvider, ConnectorStatus, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/connectors", tags=["connectors"])


def _frontend_redirect(path: str) -> str:
    """Build an absolute URL on the frontend for post-OAuth redirects."""
    return f"{get_settings().frontend_url.rstrip('/')}{path}"


class ConnectorStatusOut(BaseModel):
    provider: str
    status: str
    connected: bool
    scopes: list[str]


@router.get("/status", response_model=list[ConnectorStatusOut])
async def get_connector_status(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ConnectorStatusOut]:
    result = await db.execute(
        select(Connector).where(
            Connector.user_id == user.id,
            Connector.tenant_id == user.tenant_id,
        )
    )
    connectors = result.scalars().all()
    return [
        ConnectorStatusOut(
            provider=c.provider,
            status=c.status,
            connected=c.status == ConnectorStatus.active,
            scopes=c.scopes,
        )
        for c in connectors
    ]


@router.get("/gmail/authorize")
async def gmail_authorize(
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    settings = get_settings()
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth not configured (missing GOOGLE_CLIENT_ID)",
        )

    from mcp_servers.gmail.oauth import build_oauth_flow  # type: ignore[import-not-found]

    flow = build_oauth_flow(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        redirect_uri=settings.google_redirect_uri,
    )
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        state=str(user.id),  # embed user_id in state for callback
    )
    return {"url": auth_url}


@router.get("/gmail/callback")
async def gmail_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """Exchange OAuth code for token, encrypt, store in Connector table."""
    settings = get_settings()

    from mcp_servers.gmail.oauth import (  # type: ignore[import-not-found]
        GMAIL_SCOPES,
        build_oauth_flow,
        encrypt_token,
    )

    flow = build_oauth_flow(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        redirect_uri=settings.google_redirect_uri,
    )
    flow.fetch_token(code=code)
    creds = flow.credentials
    token_data = {
        "access_token": creds.token,
        "refresh_token": creds.refresh_token,
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        "expiry": creds.expiry.isoformat() if creds.expiry else None,
    }
    encrypted = encrypt_token(token_data)

    # Recover user_id from state
    try:
        user_id = uuid.UUID(state)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid state"
        ) from exc

    # Find user's tenant_id
    from caro.identity.models import User as UserModel

    user_result = await db.execute(select(UserModel).where(UserModel.id == user_id))
    user = user_result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    # Upsert Connector
    existing = await db.execute(
        select(Connector).where(
            Connector.user_id == user_id,
            Connector.tenant_id == user.tenant_id,
            Connector.provider == ConnectorProvider.gmail,
        )
    )
    connector = existing.scalar_one_or_none()
    now = datetime.now(UTC)

    if connector is None:
        connector = Connector(
            tenant_id=user.tenant_id,
            user_id=user_id,
            provider=ConnectorProvider.gmail,
            oauth_token_encrypted=encrypted,
            scopes=GMAIL_SCOPES,
            status=ConnectorStatus.active,
            updated_at=now,
        )
        db.add(connector)
    else:
        await db.execute(
            update(Connector)
            .where(Connector.id == connector.id)
            .values(
                oauth_token_encrypted=encrypted,
                scopes=GMAIL_SCOPES,
                status=ConnectorStatus.active,
                updated_at=now,
            )
        )

    await db.commit()
    return RedirectResponse(url=_frontend_redirect("/settings/connectors?connected=gmail"))


# ── Unified Google OAuth (Gmail + Calendar in one grant) ────────────────────────


@router.get("/google/authorize")
async def google_authorize(
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    settings = get_settings()
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth not configured (missing GOOGLE_CLIENT_ID)",
        )

    from mcp_servers.gmail.oauth import (  # type: ignore[import-not-found]
        GOOGLE_SCOPES,
        build_oauth_flow,
    )

    flow = build_oauth_flow(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        redirect_uri=settings.google_redirect_uri,
        scopes=GOOGLE_SCOPES,
    )
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",  # force refresh_token on re-auth
        state=str(user.id),
    )
    return {"url": auth_url}


@router.get("/google/callback")
async def google_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """Exchange the unified Google OAuth code, store one provider='google' connector."""
    settings = get_settings()

    from mcp_servers.gmail.oauth import (  # type: ignore[import-not-found]
        GOOGLE_SCOPES,
        build_oauth_flow,
        encrypt_token,
    )

    flow = build_oauth_flow(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        redirect_uri=settings.google_redirect_uri,
        scopes=GOOGLE_SCOPES,
    )
    try:
        flow.fetch_token(code=code)
    except Exception as exc:
        from urllib.parse import quote

        logger.exception("Google token exchange failed: %s", exc)
        return RedirectResponse(
            url=_frontend_redirect(f"/settings/connectors?error=google:{quote(str(exc))}")
        )
    creds = flow.credentials
    token_data = {
        "access_token": creds.token,
        "refresh_token": creds.refresh_token,
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        "expiry": creds.expiry.isoformat() if creds.expiry else None,
    }
    encrypted = encrypt_token(token_data)

    try:
        user_id = uuid.UUID(state)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid state"
        ) from exc

    from caro.identity.models import User as UserModel

    user_result = await db.execute(select(UserModel).where(UserModel.id == user_id))
    user = user_result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    existing = await db.execute(
        select(Connector).where(
            Connector.user_id == user_id,
            Connector.tenant_id == user.tenant_id,
            Connector.provider == ConnectorProvider.google,
        )
    )
    connector = existing.scalar_one_or_none()
    now = datetime.now(UTC)

    if connector is None:
        connector = Connector(
            tenant_id=user.tenant_id,
            user_id=user_id,
            provider=ConnectorProvider.google,
            oauth_token_encrypted=encrypted,
            scopes=GOOGLE_SCOPES,
            status=ConnectorStatus.active,
            updated_at=now,
        )
        db.add(connector)
    else:
        await db.execute(
            update(Connector)
            .where(Connector.id == connector.id)
            .values(
                oauth_token_encrypted=encrypted,
                scopes=GOOGLE_SCOPES,
                status=ConnectorStatus.active,
                updated_at=now,
            )
        )

    await db.commit()
    return RedirectResponse(url=_frontend_redirect("/settings/connectors?connected=google"))


# ── Outlook OAuth ──────────────────────────────────────────────────────────────


@router.get("/outlook/authorize")
async def outlook_authorize(
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    settings = get_settings()
    if not settings.microsoft_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Microsoft OAuth not configured (missing MICROSOFT_CLIENT_ID)",
        )

    from mcp_servers.outlook.oauth import build_auth_url  # type: ignore[import-not-found]

    url = build_auth_url(
        client_id=settings.microsoft_client_id,
        redirect_uri=settings.microsoft_redirect_uri,
        state=str(user.id),
    )
    return {"url": url}


@router.get("/outlook/callback")
async def outlook_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """Exchange Microsoft OAuth code for token, encrypt, store in Connector table."""
    settings = get_settings()

    from mcp_servers.gmail.oauth import encrypt_token  # type: ignore[import-not-found]
    from mcp_servers.outlook.oauth import (  # type: ignore[import-not-found]
        GRAPH_SCOPES,
        exchange_code,
    )

    try:
        user_id = uuid.UUID(state)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid state"
        ) from exc

    try:
        token_data = await exchange_code(
            code=code,
            client_id=settings.microsoft_client_id,
            client_secret=settings.microsoft_client_secret,
            redirect_uri=settings.microsoft_redirect_uri,
        )
    except Exception as exc:
        logger.exception("Outlook token exchange failed: %s", exc)
        from urllib.parse import quote

        return RedirectResponse(
            url=_frontend_redirect(f"/settings/connectors?error=outlook:{quote(str(exc))}")
        )

    # Store access_token + refresh_token + client credentials for later refresh
    stored = {
        "access_token": token_data.get("access_token", ""),
        "refresh_token": token_data.get("refresh_token", ""),
        "client_id": settings.microsoft_client_id,
        "client_secret": settings.microsoft_client_secret,
    }
    encrypted = encrypt_token(stored)

    from caro.identity.models import User as UserModel

    user_result = await db.execute(select(UserModel).where(UserModel.id == user_id))
    user = user_result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    existing = await db.execute(
        select(Connector).where(
            Connector.user_id == user_id,
            Connector.tenant_id == user.tenant_id,
            Connector.provider == ConnectorProvider.outlook,
        )
    )
    connector = existing.scalar_one_or_none()
    now = datetime.now(UTC)

    if connector is None:
        connector = Connector(
            tenant_id=user.tenant_id,
            user_id=user_id,
            provider=ConnectorProvider.outlook,
            oauth_token_encrypted=encrypted,
            scopes=GRAPH_SCOPES,
            status=ConnectorStatus.active,
            updated_at=now,
        )
        db.add(connector)
    else:
        await db.execute(
            update(Connector)
            .where(Connector.id == connector.id)
            .values(
                oauth_token_encrypted=encrypted,
                scopes=GRAPH_SCOPES,
                status=ConnectorStatus.active,
                updated_at=now,
            )
        )

    await db.commit()
    return RedirectResponse(url=_frontend_redirect("/settings/connectors?connected=outlook"))


# ── IMAP credentials ──────────────────────────────────────────────────────────


class ImapConnectRequest(BaseModel):
    imap_host: str
    imap_port: int = 993
    smtp_host: str
    smtp_port: int = 587
    username: str
    password: str
    provider_hint: str = ""  # "yahoo", "icloud", "fastmail", etc. — for display only


@router.post("/imap/connect", response_model=ConnectorStatusOut)
async def imap_connect(
    body: ImapConnectRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConnectorStatusOut:
    """Validate IMAP credentials (test login), then store encrypted in Connector table."""
    import aioimaplib  # type: ignore[import-not-found]

    # Test connectivity before saving
    try:
        test_client = aioimaplib.IMAP4_SSL(host=body.imap_host, port=body.imap_port)
        await test_client.wait_hello_from_server()
        await test_client.login(body.username, body.password)
        await test_client.logout()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"IMAP login failed: {exc}",
        ) from exc

    from mcp_servers.gmail.oauth import encrypt_token  # type: ignore[import-not-found]

    creds = {
        "imap_host": body.imap_host,
        "imap_port": body.imap_port,
        "smtp_host": body.smtp_host,
        "smtp_port": body.smtp_port,
        "username": body.username,
        "password": body.password,
    }
    encrypted = encrypt_token(creds)

    existing = await db.execute(
        select(Connector).where(
            Connector.user_id == user.id,
            Connector.tenant_id == user.tenant_id,
            Connector.provider == ConnectorProvider.imap,
        )
    )
    connector = existing.scalar_one_or_none()
    now = datetime.now(UTC)
    scopes: list[str] = []

    if connector is None:
        connector = Connector(
            tenant_id=user.tenant_id,
            user_id=user.id,
            provider=ConnectorProvider.imap,
            oauth_token_encrypted=encrypted,
            scopes=scopes,
            status=ConnectorStatus.active,
            updated_at=now,
        )
        db.add(connector)
    else:
        await db.execute(
            update(Connector)
            .where(Connector.id == connector.id)
            .values(
                oauth_token_encrypted=encrypted,
                scopes=scopes,
                status=ConnectorStatus.active,
                updated_at=now,
            )
        )

    await db.commit()
    return ConnectorStatusOut(
        provider=ConnectorProvider.imap,
        status=ConnectorStatus.active,
        connected=True,
        scopes=scopes,
    )


# ── Google Calendar OAuth ──────────────────────────────────────────────────────

_GCAL_SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
]


@router.get("/gcal/authorize")
async def gcal_authorize(
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    settings = get_settings()
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth not configured (missing GOOGLE_CLIENT_ID)",
        )

    from mcp_servers.gmail.oauth import build_oauth_flow  # type: ignore[import-not-found]

    flow = build_oauth_flow(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        redirect_uri=settings.google_gcal_redirect_uri,
        scopes=_GCAL_SCOPES,
    )
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        state=str(user.id),
    )
    return {"url": auth_url}


@router.get("/gcal/callback")
async def gcal_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """Exchange OAuth code for Google Calendar token, encrypt, store in Connector table."""
    settings = get_settings()

    from mcp_servers.gmail.oauth import (  # type: ignore[import-not-found]
        build_oauth_flow,
        encrypt_token,
    )

    flow = build_oauth_flow(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        redirect_uri=settings.google_gcal_redirect_uri,
        scopes=_GCAL_SCOPES,
    )
    flow.fetch_token(code=code)
    creds = flow.credentials
    token_data = {
        "access_token": creds.token,
        "refresh_token": creds.refresh_token,
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        "expiry": creds.expiry.isoformat() if creds.expiry else None,
    }
    encrypted = encrypt_token(token_data)

    try:
        user_id = uuid.UUID(state)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid state"
        ) from exc

    from caro.identity.models import User as UserModel

    user_result = await db.execute(select(UserModel).where(UserModel.id == user_id))
    user = user_result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    existing = await db.execute(
        select(Connector).where(
            Connector.user_id == user_id,
            Connector.tenant_id == user.tenant_id,
            Connector.provider == ConnectorProvider.gcal,
        )
    )
    connector = existing.scalar_one_or_none()
    now = datetime.now(UTC)

    if connector is None:
        connector = Connector(
            tenant_id=user.tenant_id,
            user_id=user_id,
            provider=ConnectorProvider.gcal,
            oauth_token_encrypted=encrypted,
            scopes=_GCAL_SCOPES,
            status=ConnectorStatus.active,
            updated_at=now,
        )
        db.add(connector)
    else:
        await db.execute(
            update(Connector)
            .where(Connector.id == connector.id)
            .values(
                oauth_token_encrypted=encrypted,
                scopes=_GCAL_SCOPES,
                status=ConnectorStatus.active,
                updated_at=now,
            )
        )

    await db.commit()
    return RedirectResponse(url=_frontend_redirect("/settings/connectors?connected=gcal"))


# ── Slack OAuth ────────────────────────────────────────────────────────────────


@router.get("/slack/authorize")
async def slack_authorize(
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    settings = get_settings()
    if not settings.slack_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Slack OAuth not configured (missing SLACK_CLIENT_ID)",
        )

    from mcp_servers.slack.oauth import build_auth_url  # type: ignore[import-not-found]

    url = build_auth_url(
        client_id=settings.slack_client_id,
        redirect_uri=settings.slack_redirect_uri,
        state=str(user.id),
    )
    return {"url": url}


@router.get("/slack/callback")
async def slack_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """Exchange Slack OAuth code for token, encrypt, store in Connector table."""
    logger.info("Slack callback received — code prefix: %.20s… state: %s", code, state)
    settings = get_settings()

    from mcp_servers.gmail.oauth import encrypt_token  # type: ignore[import-not-found]
    from mcp_servers.slack.oauth import (  # type: ignore[import-not-found]
        SLACK_USER_SCOPES,
        exchange_code,
    )

    # Parse state early so we can do idempotency check on invalid_code
    try:
        user_id = uuid.UUID(state)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid state"
        ) from exc

    try:
        token_data = await exchange_code(
            code=code,
            client_id=settings.slack_client_id,
            client_secret=settings.slack_client_secret,
            redirect_uri=settings.slack_redirect_uri,
        )
    except Exception as exc:
        logger.exception("Slack token exchange failed: %s", exc)
        # Idempotency: if the code was already consumed by a duplicate request
        # (browser pre-fetch / retry) but the connector was saved successfully,
        # treat this as success so the user isn't left in a broken state.
        existing_check = await db.execute(
            select(Connector).where(
                Connector.user_id == user_id,
                Connector.provider == ConnectorProvider.slack,
                Connector.status == ConnectorStatus.active,
            )
        )
        if existing_check.scalar_one_or_none() is not None:
            logger.info("Slack connector already exists — treating duplicate callback as success")
            return RedirectResponse(url=_frontend_redirect("/settings/connectors?connected=slack"))

        from urllib.parse import quote

        return RedirectResponse(
            url=_frontend_redirect(f"/settings/connectors?error=slack:{quote(str(exc))}")
        )
    # Store the user token (normalised to access_token by exchange_code) for API calls
    stored = {
        "access_token": token_data.get("access_token", ""),
        "authed_user": token_data.get("authed_user", {}),
        "team": token_data.get("team", {}),
    }
    encrypted = encrypt_token(stored)

    from caro.identity.models import User as UserModel

    user_result = await db.execute(select(UserModel).where(UserModel.id == user_id))
    user = user_result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    existing = await db.execute(
        select(Connector).where(
            Connector.user_id == user_id,
            Connector.tenant_id == user.tenant_id,
            Connector.provider == ConnectorProvider.slack,
        )
    )
    connector = existing.scalar_one_or_none()
    now = datetime.now(UTC)

    if connector is None:
        connector = Connector(
            tenant_id=user.tenant_id,
            user_id=user_id,
            provider=ConnectorProvider.slack,
            oauth_token_encrypted=encrypted,
            scopes=SLACK_USER_SCOPES,
            status=ConnectorStatus.active,
            updated_at=now,
        )
        db.add(connector)
    else:
        await db.execute(
            update(Connector)
            .where(Connector.id == connector.id)
            .values(
                oauth_token_encrypted=encrypted,
                scopes=SLACK_USER_SCOPES,
                status=ConnectorStatus.active,
                updated_at=now,
            )
        )

    await db.commit()
    return RedirectResponse(url=_frontend_redirect("/settings/connectors?connected=slack"))


# ── Composio per-user OAuth ────────────────────────────────────────────────────


class ComposioAppsOut(BaseModel):
    connected_apps: list[str]


@router.get("/composio/{toolkit}/authorize")
async def composio_authorize(
    toolkit: str,
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    """
    Initiate Composio OAuth for a specific toolkit (e.g. github, notion).
    Returns {"url": "<redirect_url>"} for the frontend to open.
    """
    from caro.mcp_clients.composio_client import get_server_api_key, initiate_connection

    api_key = get_server_api_key()
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Composio not configured (missing COMPOSIO_API_KEY)",
        )

    callback_url = "http://localhost:8000/api/connectors/composio/callback"
    redirect_url = await initiate_connection(
        api_key=api_key,
        toolkit_slug=toolkit,
        user_id=str(user.id),
        callback_url=callback_url,
    )
    if not redirect_url:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Could not initiate OAuth for toolkit '{toolkit}'",
        )
    return {"url": redirect_url}


@router.get("/composio/callback")
async def composio_callback(
    toolkit: str = Query(default=""),
    connected_account_id: str = Query(default=""),
) -> RedirectResponse:
    """
    Composio redirects here after the user completes OAuth.
    We pass ?connected=composio_<toolkit> to the frontend settings page.
    Composio stores the token; nothing to persist on our side.
    """
    label = f"composio_{toolkit}" if toolkit else "composio"
    return RedirectResponse(url=_frontend_redirect(f"/settings/connectors?connected={label}"))


@router.get("/composio/apps", response_model=ComposioAppsOut)
async def composio_get_apps(
    user: User = Depends(get_current_user),
) -> ComposioAppsOut:
    """Return list of toolkits the user has actively connected via Composio OAuth."""
    from caro.mcp_clients.composio_client import get_server_api_key, get_user_connected_toolkits

    api_key = get_server_api_key()
    if not api_key:
        return ComposioAppsOut(connected_apps=[])

    apps = await get_user_connected_toolkits(api_key, str(user.id))
    return ComposioAppsOut(connected_apps=apps)
