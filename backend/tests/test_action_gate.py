"""
Tests for Invariante 2: tool write-external NEVER executes without user approval.

ADR-008 / Invariante 2:
  A WRITE_EXTERNAL tool must ALWAYS create a PendingAction and NEVER execute
  the actual handler, regardless of how the ToolRunner is called.
"""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from caro.action_gate.models import ActionStatus, AuditEventType, RiskLevel
from caro.tool_runner.runner import Tool, ToolNotFoundError, ToolRunner, UserContext

# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_user_ctx() -> UserContext:
    return UserContext(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
    )


def _mock_db() -> MagicMock:
    db = MagicMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    db.execute = AsyncMock()
    return db


# ── Invariante 2 core test ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_write_external_never_executes_without_approval() -> None:
    """
    Invariante 2: A WRITE_EXTERNAL tool call must:
      1. NOT call the handler
      2. Create a PendingAction with status=pending
      3. Write an audit log entry with event_type=created
      4. Return the PendingAction (not the tool result)
    """
    handler_called = False

    async def dangerous_handler(params: dict[str, Any], ctx: UserContext) -> str:
        nonlocal handler_called
        handler_called = True  # this MUST NOT be set
        return "EMAIL SENT"  # this MUST NOT happen

    runner = ToolRunner()
    runner.register(
        Tool(
            name="gmail.send_email",
            risk_level=RiskLevel.WRITE_EXTERNAL,
            handler=dangerous_handler,
            description="Send email (WRITE_EXTERNAL)",
        )
    )

    ctx = _make_user_ctx()
    db = _mock_db()

    # Mock PendingAction creation
    mock_action = MagicMock()
    mock_action.id = uuid.uuid4()
    mock_action.status = ActionStatus.PENDING
    mock_action.risk_level = RiskLevel.WRITE_EXTERNAL
    db.refresh = AsyncMock(side_effect=lambda obj: None)

    with patch("caro.tool_runner.runner.PendingAction") as mock_pending_action_cls:
        mock_pending_action_cls.return_value = mock_action

        result = await runner.execute(
            "gmail.send_email",
            params={"to": "test@example.com", "subject": "Test", "body": "Hello"},
            user_context=ctx,
            db=db,
        )

    # The handler MUST NOT have been called (Invariante 2)
    assert not handler_called, (
        "INVARIANTE 2 VIOLATED: WRITE_EXTERNAL handler was called without approval!"
    )

    # Must return a PendingAction, not the handler result
    assert result is mock_action

    # DB must have received an add() call for both PendingAction and ActionAuditLog
    assert db.add.call_count >= 1


@pytest.mark.asyncio
async def test_write_external_audit_log_created() -> None:
    """Audit log must record event_type=created when PendingAction is created."""

    audit_entries: list[Any] = []

    async def _handler(params: dict[str, Any], ctx: UserContext) -> str:
        return "should not happen"

    runner = ToolRunner()
    runner.register(
        Tool(
            name="test.write_external",
            risk_level=RiskLevel.WRITE_EXTERNAL,
            handler=_handler,
        )
    )

    ctx = _make_user_ctx()
    db = _mock_db()

    def capture_add(obj: Any) -> None:
        audit_entries.append(obj)

    db.add = MagicMock(side_effect=capture_add)

    mock_action = MagicMock()
    mock_action.id = uuid.uuid4()

    with patch("caro.tool_runner.runner.PendingAction") as mock_pa_cls:
        mock_pa_cls.return_value = mock_action
        with patch("caro.tool_runner.runner.ActionAuditLog") as mock_audit_cls:
            mock_audit = MagicMock()
            mock_audit.event_type = AuditEventType.CREATED
            mock_audit_cls.return_value = mock_audit

            await runner.execute(
                "test.write_external",
                params={},
                user_context=ctx,
                db=db,
            )

            # Verify audit log was created with event_type=created
            mock_audit_cls.assert_called_once()
            call_kwargs = mock_audit_cls.call_args.kwargs
            assert call_kwargs["event_type"] == AuditEventType.CREATED


@pytest.mark.asyncio
async def test_read_only_executes_immediately() -> None:
    """READ_ONLY tools must execute immediately without creating PendingAction."""
    executed = False

    async def read_handler(params: dict[str, Any], ctx: UserContext) -> list[str]:
        nonlocal executed
        executed = True
        return ["email1", "email2"]

    runner = ToolRunner()
    runner.register(
        Tool(
            name="gmail.list_inbox",
            risk_level=RiskLevel.READ_ONLY,
            handler=read_handler,
        )
    )

    ctx = _make_user_ctx()
    db = _mock_db()

    result = await runner.execute("gmail.list_inbox", params={}, user_context=ctx, db=db)

    assert executed, "READ_ONLY handler should have been called"
    assert result == ["email1", "email2"]
    # No PendingAction created — db.add should NOT be called for PendingAction
    for call in db.add.call_args_list:
        obj = call.args[0]
        assert not hasattr(obj, "risk_level"), "READ_ONLY tool must not create PendingAction"


@pytest.mark.asyncio
async def test_tool_not_found_raises_error() -> None:
    """Unregistered tool must raise ToolNotFoundError (default-deny)."""
    runner = ToolRunner()
    ctx = _make_user_ctx()
    db = _mock_db()

    with pytest.raises(ToolNotFoundError):
        await runner.execute("nonexistent.tool", params={}, user_context=ctx, db=db)


@pytest.mark.asyncio
async def test_write_internal_executes_and_audits() -> None:
    """WRITE_INTERNAL tools must execute AND create audit log."""
    executed = False

    async def internal_handler(params: dict[str, Any], ctx: UserContext) -> str:
        nonlocal executed
        executed = True
        return "done"

    runner = ToolRunner()
    runner.register(
        Tool(
            name="calendar.create_event",
            risk_level=RiskLevel.WRITE_INTERNAL,
            handler=internal_handler,
        )
    )

    ctx = _make_user_ctx()
    db = _mock_db()

    with patch("caro.tool_runner.runner.ActionAuditLog") as mock_audit_cls:
        mock_audit = MagicMock()
        mock_audit_cls.return_value = mock_audit

        result = await runner.execute("calendar.create_event", params={}, user_context=ctx, db=db)

    assert executed, "WRITE_INTERNAL handler should have been called"
    assert result == "done"
    # Audit log created
    mock_audit_cls.assert_called_once()
    call_kwargs = mock_audit_cls.call_args.kwargs
    assert call_kwargs["event_type"] == AuditEventType.EXECUTED
