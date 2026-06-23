"""
Google Calendar MCP Client — registers gcal tools in the ToolRunner.

Looks for the unified 'google' connector first, falls back to legacy 'gcal'.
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
    if os.environ.get("MOCK_GCAL", "false").lower() == "true":
        return None

    # Prefer unified google connector; fall back to legacy gcal-only connector
    result = await db.execute(
        select(Connector)
        .where(
            Connector.user_id == user_id,
            Connector.tenant_id == tenant_id,
            Connector.provider.in_([ConnectorProvider.google, ConnectorProvider.gcal]),
            Connector.status == ConnectorStatus.active,
        )
        .order_by(Connector.provider)
        .limit(1)
    )
    connector = result.scalar_one_or_none()
    if connector is None or not connector.oauth_token_encrypted:
        return None

    from mcp_servers.gmail.oauth import decrypt_token  # type: ignore[import-not-found]

    token_data = decrypt_token(connector.oauth_token_encrypted)

    # Refresh if expired or expiring soon — shared logic with tools._refresh_oauth_token_if_needed
    from caro.orchestrator.tools import _refresh_oauth_token_if_needed

    return await _refresh_oauth_token_if_needed(connector, token_data, db)


def register_gcal_tools(runner: ToolRunner, db: AsyncSession) -> None:
    """Register all Google Calendar tools in the given ToolRunner instance."""
    from mcp_servers.gcal.tools.create_event import create_event  # type: ignore[import-not-found]
    from mcp_servers.gcal.tools.delete_event import delete_event  # type: ignore[import-not-found]
    from mcp_servers.gcal.tools.get_event import get_event  # type: ignore[import-not-found]
    from mcp_servers.gcal.tools.list_events import list_events  # type: ignore[import-not-found]
    from mcp_servers.gcal.tools.move_event import move_event  # type: ignore[import-not-found]

    async def _list_events(params: dict[str, Any], ctx: UserContext) -> Any:
        token = await _get_access_token(db, ctx.user_id, ctx.tenant_id)
        return await list_events(params, token)

    async def _get_event(params: dict[str, Any], ctx: UserContext) -> Any:
        token = await _get_access_token(db, ctx.user_id, ctx.tenant_id)
        return await get_event(params, token)

    async def _create_event(params: dict[str, Any], ctx: UserContext) -> Any:
        token = await _get_access_token(db, ctx.user_id, ctx.tenant_id)
        return await create_event(params, token)

    async def _move_event(params: dict[str, Any], ctx: UserContext) -> Any:
        token = await _get_access_token(db, ctx.user_id, ctx.tenant_id)
        return await move_event(params, token)

    async def _delete_event(params: dict[str, Any], ctx: UserContext) -> Any:
        token = await _get_access_token(db, ctx.user_id, ctx.tenant_id)
        return await delete_event(params, token)

    runner.register(
        Tool(
            name="gcal.list_events",
            risk_level=RiskLevel.READ_ONLY,
            handler=_list_events,
            description="List upcoming Google Calendar events for a date range",
        )
    )
    runner.register(
        Tool(
            name="gcal.get_event",
            risk_level=RiskLevel.READ_ONLY,
            handler=_get_event,
            description="Get a single Google Calendar event by ID",
        )
    )
    runner.register(
        Tool(
            name="gcal.create_event",
            risk_level=RiskLevel.WRITE_EXTERNAL,
            handler=_create_event,
            description="Create a new calendar event (requires user approval)",
            assumptions={"approved_by_user": False},
        )
    )
    runner.register(
        Tool(
            name="gcal.move_event",
            risk_level=RiskLevel.WRITE_EXTERNAL,
            handler=_move_event,
            description="Reschedule a calendar event to new start/end times (requires approval)",
            assumptions={"approved_by_user": False},
        )
    )
    runner.register(
        Tool(
            name="gcal.delete_event",
            risk_level=RiskLevel.WRITE_EXTERNAL,
            handler=_delete_event,
            description="Delete a calendar event permanently (requires approval)",
            assumptions={"approved_by_user": False},
        )
    )
    logger.info("gcal_client.tools_registered", count=5)
