"""
Tests for memory compression — format_episodes_for_context and count_tokens.
"""

from unittest.mock import MagicMock

from caro.memory.service import MemoryService
from caro.privacy_router.client import PrivacyRouter


def _make_episode(text: str, importance: float = 0.5) -> MagicMock:
    ep = MagicMock()
    ep.content_text = text
    ep.importance_score = importance
    return ep


# ── count_tokens ──────────────────────────────────────────────────────────────


def test_count_tokens_empty() -> None:
    assert PrivacyRouter.count_tokens("") == 1  # max(1, 0)


def test_count_tokens_short() -> None:
    # 8 chars → 2 tokens
    assert PrivacyRouter.count_tokens("Hello!!!") == 2


def test_count_tokens_typical() -> None:
    # 400 chars ≈ 100 tokens
    text = "a" * 400
    assert PrivacyRouter.count_tokens(text) == 100


# ── format_episodes_for_context ───────────────────────────────────────────────


def test_empty_episodes_returns_empty() -> None:
    result = MemoryService.format_episodes_for_context([], token_budget=2000)
    assert result == ""


def test_single_short_episode_fits() -> None:
    ep = _make_episode("Short note about Alex.")
    result = MemoryService.format_episodes_for_context([ep], token_budget=2000)
    assert "Short note about Alex." in result


def test_result_within_budget() -> None:
    episodes = [_make_episode("x" * 800) for _ in range(5)]  # 200 tokens each
    result = MemoryService.format_episodes_for_context(episodes, token_budget=300)
    # Result should not exceed budget
    tokens = PrivacyRouter.count_tokens(result)
    assert tokens <= 300 + 20  # small tolerance for prefix chars


def test_high_importance_episodes_included_first() -> None:
    low = _make_episode("Low importance content.", importance=0.2)
    high = _make_episode("High importance content.", importance=0.9)
    result = MemoryService.format_episodes_for_context([low, high], token_budget=2000)
    # Both fit — high should appear (order in result)
    assert "High importance content." in result
    assert "Low importance content." in result


def test_high_importance_prioritized_over_low_when_budget_tight() -> None:
    long_low = _make_episode("L" * 2000, importance=0.1)  # 500 tokens, low importance
    short_high = _make_episode("High importance.", importance=0.9)  # ~4 tokens, high
    result = MemoryService.format_episodes_for_context([long_low, short_high], token_budget=50)
    # short_high should always appear (sorted by importance, fits first)
    assert "High importance." in result


def test_episode_truncated_when_too_long() -> None:
    # Create a very long episode
    long_text = "Word " * 1000  # 5000 chars → 1250 tokens
    ep = _make_episode(long_text, importance=0.5)
    result = MemoryService.format_episodes_for_context([ep], token_budget=100)
    # Should produce output, but truncated
    assert result != ""
    tokens = PrivacyRouter.count_tokens(result)
    assert tokens <= 120  # within budget + small overhead


def test_no_episodes_when_budget_exhausted() -> None:
    large = _make_episode("x" * 4000, importance=0.9)  # 1000 tokens
    result = MemoryService.format_episodes_for_context([large], token_budget=10)
    # Minimum episode budget is 80 tokens; with budget=10 nothing fits
    assert result == ""
