# Prompt Injection Guard

## Overview

Caro fetches data from external sources (emails, Slack messages, HTTP responses) and injects it into the LLM context. This creates a prompt injection attack surface: malicious content in an email or Slack message could attempt to override the assistant's behaviour.

The injection guard (`backend/src/caro/orchestrator/injection_guard.py`) provides a defence-in-depth layer against these attacks.

## How it works

All tool results pass through `sanitize_tool_result(result, tool_name)` before being assembled into the `tool_results` field injected into the LLM system prompt.

If a suspicious pattern is detected, the content is **wrapped in `[UNTRUSTED CONTENT]` markers** rather than dropped. This approach:
- Preserves the full content so the LLM can still extract useful information
- Makes the injection attempt visible in the conversation
- Signals to the model that the content should be treated sceptically

## Detected patterns

| Pattern | Example |
|---------|---------|
| Instruction override | "ignore all previous instructions" |
| System prompt injection | "New system prompt: ..." |
| Role impersonation | "You are now ...", "Act as ...", "From now on you ..." |
| Double-bracket injection | `[[hidden command]]` |
| Base64 blobs (≥80 chars) | Long encoded strings that could contain hidden instructions |

## Limitations

- This is a heuristic guard, not a formal security control. Sophisticated obfuscation may bypass it.
- It does not protect against injection in other fields (e.g. email subjects, sender names) that are formatted separately.
- False positives are possible (e.g. a legitimate email discussing "ignoring prior instructions" in a business context).

## Future improvements

- Per-field sanitization (subject, sender, body separately)
- Configurable mode: warn-only vs. block (current: wrap-and-warn)
- Structured logging to Sentry for detection rate monitoring
- Allowlist for trusted sources (e.g. user's own sent emails)
