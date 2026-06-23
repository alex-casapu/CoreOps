# ADR-018 — Proactive Auto-fetch (Background Ingestion)

**Date**: 2026-05-28  
**Status**: Accepted

## Context

Caro is fully reactive: it fetches data only when the user explicitly asks. The memory
system grows only through conversations. With structured preferences (ADR-017) and Composio
(ADR-020), the system has more signals but still no proactive awareness of what's happening
in the user's inboxes and channels.

Inspired by OpenHuman's 20-minute auto-fetch loop.

## Decision

1. **`auto_fetch_dispatcher`** Procrastinate periodic task (`cron="*/20 * * * *"`): queries all
   users with at least one active connector and dispatches a per-user `auto_fetch_user_data` job.

2. **`auto_fetch_user_data`** task (queue `auto_fetch`): fetches recent email (via
   `email_triage_skill`) and Slack messages (via `slack.get_messages`) for the user. Each item
   is deduplicated via `episode_exists_by_source_id()` before storing.

3. **`importance_score=0.3`** for auto-fetched episodes: deliberately low so they occupy less
   of the token budget and don't crowd out high-priority conversation episodes.

4. **`source_id` deduplication**: stable UUID5 derived from `email:{message_id}` or
   `slack:{channel}:{ts}`. Prevents re-storing the same item on successive fetch cycles.

5. **`MemoryService.episode_exists_by_source_id()`**: lightweight EXISTS check (no full row load).

6. **`MemoryService.store_episode(importance_score=...)`**: `importance_score` is now a parameter
   to `store_episode` (default 0.5 for conversation episodes).

## Consequences

- Memory is enriched proactively between conversations.
- Low importance_score ensures auto-fetched context is included only when the token budget
  allows, after higher-priority conversation memories.
- Deduplication ensures idempotency across 20-minute cycles.
- Calendar fetch deferred to when a calendar skill exists.
