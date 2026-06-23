"""
IMAP/SMTP MCP Client — registers generic IMAP tools for any IMAP provider.
"""

from __future__ import annotations

import os
import uuid
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from caro.action_gate.models import RiskLevel
from caro.identity.models import Connector, ConnectorProvider, ConnectorStatus
from caro.tool_runner.runner import Tool, ToolRunner, UserContext

logger = structlog.get_logger(__name__)


async def _get_imap_creds(
    db: AsyncSession,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> dict[str, Any] | None:
    if os.environ.get("MOCK_IMAP", "false").lower() == "true":
        return None

    result = await db.execute(
        select(Connector).where(
            Connector.user_id == user_id,
            Connector.tenant_id == tenant_id,
            Connector.provider == ConnectorProvider.imap,
            Connector.status == ConnectorStatus.active,
        )
    )
    connector = result.scalar_one_or_none()
    if connector is None or not connector.oauth_token_encrypted:
        return None

    from mcp_servers.gmail.oauth import decrypt_token  # type: ignore[import-not-found]

    return decrypt_token(connector.oauth_token_encrypted)


def register_imap_tools(runner: ToolRunner, db: AsyncSession) -> None:
    """Register all IMAP tools in the given ToolRunner instance."""
    from mcp_servers.imap.tools.get_thread import get_thread  # type: ignore[import-not-found]
    from mcp_servers.imap.tools.list_inbox import list_inbox  # type: ignore[import-not-found]
    from mcp_servers.imap.tools.send_email import send_email  # type: ignore[import-not-found]

    async def _list_inbox(params: dict[str, Any], ctx: UserContext) -> Any:
        creds = await _get_imap_creds(db, ctx.user_id, ctx.tenant_id)
        return await list_inbox(params, creds)

    async def _get_thread(params: dict[str, Any], ctx: UserContext) -> Any:
        creds = await _get_imap_creds(db, ctx.user_id, ctx.tenant_id)
        return await get_thread(params, creds)

    async def _send_email(params: dict[str, Any], ctx: UserContext) -> Any:
        creds = await _get_imap_creds(db, ctx.user_id, ctx.tenant_id)
        return await send_email(params, creds)

    runner.register(
        Tool(
            name="imap.list_inbox",
            risk_level=RiskLevel.READ_ONLY,
            handler=_list_inbox,
            description="List inbox via IMAP (Yahoo, iCloud, Fastmail, etc.)",
        )
    )
    runner.register(
        Tool(
            name="imap.get_thread",
            risk_level=RiskLevel.READ_ONLY,
            handler=_get_thread,
            description="Fetch full email thread via IMAP",
        )
    )
    runner.register(
        Tool(
            name="imap.send_email",
            risk_level=RiskLevel.WRITE_EXTERNAL,
            handler=_send_email,
            description="Send email via SMTP (requires approval)",
            assumptions={"approved_by_user": False},
        )
    )
    logger.info("imap_client.tools_registered")
