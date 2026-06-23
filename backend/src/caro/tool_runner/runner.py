"""
Tool Runner — esecuzione tool con classificazione rischio.

ADR-008 / Invariante 2:
  - READ_ONLY    → esegue direttamente
  - WRITE_INTERNAL → esegue + audit log
  - WRITE_EXTERNAL → crea PendingAction, NON esegue MAI senza approvazione

Default-deny: tool non registrato → ToolNotFoundError.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from caro.action_gate.models import (
    ActionAuditLog,
    ActionStatus,
    AuditEventType,
    PendingAction,
    RiskLevel,
)

logger = structlog.get_logger(__name__)


class ToolNotFoundError(Exception):
    """Raised when a tool name is not registered in the ToolRunner."""


class ToolExecutionError(Exception):
    """Raised when a tool execution fails."""


@dataclass
class UserContext:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    conversation_id: uuid.UUID | None = None


# Handler type: async function receiving (params, user_context) → Any
ToolHandler = Callable[[dict[str, Any], UserContext], Coroutine[Any, Any, Any]]


@dataclass
class Tool:
    name: str
    risk_level: str  # RiskLevel constant
    handler: ToolHandler
    description: str = ""
    assumptions: dict[str, Any] = field(default_factory=dict)


class ToolRunner:
    """
    Central registry and executor for all tools.

    Usage:
        runner = ToolRunner()
        runner.register(Tool(name="gmail.list_inbox", risk_level=RiskLevel.READ_ONLY, handler=…))
        result = await runner.execute("gmail.list_inbox", params={}, user_context=ctx, db=db)
    """

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool
        logger.debug("tool_runner.registered", name=tool.name, risk=tool.risk_level)

    def registered_tools(self) -> list[str]:
        return list(self._tools.keys())

    async def execute(
        self,
        tool_name: str,
        params: dict[str, Any],
        user_context: UserContext,
        db: AsyncSession,
        provenance: dict[str, Any] | None = None,
    ) -> Any:
        """
        Execute a tool respecting the risk level gate.

        READ_ONLY      → execute immediately, return result
        WRITE_INTERNAL → execute + append audit log
        WRITE_EXTERNAL → create PendingAction, return it (NEVER execute)
        """
        tool = self._tools.get(tool_name)
        if tool is None:
            raise ToolNotFoundError(f"Tool {tool_name!r} is not registered")

        log = logger.bind(
            tool=tool_name,
            risk=tool.risk_level,
            user_id=str(user_context.user_id),
        )

        if tool.risk_level == RiskLevel.READ_ONLY:
            log.debug("tool_runner.execute_read_only")
            return await self._run(tool, params, user_context)

        if tool.risk_level == RiskLevel.WRITE_INTERNAL:
            log.info("tool_runner.execute_write_internal")
            result = await self._run(tool, params, user_context)
            await self._audit(
                db=db,
                user_context=user_context,
                pending_action_id=None,
                event_type=AuditEventType.EXECUTED,
                event_data={"tool": tool_name, "params": params, "result": str(result)[:500]},
            )
            return result

        if tool.risk_level == RiskLevel.WRITE_EXTERNAL:
            # Invariante 2: NEVER execute — create PendingAction instead
            log.info("tool_runner.gate_write_external — creating pending action")
            action = await self._create_pending_action(
                db=db,
                user_context=user_context,
                tool=tool,
                params=params,
                provenance=provenance or {},
            )
            await self._audit(
                db=db,
                user_context=user_context,
                pending_action_id=action.id,
                event_type=AuditEventType.CREATED,
                event_data={"tool": tool_name, "params": params},
            )
            return action

        raise ToolExecutionError(f"Unknown risk_level {tool.risk_level!r} for tool {tool_name!r}")

    # ── Internals ─────────────────────────────────────────────────────────────

    async def _run(
        self,
        tool: Tool,
        params: dict[str, Any],
        user_context: UserContext,
    ) -> Any:
        try:
            return await tool.handler(params, user_context)
        except Exception as exc:
            logger.exception("tool_runner.handler_failed", tool=tool.name)
            raise ToolExecutionError(f"Tool {tool.name!r} failed: {exc}") from exc

    async def _create_pending_action(
        self,
        *,
        db: AsyncSession,
        user_context: UserContext,
        tool: Tool,
        params: dict[str, Any],
        provenance: dict[str, Any],
    ) -> PendingAction:
        action = PendingAction(
            tenant_id=user_context.tenant_id,
            user_id=user_context.user_id,
            conversation_id=user_context.conversation_id,
            action_type=tool.name,
            payload=params,
            assumptions=tool.assumptions,
            provenance=provenance,
            risk_level=tool.risk_level,
            status=ActionStatus.PENDING,
        )
        db.add(action)
        await db.commit()
        await db.refresh(action)
        return action

    async def _audit(
        self,
        *,
        db: AsyncSession,
        user_context: UserContext,
        pending_action_id: uuid.UUID | None,
        event_type: str,
        event_data: dict[str, Any],
    ) -> None:
        log_entry = ActionAuditLog(
            pending_action_id=pending_action_id,
            tenant_id=user_context.tenant_id,
            user_id=user_context.user_id,
            event_type=event_type,
            event_data=event_data,
        )
        db.add(log_entry)
        await db.commit()


# ── Singleton per l'applicazione ──────────────────────────────────────────────

_tool_runner: ToolRunner | None = None


def get_tool_runner() -> ToolRunner:
    global _tool_runner
    if _tool_runner is None:
        _tool_runner = ToolRunner()
    return _tool_runner
