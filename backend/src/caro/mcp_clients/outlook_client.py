"""
Outlook MCP Client — registers Outlook/Graph API tools in the ToolRunner.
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


async def _get_access_token(
    db: AsyncSession,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> str | None:
    if os.environ.get("MOCK_OUTLOOK", "false").lower() == "true":
        return None

    result = await db.execute(
        select(Connector).where(
            Connector.user_id == user_id,
            Connector.tenant_id == tenant_id,
            Connector.provider == ConnectorProvider.outlook,
            Connector.status == ConnectorStatus.active,
        )
    )
    connector = result.scalar_one_or_none()
    if connector is None or not connector.oauth_token_encrypted:
        return None

    from mcp_servers.gmail.oauth import decrypt_token  # type: ignore[import-not-found]

    token_data = decrypt_token(connector.oauth_token_encrypted)
    return token_data.get("access_token")  # type: ignore[return-value]


def register_outlook_tools(runner: ToolRunner, db: AsyncSession) -> None:
    """Register all Outlook tools in the given ToolRunner instance."""
    from mcp_servers.outlook.tools.get_thread import get_thread  # type: ignore[import-not-found]
    from mcp_servers.outlook.tools.list_inbox import list_inbox  # type: ignore[import-not-found]
    from mcp_servers.outlook.tools.send_email import send_email  # type: ignore[import-not-found]

    async def _list_inbox(params: dict[str, Any], ctx: UserContext) -> Any:
        token = await _get_access_token(db, ctx.user_id, ctx.tenant_id)
        return await list_inbox(params, token)

    async def _get_thread(params: dict[str, Any], ctx: UserContext) -> Any:
        token = await _get_access_token(db, ctx.user_id, ctx.tenant_id)
        return await get_thread(params, token)

    async def _send_email(params: dict[str, Any], ctx: UserContext) -> Any:
        token = await _get_access_token(db, ctx.user_id, ctx.tenant_id)
        return await send_email(params, token)

    runner.register(
        Tool(
            name="outlook.list_inbox",
            risk_level=RiskLevel.READ_ONLY,
            handler=_list_inbox,
            description="List Outlook inbox messages",
        )
    )
    runner.register(
        Tool(
            name="outlook.get_thread",
            risk_level=RiskLevel.READ_ONLY,
            handler=_get_thread,
            description="Fetch full Outlook email thread",
        )
    )
    runner.register(
        Tool(
            name="outlook.send_email",
            risk_level=RiskLevel.WRITE_EXTERNAL,
            handler=_send_email,
            description="Send email via Outlook (requires approval)",
            assumptions={"approved_by_user": False},
        )
    )
    logger.info("outlook_client.tools_registered")
