# Architectural Decision Records (ADR) — Implementation

Questa cartella raccoglie ADR di implementazione (decisioni tecniche minori prese durante lo sviluppo).

Gli ADR architetturali principali (ADR-001 → ADR-015) si trovano in `../02-architecture.md`.

## Formato

Ogni file segue la convenzione: `YYYYMMDD-NNN-slug.md`

| Campo | Contenuto |
|-------|-----------|
| Data | YYYY-MM-DD |
| Status | proposed / accepted / superseded / deprecated |
| Contesto | Cosa ci ha portati a questa decisione |
| Decisione | Cosa abbiamo scelto |
| Conseguenze | Trade-off e impatti |

## Indice
<!-- Aggiornare manualmente quando si aggiungono nuovi ADR -->

| File | Titolo | Status |
|------|--------|--------|
| [20260528-015-tool-visibility-split.md](20260528-015-tool-visibility-split.md) | Connector-aware tool visibility split + injection guard | **Implementato** |
| [20260528-016-memory-compression.md](20260528-016-memory-compression.md) | Hierarchical memory compression (TokenJuice) | Pianificato |
| [20260528-017-personalization-cache.md](20260528-017-personalization-cache.md) | Structured Personalization Cache | Pianificato |
| [20260528-018-proactive-auto-fetch.md](20260528-018-proactive-auto-fetch.md) | Proactive Auto-fetch (Background Ingestion) | Pianificato |
| [20260528-019-subagent-delegation.md](20260528-019-subagent-delegation.md) | Subagent Delegation | Pianificato |
| [20260528-020-composio-integration.md](20260528-020-composio-integration.md) | Composio Integration Layer | Pianificato |
| [20260601-021-react-orchestrator.md](20260601-021-react-orchestrator.md) | ReAct Orchestrator (anti-hallucination) | **Implementato** |
