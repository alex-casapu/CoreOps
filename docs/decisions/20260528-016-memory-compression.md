# ADR-016 — Hierarchical memory compression (TokenJuice)

**Date**: 2026-05-28  
**Status**: Accepted

## Context

The `retrieve_context` node injected episode text verbatim into the system prompt. Long episodes (email excerpts, Slack thread summaries) can easily consume 2000–5000 tokens, leaving little room for the actual conversation and tool results. With planned auto-fetch (F4) and Composio integrations (F1) the problem will grow.

Inspired by OpenHuman's "TokenJuice" which reduces token usage by up to 80%.

## Decision

Introduce a token budget for the memory context section:

1. **`Episode.importance_score`** (Float, default 0.5, range 0–1): added to the `episodes` table via migration `g3h4i5j6k7l8`. High-importance episodes are preserved verbatim; low-importance ones are truncated when budget is tight.

2. **`PrivacyRouter.count_tokens(text)`**: static method, conservative 4-chars/token estimate. Zero external dependencies.

3. **`MemoryService.format_episodes_for_context(episodes, token_budget)`**: static method that:
   - Sorts episodes by `importance_score` descending
   - Includes verbatim if they fit
   - Truncates at sentence boundary if over budget but above minimum useful length (80 tokens)
   - Drops episodes when budget is fully exhausted

4. **`_EPISODE_TOKEN_BUDGET = 2000`** constant in `graph.py`: `retrieve_context` passes remaining budget to `format_episodes_for_context` after accounting for profile context.

5. Fetch `k=8` candidates (up from 5) so compression has more to work with while still respecting the budget.

## Consequences

- Memory context is guaranteed ≤ 2000 tokens regardless of episode length or count.
- High-importance episodes are never dropped (verbatim first).
- No additional LLM call required for compression (pure string truncation).
- `importance_score` is a new required column (default 0.5 for existing rows).
- Memory extraction job (future) can set importance_score to weight episodes; default 0.5 is a neutral baseline.
