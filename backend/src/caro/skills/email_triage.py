"""
Skill: Email Triage (Task 5.5)

Flow:
  1. gmail.list_inbox (READ_ONLY, no gate)
  2. Pre-filter deterministico (rimuove newsletter/promo)
  3. Privacy Router ECONOMY: categorizza + riassume batch
  4. Restituisce lista strutturata {from, subject, summary, priority}
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from caro.tool_runner.runner import ToolRunner, UserContext

logger = structlog.get_logger(__name__)

# Heuristica per newsletter/promo — pre-filtro deterministico
_PROMO_PATTERNS = [
    re.compile(r"unsubscribe", re.I),
    re.compile(r"newsletter", re.I),
    re.compile(r"noreply@", re.I),
    re.compile(r"no-reply@", re.I),
    re.compile(r"list-unsubscribe", re.I),
    re.compile(r"\bpromo\b", re.I),
    re.compile(r"\bmarketing\b", re.I),
]


def _is_promo(email: dict[str, Any]) -> bool:
    text = f"{email.get('from', '')} {email.get('subject', '')} {email.get('snippet', '')}"
    return any(p.search(text) for p in _PROMO_PATTERNS)


@dataclass
class EmailSummary:
    email_id: str
    thread_id: str
    from_: str
    subject: str
    summary: str
    priority: str  # "high" | "medium" | "low"
    unread: bool


async def email_triage_skill(
    *,
    user_context: UserContext,
    runner: ToolRunner,
    privacy_router: Any,
    db: AsyncSession,
    date_range: str = "today",
) -> list[EmailSummary]:
    """
    Returns a prioritised list of inbox emails, filtering out noise.
    Runs entirely on READ_ONLY tools — no approval gate needed.
    """
    # 1. Fetch inbox
    raw_emails: list[dict[str, Any]] = await runner.execute(
        "gmail.list_inbox",
        params={"date_range": date_range},
        user_context=user_context,
        db=db,
    )

    # 2. Pre-filter: rimuovi newsletter/promo deterministicamente
    important = [e for e in raw_emails if not _is_promo(e)]
    logger.debug(
        "email_triage.filtered",
        total=len(raw_emails),
        after_filter=len(important),
    )

    if not important:
        return []

    # 3. LLM: categorizza + riassumi (Privacy Router ECONOMY)
    email_list_text = "\n".join(
        f"- [{i}] From: {e['from']} | Subject: {e['subject']} | Snippet: {e['snippet']}"
        for i, e in enumerate(important)
    )
    messages = [
        {
            "role": "system",
            "content": (
                "You are an email triage assistant. "
                "For each email, return a JSON array with objects: "
                '{"index": int, "summary": str (1 sentence), "priority": "high"|"medium"|"low"}. '
                "Priority: high = urgent action needed, medium = informational/reply needed, "
                "low = FYI. Return ONLY valid JSON, no markdown."
            ),
        },
        {
            "role": "user",
            "content": f"Triage these emails:\n{email_list_text}",
        },
    ]

    from caro.privacy_router.client import CallStats, ModelTier

    stats = CallStats()
    tokens: list[str] = []
    async for token in privacy_router.chat(messages=messages, tier=ModelTier.ECONOMY, stats=stats):
        tokens.append(token)
    raw_json = "".join(tokens).strip()

    # Parse LLM response — strip markdown code fences if present (LLMs often
    # add ```json ... ``` even when told not to).
    import json

    json_str = raw_json
    if json_str.startswith("```"):
        # Remove opening fence (```json or ```)
        json_str = re.sub(r"^```[a-zA-Z]*\n?", "", json_str)
        # Remove closing fence
        json_str = re.sub(r"\n?```\s*$", "", json_str)
        json_str = json_str.strip()

    try:
        assessments: list[dict[str, Any]] = json.loads(json_str)
    except Exception:
        logger.warning("email_triage.llm_parse_failed", raw=raw_json[:200])
        assessments = [
            {"index": i, "summary": "", "priority": "medium"} for i in range(len(important))
        ]

    # 4. Merge
    results: list[EmailSummary] = []
    for item in assessments:
        idx = item.get("index", 0)
        if 0 <= idx < len(important):
            e = important[idx]
            results.append(
                EmailSummary(
                    email_id=e["id"],
                    thread_id=e.get("thread_id", ""),
                    from_=e["from"],
                    subject=e["subject"],
                    summary=item.get("summary", e["snippet"]),
                    priority=item.get("priority", "medium"),
                    unread=e.get("unread", False),
                )
            )

    results.sort(key=lambda x: {"high": 0, "medium": 1, "low": 2}.get(x.priority, 1))
    logger.info("email_triage.complete", emails=len(results))
    return results
