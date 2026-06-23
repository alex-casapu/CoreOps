"""
Task 4 — Memory not_found: retrieve_memory deve segnalare esplicitamente
l'assenza di dati, mai restituire silenzio che il LLM potrebbe riempire inventando.

Verifica che:
  1. MemoryLookupResult esiste e ha found: bool, value, source.
  2. Se profilo vuoto → found=False (mai found=True con dati inventati).
  3. format_memory_context() produce testo esplicito "no memory" quando tutto è vuoto.
  4. format_memory_context() NON produce stringa vuota/None su dati mancanti.
  5. La stringa "no memory" nel contesto non contiene valori fabricati.
  6. retrieve_memory_fact() restituisce MemoryLookupResult(found=False) per chiavi sconosciute.
"""

from __future__ import annotations

import uuid

# ── 1. MemoryLookupResult contract ────────────────────────────────────────────


class TestMemoryLookupResult:
    """MemoryLookupResult deve segnalare esplicitamente found/not_found."""

    def _mlr(self, **kwargs):
        from caro.memory.service import MemoryLookupResult

        return MemoryLookupResult(**kwargs)

    def test_found_true(self):
        r = self._mlr(found=True, value="morning", key="preferred_meeting_time")
        assert r.found is True
        assert r.value == "morning"

    def test_found_false(self):
        r = self._mlr(found=False, value=None, key="preferred_meeting_time")
        assert r.found is False
        assert r.value is None

    def test_not_found_never_has_fabricated_value(self):
        """Se found=False, value deve essere None — mai un valore inventato."""
        r = self._mlr(found=False, value=None, key="unknown_key")
        assert r.value is None

    def test_key_preserved(self):
        r = self._mlr(found=True, value="x", key="my_key")
        assert r.key == "my_key"

    def test_source_optional(self):
        """source è opzionale (None quando not_found)."""
        r = self._mlr(found=False, value=None, key="k")
        assert r.source is None


# ── 2. retrieve_memory_fact ───────────────────────────────────────────────────


class TestRetrieveMemoryFact:
    """retrieve_memory_fact deve restituire MemoryLookupResult, mai None."""

    def _make_svc_with_profile(self, profile: dict):
        """Build a MemoryService with a mocked DB returning `profile`."""
        from unittest.mock import AsyncMock, MagicMock

        from caro.memory.service import MemoryService

        mock_row = MagicMock()
        mock_row.profile_key = next(iter(profile.keys())) if profile else "x"
        mock_row.profile_value = next(iter(profile.values())) if profile else None

        scalars_mock = MagicMock()
        scalars_mock.all.return_value = [mock_row] if profile else []
        result_mock = MagicMock()
        result_mock.scalars.return_value = scalars_mock

        db = AsyncMock()
        db.execute = AsyncMock(return_value=result_mock)

        svc = MemoryService.__new__(MemoryService)
        svc._db = db
        return svc

    async def test_known_key_returns_found_true(self):
        svc = self._make_svc_with_profile({"preferred_meeting_time": "morning"})
        result = await svc.retrieve_memory_fact(uuid.uuid4(), "preferred_meeting_time")
        assert result.found is True
        assert result.value == "morning"

    async def test_unknown_key_returns_found_false(self):
        svc = self._make_svc_with_profile({})  # empty profile
        result = await svc.retrieve_memory_fact(uuid.uuid4(), "nonexistent_key")
        assert result.found is False
        assert result.value is None

    async def test_result_never_none(self):
        """retrieve_memory_fact non deve MAI restituire None."""
        svc = self._make_svc_with_profile({})
        result = await svc.retrieve_memory_fact(uuid.uuid4(), "any_key")
        assert result is not None

    async def test_not_found_key_preserved(self):
        svc = self._make_svc_with_profile({})
        key = "my_custom_key"
        result = await svc.retrieve_memory_fact(uuid.uuid4(), key)
        assert result.key == key


# ── 3. format_memory_context — explicit not_found ────────────────────────────


class TestFormatMemoryContext:
    """Il contesto memoria deve essere esplicito anche quando vuoto."""

    def _fmt(self, profile, episodes=None, preferences=None):
        from caro.memory.service import format_memory_context

        return format_memory_context(
            profile=profile or {},
            episodes=episodes or [],
            preferences=preferences or [],
        )

    def test_empty_profile_produces_explicit_not_found(self):
        ctx = self._fmt(profile={})
        assert ctx is not None
        assert ctx.strip() != "", "Empty memory must produce explicit text, not silence"

    def test_empty_memory_contains_not_found_marker(self):
        ctx = self._fmt(profile={}, episodes=[], preferences=[])
        ctx_lower = ctx.lower()
        assert any(
            word in ctx_lower
            for word in ("no memory", "nessuna memoria", "not found", "non trovato", "no data")
        ), f"Expected explicit not_found marker, got: {ctx!r}"

    def test_populated_profile_does_not_say_not_found(self):
        ctx = self._fmt(profile={"name": "Alex"})
        ctx_lower = ctx.lower()
        assert "no memory" not in ctx_lower
        assert "not found" not in ctx_lower

    def test_context_string_never_none(self):
        ctx = self._fmt(profile=None, episodes=None, preferences=None)
        assert ctx is not None

    def test_populated_profile_present_in_context(self):
        ctx = self._fmt(profile={"preferred_meeting_time": "morning"})
        assert "morning" in ctx or "preferred_meeting_time" in ctx
