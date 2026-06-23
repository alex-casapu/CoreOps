# ADR-017 — Structured Personalization Cache

**Date**: 2026-05-28  
**Status**: Accepted

## Context

`user_profiles` is a flat JSONB key-value store with no structure, stability tracking,
or decay. Preferences are silently overwritten without confidence scoring, so low-signal
inferences can suppress high-confidence explicit preferences. With auto-fetch (F4) and
Composio integrations (F1), the signal volume will grow and the flat store will become
even noisier.

Inspired by OpenHuman's multi-tier preference store with stability coefficients and
source-type weighting.

## Decision

Introduce `user_preferences` table alongside the existing `user_profiles` (which is retained
for raw profile data). Preferences are structured with:

1. **`pref_class`** (`style`/`identity`/`tooling`/`veto`/`goal`/`channel`): semantic type
   that drives decay rate and context injection ordering.

2. **`stability_score`** (Float, 0-1): computed as
   `base_score(source_type) + 0.05 * (evidence_count - 1)`, capped at 1.0.
   Base scores: `explicit=1.0`, `structural=0.9`, `behavioral=0.7`, `inferred=0.6`.

3. **Time decay at read-time** (never written to DB to avoid spurious updates):
   `effective_score = stability_score * 0.5^(days_since_confirmed / half_life)`.
   Half-lives per class: identity=90d, style=30d, tooling/goal/veto=60d, channel=7d.
   `pinned=True` disables decay; `forgotten=True` excludes from context entirely.

4. **`MemoryService` preference methods**: `upsert_preference()`, `get_preferences_for_context()`,
   `pin_preference()`, `forget_preference()`, `correct_preference()`.

5. **`GET /api/memory/preferences`** and **`PATCH /api/memory/preferences/{id}`** endpoints
   in the Memory Review API (action: pin/forget/correct).

6. **`preference_synthesis.py`** Procrastinate job (queue `memory`): triggered by
   `memory_extractor` when user episode count reaches a multiple of 10. Calls Privacy Router
   PREMIUM with a structured prompt across the 6 classes; parses JSON and calls
   `upsert_preference()` for each entry.

7. **`retrieve_context` node** injects a `### Preferenze apprese` section (up to 15 entries,
   sorted by effective stability descending) between user profile and episodes.

8. **Frontend** Preferences tab in `/memory` page: grouped by class, stability bar,
   source_type chip, Pin/Forget/Correct actions.

## Consequences

- Preferences are structured, typed, and decay gracefully — explicit corrections survive longer.
- Synthesis runs asynchronously; no user latency impact.
- Pinned preferences never age out (e.g., "never send emails in English").
- `forgotten=True` gives users control to remove incorrect inferences without deleting data.
- `user_profiles` table is retained for backwards compatibility during transition.
- Synthesis prompt is conservative: infers only from explicit or strong structural signals.
