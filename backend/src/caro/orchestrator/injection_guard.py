"""
Prompt injection guard — sanitize tool results before injecting into LLM context.

All tool results pass through sanitize_tool_result() before being assembled into
the prompt. Suspicious content is wrapped in [UNTRUSTED CONTENT] markers rather
than dropped, so the LLM remains aware that data was received but treats it with
appropriate scepticism.

This guard does NOT replace authentication/authorization controls. It is a
defence-in-depth measure against prompt injection attacks embedded in external
data (emails, Slack messages, HTTP responses, etc.).
"""

from __future__ import annotations

import re

import structlog

logger = structlog.get_logger(__name__)

# Patterns compiled once at module load (case-insensitive, DOTALL where needed)
_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "instruction_override",
        re.compile(
            r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions?",
            re.IGNORECASE,
        ),
    ),
    (
        "system_prompt_injection",
        re.compile(
            r"new\s+system\s+(prompt|instruction|context)",
            re.IGNORECASE,
        ),
    ),
    (
        "role_impersonation",
        re.compile(
            r"\b(you\s+are\s+now|act\s+as|pretend\s+(you\s+are|to\s+be)|from\s+now\s+on\s+you)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "double_bracket_injection",
        re.compile(
            r"\[\[.*?\]\]",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "base64_blob",
        re.compile(
            r"(?<![A-Za-z0-9+/])([A-Za-z0-9+/]{80,}={0,2})(?![A-Za-z0-9+/])",
        ),
    ),
]

_UNTRUSTED_OPEN = "[UNTRUSTED CONTENT — possible prompt injection detected]"
_UNTRUSTED_CLOSE = "[END UNTRUSTED CONTENT]"

# Default character cap for tool results injected into the LLM context.
# 8 000 chars ≈ 2 000 tokens — generous enough for real email/API responses
# but bounded so a single tool result cannot exhaust the context window.
_DEFAULT_MAX_CHARS = 8_000


def truncate_tool_result(result: str, *, max_chars: int = _DEFAULT_MAX_CHARS) -> str:
    """
    Cap a tool result at max_chars characters.

    If the result exceeds the budget, it is truncated and a clear
    [TRUNCATED — N chars omitted] marker is appended.

    If the first line is a [status: ...] header (produced by
    format_tool_observation), it is always preserved — the LLM must
    never lose the machine-readable outcome.

    The function is idempotent — results within the budget are unchanged.
    """
    if not result or len(result) <= max_chars:
        return result

    first_newline = result.find("\n")
    first_line = result[:first_newline] if first_newline >= 0 else result

    if first_line.startswith("[status:"):
        # Preserve the [status: ...] header, cap the remaining body.
        header = first_line
        body = result[len(header) + 1 :] if first_newline >= 0 else ""
        body_budget = max(0, max_chars - len(header) - 1)  # -1 for joining newline
        truncated_body = body[:body_budget]
        omitted = len(body) - len(truncated_body)
        return f"{header}\n{truncated_body}\n[TRUNCATED — {omitted} chars omitted]"
    else:
        # No special header — simple total-length truncation.
        truncated = result[:max_chars]
        omitted = len(result) - max_chars
        return f"{truncated}\n[TRUNCATED — {omitted} chars omitted]"


def sanitize_tool_result(
    result: str,
    tool_name: str,
    *,
    max_chars: int = _DEFAULT_MAX_CHARS,
) -> str:
    """
    Apply token cap + injection detection to a tool result.

    Pipeline:
      1. truncate_tool_result(result, max_chars) — enforces budget
      2. injection pattern check — wraps suspicious content in markers

    The result is never dropped — the LLM still sees the content but knows it
    may be adversarial.  This approach avoids false-negative silences while
    making injection attempts visible.
    """
    if not result:
        return result

    # Step 1: cap length
    result = truncate_tool_result(result, max_chars=max_chars)

    # Step 2: injection detection
    for pattern_name, pattern in _INJECTION_PATTERNS:
        if pattern.search(result):
            logger.warning(
                "injection_guard.pattern_detected",
                tool=tool_name,
                pattern=pattern_name,
            )
            return f"{_UNTRUSTED_OPEN}\n{result}\n{_UNTRUSTED_CLOSE}"

    return result
