"""
Task 3 — Deterministic action verification via ActionAuditLog.

Verifica che:
  1. ActionGateService.get_execution_result() legge SEMPRE dall'audit log,
     non dal campo status di PendingAction.
  2. Un'esecuzione riuscita → ExecutionResult.succeeded = True e event_type = "executed"
  3. Un'esecuzione fallita → ExecutionResult.succeeded = False e event_type = "failed"
  4. Se l'audit log non ha ancora un evento "executed"/"failed", risultato = pending
  5. L'oggetto ExecutionResult è immutabile (dataclass frozen=True)
  6. approve() restituisce un ApproveResult che incorpora ExecutionResult,
     MAI derivato dall'output LLM.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

# ── Helper factory ────────────────────────────────────────────────────────────


def _make_audit_row(event_type: str, event_data: dict | None = None) -> MagicMock:
    """Simulate a single ActionAuditLog ORM row."""
    row = MagicMock()
    row.event_type = event_type
    row.event_data = event_data or {}
    row.occurred_at = datetime.now(UTC)
    return row


# ── 1. ExecutionResult data class ─────────────────────────────────────────────


class TestExecutionResultContract:
    """ExecutionResult deve essere frozen (immutabile) e tipizzato."""

    def _er(self, **kwargs):
        from caro.action_gate.service import ExecutionResult

        return ExecutionResult(**kwargs)

    def test_succeeded_true(self):
        r = self._er(action_id=uuid.uuid4(), succeeded=True, event_type="executed")
        assert r.succeeded is True

    def test_succeeded_false(self):
        r = self._er(action_id=uuid.uuid4(), succeeded=False, event_type="failed", error="boom")
        assert r.succeeded is False
        assert r.error == "boom"

    def test_frozen_cannot_mutate(self):
        r = self._er(action_id=uuid.uuid4(), succeeded=True, event_type="executed")
        with pytest.raises((AttributeError, TypeError)):
            r.succeeded = False  # type: ignore[misc]

    def test_pending_when_no_execution_event(self):
        r = self._er(action_id=uuid.uuid4(), succeeded=None, event_type="pending")
        assert r.succeeded is None
        assert r.event_type == "pending"

    def test_error_none_on_success(self):
        r = self._er(action_id=uuid.uuid4(), succeeded=True, event_type="executed")
        assert r.error is None


# ── 2. get_execution_result reads from audit log ──────────────────────────────


class TestGetExecutionResult:
    """Deve leggere SEMPRE dall'audit log — mai inferire dallo stato."""

    def _make_svc(self, audit_rows: list):
        from caro.action_gate.service import ActionGateService

        db = AsyncMock()
        # Simulate DB query returning audit_rows
        scalars_mock = MagicMock()
        scalars_mock.all.return_value = audit_rows
        result_mock = MagicMock()
        result_mock.scalars.return_value = scalars_mock
        db.execute = AsyncMock(return_value=result_mock)

        svc = ActionGateService.__new__(ActionGateService)
        svc._db = db
        return svc

    async def test_executed_event_yields_succeeded_true(self):
        svc = self._make_svc([_make_audit_row("executed", {"result": "ok"})])
        action_id = uuid.uuid4()
        result = await svc.get_execution_result(
            action_id, user_id=uuid.uuid4(), tenant_id=uuid.uuid4()
        )
        assert result.succeeded is True
        assert result.event_type == "executed"

    async def test_failed_event_yields_succeeded_false(self):
        svc = self._make_svc([_make_audit_row("failed", {"error": "SMTP timeout"})])
        action_id = uuid.uuid4()
        result = await svc.get_execution_result(
            action_id, user_id=uuid.uuid4(), tenant_id=uuid.uuid4()
        )
        assert result.succeeded is False
        assert result.event_type == "failed"
        assert result.error is not None

    async def test_empty_log_yields_pending(self):
        """Nessun evento 'executed'/'failed' nel log → pending."""
        svc = self._make_svc([_make_audit_row("approved")])
        action_id = uuid.uuid4()
        result = await svc.get_execution_result(
            action_id, user_id=uuid.uuid4(), tenant_id=uuid.uuid4()
        )
        assert result.succeeded is None
        assert result.event_type == "pending"

    async def test_no_log_entries_yields_pending(self):
        svc = self._make_svc([])
        result = await svc.get_execution_result(
            uuid.uuid4(), user_id=uuid.uuid4(), tenant_id=uuid.uuid4()
        )
        assert result.succeeded is None

    async def test_last_execution_event_wins(self):
        """Se ci sono più eventi, l'ultimo executed/failed vince."""
        rows = [
            _make_audit_row("executed", {"result": "ok"}),
            _make_audit_row("failed", {"error": "retry_failed"}),
        ]
        svc = self._make_svc(rows)
        result = await svc.get_execution_result(
            uuid.uuid4(), user_id=uuid.uuid4(), tenant_id=uuid.uuid4()
        )
        # Last in list = last chronologically
        assert result.succeeded is False
        assert result.event_type == "failed"

    async def test_result_action_id_matches_input(self):
        svc = self._make_svc([_make_audit_row("executed")])
        aid = uuid.uuid4()
        result = await svc.get_execution_result(aid, user_id=uuid.uuid4(), tenant_id=uuid.uuid4())
        assert result.action_id == aid


# ── 3. ApproveResult structure ────────────────────────────────────────────────


class TestApproveResult:
    """approve() deve restituire ApproveResult con execution_result embedded."""

    def test_approve_result_importable(self):
        from caro.action_gate.service import ApproveResult

        assert ApproveResult is not None

    def test_approve_result_has_execution_result(self):
        from caro.action_gate.service import ApproveResult, ExecutionResult

        er = ExecutionResult(action_id=uuid.uuid4(), succeeded=True, event_type="executed")
        ar = ApproveResult(
            action_id=uuid.uuid4(),
            action_type="gmail.send_email",
            execution_result=er,
        )
        assert ar.execution_result.succeeded is True
        assert ar.execution_result is er

    def test_approve_result_is_frozen(self):
        from caro.action_gate.service import ApproveResult, ExecutionResult

        er = ExecutionResult(action_id=uuid.uuid4(), succeeded=True, event_type="executed")
        ar = ApproveResult(
            action_id=uuid.uuid4(),
            action_type="gmail.send_email",
            execution_result=er,
        )
        with pytest.raises((AttributeError, TypeError)):
            ar.action_type = "changed"  # type: ignore[misc]
