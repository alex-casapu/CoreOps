# ADR-019 — Subagent Delegation

**Date**: 2026-05-28  
**Status**: Accepted

## Context

The 4-node pipeline (`classify_intent → retrieve_context → run_tools → generate_response`)
handles single-skill tasks well (read email, read Slack). Complex multi-step tasks like
"analyse all emails from this week and identify what I should delegate" require multiple
sequential tool calls with intermediate reasoning — beyond what a single `run_tools` dispatch
can provide.

Inspired by OpenHuman's parent/child agent pattern.

## Decision

1. **`SubagentRunner`** (`orchestrator/subagent.py`): a contained ReAct loop (max 5 iterations)
   that runs subordinate analysis tasks. The LLM signals tool calls via `````json {...}````` blocks in
   its response text; the runner parses and executes them.

2. **READ_ONLY gate**: the subagent can only call `RiskLevel.READ_ONLY` tools. WRITE_* tool
   attempts return a blocked message. The subagent system prompt also makes this explicit.

3. **Depth guard**: `OrchestratorState.is_subagent: bool` prevents recursive spawning.
   `run_tools` checks this flag before entering the subagent branch.

4. **Intent routing**: a new intent `"analysis"` routes to the subagent branch in `run_tools`.
   The classifer will route complex analytical requests here automatically.

5. **Result injection**: the subagent's final text is stored in `tool_results` with an
   `## Analisi subordinata` header, processed by `generate_response` like any other tool output.

6. **No streaming to client**: the subagent loop is synchronous within the node; only the
   final `generate_response` streams tokens to the frontend.

## Consequences

- Complex multi-step read-only analyses are possible without exposing write operations.
- Max 5 tool calls keeps latency bounded.
- Recursive spawning is structurally impossible.
- Subagent errors are contained — failures return partial text, not exceptions.
