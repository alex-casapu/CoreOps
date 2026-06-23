"""
Gmail MCP Client — registra i tool Gmail nel ToolRunner.

Recupera le credenziali dal Connector del DB, le decifra,
e fornisce handler che le iniettano nelle chiamate agli strumenti Gmail.

Se MOCK_GMAIL=true, i tool girano senza credenziali reali.
"""

from __future__ import annotations

import uuid
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from caro.action_gate.models import RiskLevel
from caro.identity.models import Connector, ConnectorProvider, ConnectorStatus
from caro.tool_runner.runner import Tool, ToolRunner, UserContext

logger = structlog.get_logger(__name__)


async def _get_credentials(
    db: AsyncSession,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> Any:
    """Load and decrypt Gmail OAuth credentials from DB."""
    import os

    if os.environ.get("MOCK_GMAIL", "false").lower() == "true":
        return None  # tools handle mock mode themselves

    # Prefer unified google connector; fall back to legacy gmail-only connector
    result = await db.execute(
        select(Connector)
        .where(
            Connector.user_id == user_id,
            Connector.tenant_id == tenant_id,
            Connector.provider.in_([ConnectorProvider.google, ConnectorProvider.gmail]),
            Connector.status == ConnectorStatus.active,
        )
        .order_by(
            # google sorts before gmail alphabetically — unified wins
            Connector.provider
        )
        .limit(1)
    )
    connector = result.scalar_one_or_none()
    if connector is None:
        raise RuntimeError("Google not connected. Visit /settings/connectors to authorize Google.")

    from mcp_servers.gmail.oauth import decrypt_token  # type: ignore[import-not-found]

    token_data = decrypt_token(connector.oauth_token_encrypted)

    from google.oauth2.credentials import Credentials  # type: ignore[import-untyped]

    return Credentials(
        token=token_data["access_token"],
        refresh_token=token_data.get("refresh_token"),
        token_uri="https://oauth2.googleapis.com/token",
        client_id=token_data.get("client_id"),
        client_secret=token_data.get("client_secret"),
    )


def register_gmail_tools(runner: ToolRunner, db: AsyncSession) -> None:
    """Register all Gmail tools in the given ToolRunner instance."""
    from mcp_servers.gmail.tools.get_thread import get_thread  # type: ignore[import-not-found]
    from mcp_servers.gmail.tools.list_inbox import list_inbox  # type: ignore[import-not-found]
    from mcp_servers.gmail.tools.mark_read import mark_read  # type: ignore[import-not-found]
    from mcp_servers.gmail.tools.send_email import send_email  # type: ignore[import-not-found]

    async def _list_inbox(params: dict[str, Any], ctx: UserContext) -> Any:
        creds = await _get_credentials(db, ctx.user_id, ctx.tenant_id)
        return await list_inbox(params, creds)

    async def _get_thread(params: dict[str, Any], ctx: UserContext) -> Any:
        creds = await _get_credentials(db, ctx.user_id, ctx.tenant_id)
        return await get_thread(params, creds)

    async def _mark_read(params: dict[str, Any], ctx: UserContext) -> Any:
        creds = await _get_credentials(db, ctx.user_id, ctx.tenant_id)
        return await mark_read(params, creds)

    async def _send_email(params: dict[str, Any], ctx: UserContext) -> Any:
        creds = await _get_credentials(db, ctx.user_id, ctx.tenant_id)
        return await send_email(params, creds)

    runner.register(
        Tool(
            name="gmail.list_inbox",
            risk_level=RiskLevel.READ_ONLY,
            handler=_list_inbox,
            description="List inbox emails for today or a date range",
        )
    )
    runner.register(
        Tool(
            name="gmail.get_thread",
            risk_level=RiskLevel.READ_ONLY,
            handler=_get_thread,
            description="Fetch full email thread by thread_id",
        )
    )
    runner.register(
        Tool(
            name="gmail.mark_read",
            risk_level=RiskLevel.WRITE_INTERNAL,
            handler=_mark_read,
            description="Mark a message as read (remove UNREAD label)",
        )
    )
    runner.register(
        Tool(
            name="gmail.send_email",
            risk_level=RiskLevel.WRITE_EXTERNAL,
            handler=_send_email,
            description="Send an email (requires explicit user approval)",
            assumptions={"approved_by_user": False},
        )
    )
    logger.info("gmail_client.tools_registered")
