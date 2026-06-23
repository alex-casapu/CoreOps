"""
Task Ledger — tracks tool-call progress within a ReAct loop iteration.

The ledger is stored as a plain JSON-serializable list in OrchestratorState
so LangGraph can checkpoint it between conversation turns.

Each tool call in react_loop:
  1. Calls ledger.add(tool_name) → gets a task_id → status="running"
  2. On ToolResult.status=="ok"  → ledger.complete(task_id, result_summary)
  3. On ToolResult.status=="error" → ledger.fail(task_id, error)

format_ledger_for_prompt(ledger) produces a text block injected into the
system prompt so the LLM knows what it has already done this session and
does not repeat completed steps or claim completion of failed ones.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

# ── TaskLedgerEntry ───────────────────────────────────────────────────────────


@dataclass
class TaskLedgerEntry:
    """
    One tool-call record in the task ledger.

    Fields
    ------
    task_id        : Unique ID for this entry (UUID string).
    tool_name      : Name of the tool called.
    status         : "running" | "completed" | "failed"
    result_summary : Short description of what was returned (completed only).
    error          : Error description (failed only).
    started_at     : ISO timestamp when the entry was created.
    """

    task_id: str
    tool_name: str
    status: str  # "running" | "completed" | "failed"
    result_summary: str | None = None
    error: str | None = None
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict for LangGraph checkpointing."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TaskLedgerEntry:
        return cls(
            task_id=data["task_id"],
            tool_name=data["tool_name"],
            status=data["status"],
            result_summary=data.get("result_summary"),
            error=data.get("error"),
            started_at=data.get("started_at", datetime.now(UTC).isoformat()),
        )


# ── TaskLedger ────────────────────────────────────────────────────────────────


class TaskLedger:
    """
    In-memory task ledger for one ReAct session.

    Can be serialized to/from a plain list of dicts for LangGraph checkpointing.
    """

    def __init__(self) -> None:
        self._entries: dict[str, TaskLedgerEntry] = {}

    @property
    def entries(self) -> list[TaskLedgerEntry]:
        return list(self._entries.values())

    def add(self, *, tool_name: str) -> str:
        """Register a new tool call as 'running'. Returns the task_id."""
        task_id = str(uuid.uuid4())
        self._entries[task_id] = TaskLedgerEntry(
            task_id=task_id, tool_name=tool_name, status="running"
        )
        return task_id

    def get(self, task_id: str) -> TaskLedgerEntry | None:
        """Return the entry for task_id, or None if not found."""
        return self._entries.get(task_id)

    def complete(self, task_id: str, *, result_summary: str | None = None) -> None:
        """Mark a task as completed with an optional result summary."""
        entry = self._entries.get(task_id)
        if entry is not None:
            self._entries[task_id] = TaskLedgerEntry(
                task_id=entry.task_id,
                tool_name=entry.tool_name,
                status="completed",
                result_summary=result_summary,
                started_at=entry.started_at,
            )

    def fail(self, task_id: str, *, error: str | None = None) -> None:
        """Mark a task as failed with an optional error description."""
        entry = self._entries.get(task_id)
        if entry is not None:
            self._entries[task_id] = TaskLedgerEntry(
                task_id=entry.task_id,
                tool_name=entry.tool_name,
                status="failed",
                error=error,
                started_at=entry.started_at,
            )

    def to_list(self) -> list[dict[str, Any]]:
        """Serialize to a JSON-safe list of dicts for LangGraph checkpointing."""
        return [e.to_dict() for e in self._entries.values()]

    @classmethod
    def from_list(cls, data: list[dict[str, Any]]) -> TaskLedger:
        """Reconstruct a TaskLedger from a serialized list (from checkpoint)."""
        ledger = cls()
        for item in data:
            entry = TaskLedgerEntry.from_dict(item)
            ledger._entries[entry.task_id] = entry
        return ledger


# ── Prompt formatter ──────────────────────────────────────────────────────────

_STATUS_ICONS = {
    "completed": "✅",
    "failed": "❌",
    "running": "⏳",
}


def format_ledger_for_prompt(ledger: TaskLedger) -> str:
    """
    Produce a human-readable task ledger for injection into the system prompt.

    The LLM uses this to know what it has already done so it:
      - Does NOT repeat completed steps
      - Does NOT claim success for failed steps
      - Knows which steps are still in progress
    """
    entries = ledger.entries
    if not entries:
        return "## Task ledger\n\n*(No tool calls recorded yet this session.)*"

    lines: list[str] = ["## Task ledger\n"]
    for e in entries:
        icon = _STATUS_ICONS.get(e.status, "?")
        line = f"{icon} **{e.tool_name}** — {e.status}"
        if e.result_summary:
            line += f": {e.result_summary}"
        if e.error:
            line += f" [error: {e.error}]"
        lines.append(line)

    return "\n".join(lines)
