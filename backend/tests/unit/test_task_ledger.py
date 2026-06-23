"""
Task 5 — Task ledger persisted in OrchestratorState.

Verifica che:
  1. TaskLedgerEntry esiste con id, tool_name, status, result_summary, error.
  2. I tre stati validi sono: "running" | "completed" | "failed".
  3. TaskLedger.add() crea un'entry "running".
  4. TaskLedger.complete() aggiorna status → "completed" e salva result_summary.
  5. TaskLedger.fail() aggiorna status → "failed" e salva error.
  6. format_ledger_for_prompt() produce un testo leggibile per il LLM.
  7. Il ledger è serializzabile in JSON (per il checkpoint LangGraph).
  8. Il completamento di un task non rimuove le entry precedenti (log append-only).
"""

from __future__ import annotations

import json
import uuid

# ── 1. TaskLedgerEntry contract ───────────────────────────────────────────────


class TestTaskLedgerEntry:
    """TaskLedgerEntry deve avere tutti i campi necessari."""

    def _entry(self, **kwargs):
        from caro.orchestrator.task_ledger import TaskLedgerEntry

        defaults = {
            "task_id": str(uuid.uuid4()),
            "tool_name": "email_read_inbox",
            "status": "running",
        }
        return TaskLedgerEntry(**{**defaults, **kwargs})

    def test_has_task_id(self):
        e = self._entry()
        assert e.task_id is not None

    def test_status_running(self):
        e = self._entry(status="running")
        assert e.status == "running"

    def test_status_completed(self):
        e = self._entry(status="completed", result_summary="ok")
        assert e.status == "completed"

    def test_status_failed(self):
        e = self._entry(status="failed", error="timeout")
        assert e.status == "failed"

    def test_result_summary_none_by_default(self):
        e = self._entry()
        assert e.result_summary is None

    def test_error_none_by_default(self):
        e = self._entry()
        assert e.error is None

    def test_json_serializable(self):
        e = self._entry(status="completed", result_summary="5 emails")
        # Must be serializable for LangGraph checkpoint
        d = e.to_dict()
        assert isinstance(d, dict)
        json.dumps(d)  # must not raise


# ── 2. TaskLedger operations ──────────────────────────────────────────────────


class TestTaskLedger:
    """TaskLedger deve gestire il ciclo di vita delle task entries."""

    def _ledger(self):
        from caro.orchestrator.task_ledger import TaskLedger

        return TaskLedger()

    def test_add_returns_task_id(self):
        ledger = self._ledger()
        task_id = ledger.add(tool_name="email_read_inbox")
        assert isinstance(task_id, str)
        assert len(task_id) > 0

    def test_add_creates_running_entry(self):
        ledger = self._ledger()
        task_id = ledger.add(tool_name="calendar_read")
        entry = ledger.get(task_id)
        assert entry is not None
        assert entry.status == "running"

    def test_complete_updates_status(self):
        ledger = self._ledger()
        task_id = ledger.add(tool_name="email_read_inbox")
        ledger.complete(task_id, result_summary="5 emails found")
        entry = ledger.get(task_id)
        assert entry.status == "completed"
        assert entry.result_summary == "5 emails found"

    def test_fail_updates_status(self):
        ledger = self._ledger()
        task_id = ledger.add(tool_name="http_request")
        ledger.fail(task_id, error="ConnectionError: refused")
        entry = ledger.get(task_id)
        assert entry.status == "failed"
        assert entry.error == "ConnectionError: refused"

    def test_completed_entry_preserved(self):
        """I task completati rimangono nel ledger."""
        ledger = self._ledger()
        task_id = ledger.add(tool_name="python_exec")
        ledger.complete(task_id, result_summary="script ok")
        assert ledger.get(task_id) is not None
        assert len(ledger.entries) == 1

    def test_multiple_entries_independent(self):
        ledger = self._ledger()
        t1 = ledger.add(tool_name="email_read_inbox")
        t2 = ledger.add(tool_name="calendar_read")
        ledger.complete(t1, result_summary="emails ok")
        ledger.fail(t2, error="no connector")
        assert ledger.get(t1).status == "completed"
        assert ledger.get(t2).status == "failed"

    def test_get_unknown_returns_none(self):
        ledger = self._ledger()
        assert ledger.get("nonexistent-id") is None

    def test_to_list_is_json_serializable(self):
        ledger = self._ledger()
        t = ledger.add(tool_name="slack_read_messages")
        ledger.complete(t, result_summary="3 msgs")
        data = ledger.to_list()
        assert isinstance(data, list)
        json.dumps(data)  # must not raise

    def test_from_list_round_trips(self):
        ledger = self._ledger()
        t = ledger.add(tool_name="python_exec")
        ledger.fail(t, error="exit code 1")
        data = ledger.to_list()
        # Reconstruct from serialized list
        from caro.orchestrator.task_ledger import TaskLedger

        ledger2 = TaskLedger.from_list(data)
        assert ledger2.get(t).status == "failed"
        assert ledger2.get(t).error == "exit code 1"


# ── 3. format_ledger_for_prompt ───────────────────────────────────────────────


class TestFormatLedgerForPrompt:
    """Il testo del ledger deve dare al LLM un quadro chiaro di cosa è stato fatto."""

    def _ledger_with_entries(self):
        from caro.orchestrator.task_ledger import TaskLedger

        ledger = TaskLedger()
        t1 = ledger.add(tool_name="email_read_inbox")
        ledger.complete(t1, result_summary="5 emails found")
        t2 = ledger.add(tool_name="calendar_read")
        ledger.fail(t2, error="no connector")
        ledger.add(tool_name="python_exec")  # still running
        return ledger

    def test_format_not_empty(self):
        from caro.orchestrator.task_ledger import format_ledger_for_prompt

        ledger = self._ledger_with_entries()
        text = format_ledger_for_prompt(ledger)
        assert text.strip() != ""

    def test_completed_marked_in_prompt(self):
        from caro.orchestrator.task_ledger import format_ledger_for_prompt

        ledger = self._ledger_with_entries()
        text = format_ledger_for_prompt(ledger)
        assert "completed" in text.lower() or "✅" in text or "done" in text.lower()

    def test_failed_marked_in_prompt(self):
        from caro.orchestrator.task_ledger import format_ledger_for_prompt

        ledger = self._ledger_with_entries()
        text = format_ledger_for_prompt(ledger)
        assert "failed" in text.lower() or "❌" in text or "error" in text.lower()

    def test_empty_ledger_returns_no_task_text(self):
        from caro.orchestrator.task_ledger import TaskLedger, format_ledger_for_prompt

        text = format_ledger_for_prompt(TaskLedger())
        assert text is not None
        # Empty ledger still produces a valid string
        assert isinstance(text, str)
