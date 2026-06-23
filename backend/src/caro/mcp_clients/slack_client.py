"""
Slack MCP Client — registers Slack tools in the ToolRunner.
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
    if os.environ.get("MOCK_SLACK", "false").lower() == "true":
        return None

    result = await db.execute(
        select(Connector).where(
            Connector.user_id == user_id,
            Connector.tenant_id == tenant_id,
            Connector.provider == ConnectorProvider.slack,
            Connector.status == ConnectorStatus.active,
        )
    )
    connector = result.scalar_one_or_none()
    if connector is None or not connector.oauth_token_encrypted:
        return None

    from mcp_servers.gmail.oauth import decrypt_token  # type: ignore[import-not-found]

    token_data = decrypt_token(connector.oauth_token_encrypted)
    # Slack stores the bot token under authed_user.access_token or access_token
    return token_data.get("access_token") or token_data.get("authed_user", {}).get(  # type: ignore[return-value]
        "access_token"
    )


def register_slack_tools(runner: ToolRunner, db: AsyncSession) -> None:
    """Register Slack tools in the given ToolRunner instance."""
    from mcp_servers.slack.tools.get_messages import get_messages  # type: ignore[import-not-found]
    from mcp_servers.slack.tools.list_channels import (
        list_channels,  # type: ignore[import-not-found]
    )
    from mcp_servers.slack.tools.send_message import send_message  # type: ignore[import-not-found]

    async def _list_channels(params: dict[str, Any], ctx: UserContext) -> Any:
        token = await _get_access_token(db, ctx.user_id, ctx.tenant_id)
        return await list_channels(params, token)

    async def _get_messages(params: dict[str, Any], ctx: UserContext) -> Any:
        token = await _get_access_token(db, ctx.user_id, ctx.tenant_id)
        return await get_messages(params, token)

    async def _send_message(params: dict[str, Any], ctx: UserContext) -> Any:
        token = await _get_access_token(db, ctx.user_id, ctx.tenant_id)
        return await send_message(params, token)

    runner.register(
        Tool(
            name="slack.list_channels",
            risk_level=RiskLevel.READ_ONLY,
            handler=_list_channels,
            description="List Slack channels the user is a member of",
        )
    )
    runner.register(
        Tool(
            name="slack.get_messages",
            risk_level=RiskLevel.READ_ONLY,
            handler=_get_messages,
            description="Get recent messages from Slack channels",
        )
    )
    runner.register(
        Tool(
            name="slack.send_message",
            risk_level=RiskLevel.WRITE_EXTERNAL,
            handler=_send_message,
            description="Send a Slack message (requires approval)",
            assumptions={"approved_by_user": False},
        )
    )
    logger.info("slack_client.tools_registered")
