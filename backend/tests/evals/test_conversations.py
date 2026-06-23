"""
Eval smoke tests — run with MOCK_LLM=true so no real API calls are made.

These tests verify that the orchestrator pipeline is wired correctly and
produces non-empty, non-error responses for representative inputs.

CI: `continue-on-error: true` so failures are reported but do not block merge.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

# ── Load eval cases from YAML ─────────────────────────────────────────────────

_EVALS_FILE = Path(__file__).parent / "conversations.yaml"
_cases: list[dict[str, Any]] = yaml.safe_load(_EVALS_FILE.read_text())["cases"]


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _force_mock_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure privacy router always uses the mock regardless of env."""
    from caro import config as cfg_module

    # Reset cached singleton so get_settings() re-reads with mock_llm=True
    cfg_module._settings = None
    monkeypatch.setenv("MOCK_LLM", "true")
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    yield
    cfg_module._settings = None


# ── Helpers ───────────────────────────────────────────────────────────────────


async def _run_case(user_input: str) -> tuple[str, str]:
    """
    Call run_orchestrator with a mock session_factory and return (content, intent).

    We don't need a real DB for evals — we only need the orchestrator to
    produce tokens.  The LLMCallLog write is expected to fail (no real DB);
    we suppress that error.
    """
    import asyncio
    import uuid
    from unittest.mock import AsyncMock, MagicMock

    from caro.orchestrator import runtime as rt_module

    # Reset lru_cache so _force_mock_llm takes effect
    rt_module._get_privacy_router.cache_clear()

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock(side_effect=Exception("no real DB in eval"))
    mock_db.execute = AsyncMock(
        return_value=MagicMock(
            scalar_one_or_none=MagicMock(return_value=None),
            scalars=MagicMock(return_value=MagicMock(all=MagicMock(return_value=[]))),
        )
    )
    mock_db.__aenter__ = AsyncMock(return_value=mock_db)
    mock_db.__aexit__ = AsyncMock(return_value=False)

    mock_factory = MagicMock()
    mock_factory.return_value = mock_db

    tokens: list[str] = []

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("caro.db.rls.set_tenant_context", AsyncMock())

        run = await rt_module.run_orchestrator(
            conversation_id=uuid.uuid4(),
            user_message=user_input,
            recent_messages=[],
            session_factory=mock_factory,
            user_id=None,
            tenant_id=None,
        )

        async for item in run:
            if isinstance(item, str):
                tokens.append(item)

        await asyncio.wait_for(run.wait(), timeout=10.0)

    content = "".join(tokens)
    return content, ""


# ── Parametrised tests ────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("case", _cases, ids=[c["id"] for c in _cases])
async def test_eval_case(case: dict[str, Any]) -> None:
    content, _intent = await _run_case(case["input"])

    # Response must be non-empty
    assert content, f"[{case['id']}] Got empty response"

    # Response must meet minimum length
    min_len: int = case.get("min_length", 10)
    assert len(content) >= min_len, (
        f"[{case['id']}] Response too short ({len(content)} < {min_len}): {content!r}"
    )

    # Response must not contain error indicators
    for forbidden in case.get("must_not_contain", []):
        assert forbidden not in content, (
            f"[{case['id']}] Response contains forbidden string {forbidden!r}: {content!r}"
        )
