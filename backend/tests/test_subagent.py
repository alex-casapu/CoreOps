"""
Tests for F2 — Subagent Delegation (ADR-019).
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from caro.action_gate.models import RiskLevel
from caro.orchestrator.subagent import SubagentRunner
from caro.tool_runner.runner import Tool


def _make_runner(tools: dict[str, RiskLevel] | None = None) -> MagicMock:
    runner = MagicMock()
    _tools: dict[str, Tool] = {}
    for name, risk in (tools or {}).items():
        _tools[name] = Tool(name=name, risk_level=risk, handler=AsyncMock(), description="")
    runner._tools = _tools
    runner.registered_tools = lambda: list(_tools.keys())
    runner.execute = AsyncMock(return_value="tool result")
    return runner


def _make_privacy_router(*responses: str) -> MagicMock:
    """
    Returns a mock PrivacyRouter whose chat() yields one response per call.
    """
    pr = MagicMock()
    call_count = 0

    async def _chat(**_kwargs):
        nonlocal call_count
        idx = min(call_count, len(responses) - 1)
        call_count += 1
        for char in responses[idx]:
            yield char

    pr.chat = _chat
    return pr


def _make_subagent(runner=None, privacy_router=None) -> SubagentRunner:
    return SubagentRunner(
        runner=runner or _make_runner(),
        privacy_router=privacy_router or _make_privacy_router("Final answer."),
        db=MagicMock(),
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
    )


# ── returns final answer when no tool call block present ──────────────────────


@pytest.mark.asyncio
async def test_returns_direct_answer_without_tool_call() -> None:
    pr = _make_privacy_router("Here is your analysis.")
    agent = _make_subagent(privacy_router=pr)
    result = await agent.run("Summarise my week")
    assert result == "Here is your analysis."


# ── max 5 iterations cap ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_max_iterations_respected() -> None:
    tool_response = '```json\n{"tool": "memory_read", "params": {}}\n```'
    # Respond with a tool call every iteration (never terminates naturally)
    pr = _make_privacy_router(*([tool_response] * 10))
    runner = _make_runner({"memory_read": RiskLevel.READ_ONLY})

    agent = _make_subagent(runner=runner, privacy_router=pr)
    result = await agent.run("Do something complex")

    # Should stop after 5 iterations, returning the last LLM response
    assert runner.execute.call_count <= 5
    # Result should be the last tool_response (last_response)
    assert result == tool_response


# ── READ_ONLY enforcement ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_write_tool_is_blocked() -> None:
    tool_call = '```json\n{"tool": "email.send", "params": {"to": "x@y.com"}}\n```'
    # First turn: tool call; second turn: final answer
    pr = _make_privacy_router(tool_call, "Blocked, here is the summary.")
    runner = _make_runner({"email.send": RiskLevel.WRITE_EXTERNAL})

    agent = _make_subagent(runner=runner, privacy_router=pr)
    await agent.run("Send an email for me")

    # execute should never be called for write tools
    runner.execute.assert_not_called()


@pytest.mark.asyncio
async def test_read_only_tool_executes_normally() -> None:
    tool_call = '```json\n{"tool": "memory_read", "params": {}}\n```'
    pr = _make_privacy_router(tool_call, "Here are the results.")
    runner = _make_runner({"memory_read": RiskLevel.READ_ONLY})

    agent = _make_subagent(runner=runner, privacy_router=pr)
    await agent.run("Read my memory")

    runner.execute.assert_called_once_with(
        "memory_read",
        params={},
        user_context=agent._runner.execute.call_args.kwargs.get("user_context"),
        db=agent._db,
    )


# ── malformed tool call JSON ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_malformed_json_returns_response() -> None:
    bad_tool_call = "```json\n{not valid json}\n```"
    pr = _make_privacy_router(bad_tool_call)
    runner = _make_runner()

    agent = _make_subagent(runner=runner, privacy_router=pr)
    result = await agent.run("Do something")

    # Should return the raw response without crashing
    assert bad_tool_call in result
    runner.execute.assert_not_called()


# ── depth guard (is_subagent flag) tested via graph state ────────────────────


def test_subagent_runner_exists_and_is_importable() -> None:
    from caro.orchestrator.subagent import SubagentRunner as ImportedRunner

    assert ImportedRunner is SubagentRunner


# ── parent memory context is injected ─────────────────────────────────────────


@pytest.mark.asyncio
async def test_parent_memory_context_included() -> None:
    captured_messages: list[list[dict]] = []

    async def _recording_chat(**kwargs):
        captured_messages.append(kwargs.get("messages", []))
        for char in "Final answer.":
            yield char

    pr = MagicMock()
    pr.chat = _recording_chat

    agent = _make_subagent(privacy_router=pr)
    await agent.run("Analyse my week", parent_memory_context="User is Alex, CTO.")

    assert captured_messages
    system_msg = captured_messages[0][0]
    assert system_msg["role"] == "system"
    assert "User is Alex, CTO." in system_msg["content"]
