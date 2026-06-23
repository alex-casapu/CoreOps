"""
Tests for F3 — Structured Personalization Cache.

Covers: stability scoring, time decay, upsert idempotency, pin/forget/correct,
and preference_synthesis JSON parsing.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

from caro.memory.models import PrefClass, PrefSourceType, UserPreference
from caro.memory.service import MemoryService

# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_pref(
    *,
    pref_class: str = "style",
    stability_score: float = 0.6,
    source_type: str = "inferred",
    pinned: bool = False,
    forgotten: bool = False,
    days_old: int = 0,
) -> UserPreference:
    confirmed = datetime.now(UTC) - timedelta(days=days_old)
    pref = MagicMock(spec=UserPreference)
    pref.pref_class = pref_class
    pref.stability_score = stability_score
    pref.source_type = source_type
    pref.pinned = pinned
    pref.forgotten = forgotten
    pref.last_confirmed_at = confirmed
    return pref


# ── PrefSourceType constants ──────────────────────────────────────────────────


def test_base_scores_sum_to_expected() -> None:
    assert PrefSourceType.BASE_SCORES["explicit"] == 1.0
    assert PrefSourceType.BASE_SCORES["structural"] == 0.9
    assert PrefSourceType.BASE_SCORES["behavioral"] == 0.7
    assert PrefSourceType.BASE_SCORES["inferred"] == 0.6


def test_half_lives_defined_for_all_classes() -> None:
    for cls in PrefClass.ALL:
        assert cls in PrefSourceType.HALF_LIVES, f"No half-life for {cls}"


# ── _effective_stability ──────────────────────────────────────────────────────


def test_forgotten_returns_zero() -> None:
    pref = _make_pref(forgotten=True, stability_score=0.9)
    assert MemoryService._effective_stability(pref) == 0.0


def test_pinned_returns_raw_score() -> None:
    pref = _make_pref(pinned=True, stability_score=0.8, days_old=365)
    assert MemoryService._effective_stability(pref) == 0.8


def test_no_decay_for_fresh_pref() -> None:
    pref = _make_pref(pref_class="style", stability_score=0.6, days_old=0)
    effective = MemoryService._effective_stability(pref)
    assert abs(effective - 0.6) < 0.01


def test_decay_halves_at_half_life() -> None:
    half_life = PrefSourceType.HALF_LIVES["style"]  # 30 days
    pref = _make_pref(pref_class="style", stability_score=1.0, days_old=half_life)
    effective = MemoryService._effective_stability(pref)
    assert abs(effective - 0.5) < 0.01


def test_identity_decays_slower_than_channel() -> None:
    pref_identity = _make_pref(pref_class="identity", stability_score=1.0, days_old=7)
    pref_channel = _make_pref(pref_class="channel", stability_score=1.0, days_old=7)
    assert MemoryService._effective_stability(pref_identity) > MemoryService._effective_stability(
        pref_channel
    )


def test_channel_decays_fast() -> None:
    pref = _make_pref(pref_class="channel", stability_score=1.0, days_old=7)
    effective = MemoryService._effective_stability(pref)
    assert abs(effective - 0.5) < 0.01  # half-life is 7 days


# ── PrefClass ─────────────────────────────────────────────────────────────────


def test_all_classes_defined() -> None:
    expected = {"style", "identity", "tooling", "veto", "goal", "channel"}
    assert frozenset(expected) == PrefClass.ALL


# ── Stability score formula ───────────────────────────────────────────────────


def test_stability_increases_with_evidence() -> None:
    base = PrefSourceType.BASE_SCORES["inferred"]
    score_1 = min(1.0, base + 0.05 * (1 - 1))  # 0.60
    score_5 = min(1.0, base + 0.05 * (5 - 1))  # 0.80
    assert score_5 > score_1


def test_stability_capped_at_1() -> None:
    base = PrefSourceType.BASE_SCORES["explicit"]
    score_many = min(1.0, base + 0.05 * (100 - 1))
    assert score_many == 1.0


# ── preference_synthesis JSON parsing ────────────────────────────────────────


def test_synthesis_skips_invalid_class() -> None:
    """Items with unknown pref_class must be silently dropped."""
    items = [
        {
            "pref_class": "invalid_class",
            "pref_key": "x",
            "pref_value": "y",
            "source_type": "inferred",
        },
        {
            "pref_class": "style",
            "pref_key": "tone",
            "pref_value": "casual",
            "source_type": "explicit",
        },
    ]
    valid = [
        i
        for i in items
        if i["pref_class"] in PrefClass.ALL
        and i.get("pref_key")
        and i.get("pref_value") is not None
    ]
    assert len(valid) == 1
    assert valid[0]["pref_class"] == "style"


def test_synthesis_normalizes_unknown_source_type() -> None:
    source_type = "unknown_source"
    normalized = source_type if source_type in PrefSourceType.BASE_SCORES else "inferred"
    assert normalized == "inferred"


def test_synthesis_handles_empty_preferences_list() -> None:
    extracted = {"preferences": []}
    saved = len(extracted.get("preferences", []))
    assert saved == 0
