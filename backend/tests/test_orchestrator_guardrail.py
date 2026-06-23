"""
Tests for the ReAct unbacked-action guardrail (orchestrator/graph.py).

Bug fixed: weaker models reply "La bozza è pronta, clicca Approva" WITHOUT
calling the write tool, so no PendingAction is created and the Actions panel
is empty — the user is told to approve a card that does not exist.

The guardrail detects this (claim of a draft + pending_action_id is None) and
forces ONE corrective iteration that makes the model actually call the write
tool. If the retry also fails, the false claim is never streamed.

These tests script the LLM (no network) and stub the ToolExecutor (no DB), so
they are fully deterministic.
"""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from caro.orchestrator.graph import _UNBACKED_ACTION_RE, react_loop
from caro.orchestrator.tools import ToolResult
from caro.privacy_router.client import ModelTier, ToolCall


# ── Scripted LLM ──────────────────────────────────────────────────────────────


class _ScriptedRouter:
    """Fake PrivacyRouter: each chat_with_tools() call replays one scripted turn.

    script: list of (text, tool_calls) — text is streamed token-by-token,
    tool_calls populate the in-place ToolCallResult.
    """

    def __init__(self, script: list[tuple[str, list[ToolCall]]]) -> None:
        self._script = script
        self.calls = 0

    async def chat_with_tools(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: Any = None,
        tier: ModelTier = ModelTier.PREMIUM,
        tenant_id: Any = None,
        stats: Any = None,
        tool_call_result: Any = None,
    ):
        text, tool_calls = self._script[self.calls]
        self.calls += 1
        if tool_call_result is not None:
            tool_call_result.tool_calls = list(tool_calls)
            tool_call_result.finish_reason = "tool_calls" if tool_calls else "stop"
        for ch in text:
            yield ch


def _email_send_call() -> ToolCall:
    return ToolCall(
        id="call_1",
        name="email_send",
        arguments={"to": "a@b.com", "subject": "x", "body": "y"},
    )


def _base_state() -> dict[str, Any]:
    return {
        "messages": [
            {"role": "system", "content": "sei Caro"},
            {"role": "user", "content": "manda una mail a a@b.com"},
        ],
        "user_id_str": str(uuid.uuid4()),
        "tenant_id_str": str(uuid.uuid4()),
        "memory_context": None,
        "task_ledger": [],
        "_token_stream": None,
        "intent": None,
        "connected_providers": [],
        "tool_results": None,
        "pending_action_id": None,
        "connection_required": None,
        "is_subagent": False,
        "composio_schemas": [],
        "response_content": "",
        "call_stats": None,
    }


def _patch_tools(executor: MagicMock):
    """Patch the symbols react_loop imports from caro.orchestrator.tools."""
    return (
        patch("caro.orchestrator.tools.get_tool_definitions", new=AsyncMock(return_value=[])),
        patch("caro.orchestrator.tools.ToolExecutor", new=MagicMock(return_value=executor)),
    )


def _executor_creating_action(pa_id: str) -> MagicMock:
    ex = MagicMock()
    ex.execute = AsyncMock(
        return_value=ToolResult(
            status="partial",
            content="[IN ATTESA DI APPROVAZIONE] bozza creata",
            pending_action_id=pa_id,
        )
    )
    return ex


# ── Guardrail behaviour ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_guardrail_forces_tool_call_when_draft_claimed_without_action() -> None:
    """Model claims a draft but calls no tool → guardrail forces a corrective
    iteration; the write tool runs and a PendingAction is created."""
    pa_id = str(uuid.uuid4())
    router = _ScriptedRouter(
        [
            ("La bozza è pronta per la tua revisione. Clicca su Approva.", []),  # hallucination
            ("", [_email_send_call()]),  # corrective retry → real tool call
            ("Ecco fatto, la bozza è in attesa di approvazione.", []),  # final text
        ]
    )
    executor = _executor_creating_action(pa_id)
    p1, p2 = _patch_tools(executor)
    with p1, p2:
        result = await react_loop(_base_state(), privacy_router=router, db=MagicMock())

    assert result["pending_action_id"] == pa_id
    executor.execute.assert_awaited_once()
    assert router.calls == 3  # claim → retry(tool) → final


@pytest.mark.asyncio
async def test_no_guardrail_when_tool_called_directly() -> None:
    """Model calls the write tool on the first turn → no corrective retry."""
    pa_id = str(uuid.uuid4())
    router = _ScriptedRouter(
        [
            ("", [_email_send_call()]),
            ("La bozza è pronta per la tua revisione.", []),
        ]
    )
    executor = _executor_creating_action(pa_id)
    p1, p2 = _patch_tools(executor)
    with p1, p2:
        result = await react_loop(_base_state(), privacy_router=router, db=MagicMock())

    assert result["pending_action_id"] == pa_id
    assert router.calls == 2  # no extra corrective call


@pytest.mark.asyncio
async def test_guardrail_safety_net_when_retry_also_fails() -> None:
    """If the model claims a draft twice and never calls the tool, the false
    claim is replaced with an honest message and no action is reported."""
    router = _ScriptedRouter(
        [
            ("La bozza è pronta, clicca Approva.", []),  # claim 1 → triggers retry
            ("La bozza è pronta per la tua revisione.", []),  # claim 2 → unrecovered
        ]
    )
    executor = _executor_creating_action(str(uuid.uuid4()))  # never called
    p1, p2 = _patch_tools(executor)
    with p1, p2:
        result = await react_loop(_base_state(), privacy_router=router, db=MagicMock())

    assert result["pending_action_id"] is None
    assert "Non sono riuscito" in result["response_content"]
    executor.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_normal_reply_not_affected_by_guardrail() -> None:
    """A plain reply that makes no draft claim streams through unchanged."""
    router = _ScriptedRouter([("Hai 3 nuove email importanti.", [])])
    executor = _executor_creating_action(str(uuid.uuid4()))
    p1, p2 = _patch_tools(executor)
    with p1, p2:
        result = await react_loop(_base_state(), privacy_router=router, db=MagicMock())

    assert result["response_content"] == "Hai 3 nuove email importanti."
    assert result["pending_action_id"] is None
    assert router.calls == 1


# ── Regex unit tests ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "La bozza è pronta per la tua revisione",
        "La bozza e pronta",
        "Ho preparato l'email",
        "Il messaggio è in attesa di approvazione",
        'Clicca su "Approva" per inviare',
        "Trovi tutto nel pannello Azioni",
        "Clicca Approva per inviarla",
        "The draft is ready for your review",
    ],
)
def test_regex_matches_draft_claims(text: str) -> None:
    assert _UNBACKED_ACTION_RE.search(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        "Hai 3 nuove email importanti.",
        "Ecco il riassunto della tua giornata.",
        "Non ho trovato eventi in calendario.",
        "PONG",
    ],
)
def test_regex_ignores_innocent_replies(text: str) -> None:
    assert _UNBACKED_ACTION_RE.search(text) is None
