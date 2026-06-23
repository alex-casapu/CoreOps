"""
Task 2 — Tool observation format tests.

Verifica che:
  1. format_tool_observation() anteponga "[status: ok]" / "[status: error]" al content.
  2. Il marker di status sia sempre la prima riga del testo (il LLM lo vede subito).
  3. In caso di error, la riga error: <desc> sia inclusa.
  4. Il content originale sia preservato integralmente dopo il marker.
  5. react_loop costruisce i tool_result_message con l'osservazione formattata
     (integrazione: verifica che result_str contenga "[status:").
"""

from __future__ import annotations

# ── 1. format_tool_observation ───────────────────────────────────────────────


class TestFormatToolObservation:
    """L'header di status deve essere la prima riga — sempre."""

    def _fmt(self, **kwargs):
        from caro.orchestrator.tools import ToolResult, format_tool_observation

        return format_tool_observation(ToolResult(**kwargs))

    def test_ok_prefix_present(self):
        obs = self._fmt(status="ok", content="5 email trovate")
        assert obs.startswith("[status: ok]"), f"Got: {obs!r}"

    def test_error_prefix_present(self):
        obs = self._fmt(
            status="error",
            content="[ERRORE] qualcosa è andato storto",
            error="TimeoutError: timed out",
        )
        assert obs.startswith("[status: error]"), f"Got: {obs!r}"

    def test_partial_prefix_present(self):
        obs = self._fmt(status="partial", content="[PARZIALE] 3/10 caricati")
        assert obs.startswith("[status: partial]"), f"Got: {obs!r}"

    def test_error_line_includes_error_field(self):
        obs = self._fmt(
            status="error",
            content="[ERRORE] fallito",
            error="ConnectionError: refused",
        )
        assert "ConnectionError: refused" in obs

    def test_ok_does_not_include_error_line(self):
        obs = self._fmt(status="ok", content="tutto ok")
        assert "error:" not in obs.lower().split("\n")[0]  # first line clean

    def test_content_preserved_after_header(self):
        body = "## Email recenti\n- item1\n- item2"
        obs = self._fmt(status="ok", content=body)
        assert body in obs

    def test_error_content_preserved(self):
        body = "[ERRORE] nessun connector attivo"
        obs = self._fmt(status="error", content=body, error="connection_required")
        assert body in obs

    def test_first_line_is_status_header(self):
        obs = self._fmt(status="ok", content="line1\nline2")
        first_line = obs.split("\n")[0]
        assert first_line.startswith("[status:")

    def test_error_with_none_error_field(self):
        """error=None deve comunque produrre un header valido."""
        obs = self._fmt(status="error", content="[ERRORE] x", error=None)
        assert obs.startswith("[status: error]")


# ── 2. Differenziazione ok vs error ─────────────────────────────────────────


class TestObservationDifferentiation:
    """Le osservazioni ok e error devono essere inequivocabilmente diverse."""

    def _fmt(self, **kwargs):
        from caro.orchestrator.tools import ToolResult, format_tool_observation

        return format_tool_observation(ToolResult(**kwargs))

    def test_ok_and_error_differ(self):
        ok_obs = self._fmt(status="ok", content="successo")
        err_obs = self._fmt(status="error", content="[ERRORE] fallito", error="boom")
        assert ok_obs != err_obs

    def test_llm_cannot_confuse_ok_for_error(self):
        """Un'osservazione ok non deve contenere '[status: error]'."""
        obs = self._fmt(status="ok", content="operazione riuscita")
        assert "[status: error]" not in obs

    def test_llm_cannot_confuse_error_for_ok(self):
        """Un'osservazione error non deve contenere '[status: ok]'."""
        obs = self._fmt(status="error", content="[ERRORE] qualcosa", error="x")
        assert "[status: ok]" not in obs
