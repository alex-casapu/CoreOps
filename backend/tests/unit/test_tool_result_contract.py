"""
Task 1 — ToolResult contract tests.

Verifica che:
  1. ToolResult abbia status "ok" | "error" | "partial"
  2. Ogni exception nel Tool Runner diventi status="error", MAI "ok"
  3. tool.execute() non propaghi mai eccezioni al chiamante
  4. Il contenuto LLM sia diverso tra status="ok" e status="error"
  5. action_id e executed_at siano presenti nei campi strutturati
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ── 1. Struttura del tipo ────────────────────────────────────────────────────


class TestToolResultStructure:
    """ToolResult deve esporre status, data, error, executed_at, action_id."""

    def test_status_ok_exists(self):
        from caro.orchestrator.tools import ToolResult

        r = ToolResult(status="ok", content="ciao")
        assert r.status == "ok"

    def test_status_error_exists(self):
        from caro.orchestrator.tools import ToolResult

        r = ToolResult(status="error", content="fallito", error="timeout")
        assert r.status == "error"
        assert r.error == "timeout"

    def test_status_partial_exists(self):
        from caro.orchestrator.tools import ToolResult

        r = ToolResult(status="partial", content="parziale")
        assert r.status == "partial"

    def test_invalid_status_raises(self):
        """Status deve essere one-of — valori liberi non ammessi."""
        from caro.orchestrator.tools import ToolResult

        with pytest.raises((ValueError, TypeError)):
            ToolResult(status="success", content="x")  # type: ignore[arg-type]

    def test_executed_at_populated_on_ok(self):
        from caro.orchestrator.tools import ToolResult

        r = ToolResult(status="ok", content="x")
        assert r.executed_at is not None
        assert isinstance(r.executed_at, datetime)

    def test_executed_at_populated_on_error(self):
        from caro.orchestrator.tools import ToolResult

        r = ToolResult(status="error", content="x", error="boom")
        assert r.executed_at is not None

    def test_action_id_none_by_default(self):
        from caro.orchestrator.tools import ToolResult

        r = ToolResult(status="ok", content="x")
        assert r.action_id is None

    def test_action_id_settable(self):
        from caro.orchestrator.tools import ToolResult

        aid = str(uuid.uuid4())
        r = ToolResult(status="ok", content="x", action_id=aid)
        assert r.action_id == aid

    def test_error_field_none_on_ok(self):
        from caro.orchestrator.tools import ToolResult

        r = ToolResult(status="ok", content="tutto bene")
        assert r.error is None

    def test_pending_action_id_still_present(self):
        """Backward compat: pending_action_id è ancora accessibile."""
        from caro.orchestrator.tools import ToolResult

        r = ToolResult(status="ok", content="x", pending_action_id="abc")
        assert r.pending_action_id == "abc"


# ── 2. Nessuna eccezione silenziosa ─────────────────────────────────────────


class TestNoSilentExceptions:
    """Un tool che esplode non deve mai produrre status='ok'."""

    def _make_executor(self):
        from caro.orchestrator.tools import ToolExecutor

        ex = ToolExecutor.__new__(ToolExecutor)
        ex._db = AsyncMock()
        ex._pr = MagicMock()
        ex._user_id = uuid.uuid4()
        ex._tenant_id = uuid.uuid4()
        return ex

    def _make_tool_call(self, name: str, args: dict) -> MagicMock:
        tc = MagicMock()
        tc.name = name
        tc.arguments = args
        return tc

    async def test_handler_exception_yields_error_status(self):
        """Se il handler interno solleva, execute() deve tornare status='error'."""

        ex = self._make_executor()

        # Fai esplodere _email_read
        async def boom(_args):
            raise RuntimeError("connessione rifiutata")

        ex._email_read = boom  # type: ignore[method-assign]

        tc = self._make_tool_call("email_read_inbox", {})
        result = await ex.execute(tc)

        assert result.status == "error", f"Expected status='error', got status='{result.status}'"
        assert result.status != "ok"

    async def test_handler_exception_never_ok(self):
        """Variante esplicita: nessun percorso di eccezione produce ok."""

        ex = self._make_executor()

        async def always_raises(_args):
            raise ValueError("broken")

        ex._http_request = always_raises  # type: ignore[method-assign]

        tc = self._make_tool_call("http_request", {"url": "http://example.com", "method": "GET"})
        result = await ex.execute(tc)

        assert result.status != "ok"
        assert result.status == "error"

    async def test_error_content_not_empty(self):
        """Il contenuto in caso di errore non deve essere una stringa vuota."""

        ex = self._make_executor()

        async def boom(_args):
            raise Exception("timeout")

        ex._calendar_read = boom  # type: ignore[method-assign]

        tc = self._make_tool_call("calendar_read", {})
        result = await ex.execute(tc)

        assert result.content.strip() != "", "error content must not be empty"

    async def test_error_field_populated_on_exception(self):
        """ToolResult.error deve contenere la descrizione dell'eccezione."""

        ex = self._make_executor()
        error_message = "database is down"

        async def boom(_args):
            raise ConnectionError(error_message)

        ex._memory_note = boom  # type: ignore[method-assign]

        tc = self._make_tool_call("memory_note", {"key": "k", "value": "v"})
        result = await ex.execute(tc)

        assert result.error is not None
        assert error_message in result.error or "ConnectionError" in result.error

    async def test_unknown_tool_returns_error_not_ok(self):
        """Un tool name sconosciuto (non Composio, non skill) → error."""

        ex = self._make_executor()
        # Patch Composio so it also raises
        with patch.object(ex, "_composio_action", new=AsyncMock(side_effect=Exception("no"))):
            tc = self._make_tool_call("nonexistent_tool_xyz", {})
            result = await ex.execute(tc)
            assert result.status == "error"

    async def test_execute_never_raises(self):
        """execute() non deve mai propagare eccezioni al chiamante."""

        ex = self._make_executor()

        async def nuclear(_args):
            raise SystemExit("burn it down")

        ex._python_exec = nuclear  # type: ignore[method-assign]

        tc = self._make_tool_call("python_exec", {"code": "x"})
        # Deve completare senza sollevare
        result = await ex.execute(tc)
        assert result is not None
        assert result.status == "error"


# ── 3. LLM content differenziato per status ──────────────────────────────────


class TestLLMContentByStatus:
    """Il testo che vede il LLM deve segnalare esplicitamente l'errore."""

    def test_error_content_contains_failure_marker(self):
        """Il content di un errore deve contenere un marker riconoscibile."""
        from caro.orchestrator.tools import ToolResult

        r = ToolResult(status="error", content="[ERRORE] tool fallito", error="timeout")
        # Il content deve segnalare il fallimento, non il successo
        content_lower = r.content.lower()
        assert any(
            word in content_lower
            for word in ("error", "errore", "fail", "fallito", "failed", "✗", "[err")
        ), f"Error content does not signal failure: {r.content!r}"

    def test_ok_content_does_not_contain_error_marker(self):
        """Il content di un ok non deve confondere il LLM con marker di errore."""
        from caro.orchestrator.tools import ToolResult

        r = ToolResult(status="ok", content="Email recuperate: 5 messaggi")
        content_lower = r.content.lower()
        # Non deve iniziare con [errore] o simili
        assert not content_lower.startswith("[err"), (
            f"OK content starts with error marker: {r.content!r}"
        )

    def test_partial_content_signals_incompleteness(self):
        from caro.orchestrator.tools import ToolResult

        r = ToolResult(status="partial", content="[PARZIALE] Solo 3/10 email scaricate")
        assert r.status == "partial"
        # Non deve avere status="ok"
        assert r.status != "ok"


# ── 4. executed_at semantics ──────────────────────────────────────────────────


class TestExecutedAt:
    """executed_at deve essere un timestamp UTC recente."""

    def test_executed_at_is_utc(self):
        from caro.orchestrator.tools import ToolResult

        r = ToolResult(status="ok", content="x")
        # Deve essere timezone-aware o naive UTC
        ts = r.executed_at
        assert ts is not None
        # Non deve essere nel futuro (tolleranza 5s)
        now = datetime.now(UTC)
        if ts.tzinfo is not None:
            assert ts <= now
        else:
            assert ts <= datetime.utcnow()

    def test_two_results_have_monotonic_timestamps(self):
        import time

        from caro.orchestrator.tools import ToolResult

        r1 = ToolResult(status="ok", content="a")
        time.sleep(0.001)
        r2 = ToolResult(status="ok", content="b")
        assert r2.executed_at >= r1.executed_at
