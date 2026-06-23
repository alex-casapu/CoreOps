"""
Skill: Email Send New (outbound, non-reply)

Flow:
  1. Extract recipient + subject hint from user instruction (regex + LLM)
  2. Privacy Router PREMIUM: compose full email body from instruction
  3. gmail.send_email (WRITE_EXTERNAL) → PendingAction — NEVER sends directly
  Returns the PendingAction so the caller can surface it for user approval.
"""

from __future__ import annotations

import re
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from caro.action_gate.models import PendingAction
from caro.tool_runner.runner import ToolRunner, UserContext

logger = structlog.get_logger(__name__)

_EMAIL_RE = re.compile(r"\b[\w.+\-]+@[\w\-]+\.[a-zA-Z]{2,}\b")
_SUBJECT_RE = re.compile(r"\b(?:oggetto|subject|riguardo a|re:)\s*[:\-]?\s*(.+?)(?:\.|$)", re.I)


async def email_send_new_skill(
    *,
    user_context: UserContext,
    runner: ToolRunner,
    privacy_router: Any,
    db: AsyncSession,
    instruction: str,
) -> PendingAction:
    """
    Compose and stage a new outbound email for user approval.

    Extracts recipient from the instruction text, uses the LLM to compose
    a professional body, and creates a PendingAction. Never sends directly.
    """
    from caro.memory.service import MemoryService
    from caro.privacy_router.client import CallStats, ModelTier

    # 1. Extract recipient email address
    email_match = _EMAIL_RE.search(instruction)
    to_address = email_match.group(0) if email_match else ""

    # 2. Extract subject hint
    subject_match = _SUBJECT_RE.search(instruction)
    subject_hint = subject_match.group(1).strip() if subject_match else ""

    # 3. User writing style from memory
    mem_svc = MemoryService(db)
    profile = await mem_svc.get_user_profile(user_context.user_id)
    user_style = (
        profile.get("writing_style", "professional and concise")
        if profile
        else "professional and concise"
    )
    user_name = profile.get("name", "") if profile else ""

    # 4. Compose body with LLM
    system_prompt = (
        f"You are a writing assistant drafting an email on behalf of {user_name or 'the user'}. "
        f"Style: {user_style}. "
        "Return a JSON object with two keys: 'subject' (string) and 'body' (string). "
        "The body should be the full email text, ready to send. "
        "Write in the same language the user used in their instruction."
    )
    compose_messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": (
                f"Instruction: {instruction}\n"
                + (f"Recipient: {to_address}\n" if to_address else "")
                + (f"Subject hint: {subject_hint}\n" if subject_hint else "")
                + "\nCompose the email. Return ONLY the JSON object."
            ),
        },
    ]

    stats = CallStats()
    tokens: list[str] = []
    async for token in privacy_router.chat(
        messages=compose_messages, tier=ModelTier.PREMIUM, stats=stats
    ):
        tokens.append(token)
    raw = "".join(tokens).strip()

    # Parse JSON response — fall back gracefully if LLM doesn't comply
    import json

    subject = subject_hint or "Nessun oggetto"
    body = raw
    try:
        # Strip markdown code fences if present
        clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S).strip()
        parsed = json.loads(clean)
        subject = parsed.get("subject", subject)
        body = parsed.get("body", raw)
    except (json.JSONDecodeError, AttributeError):
        logger.warning("email_send_new.json_parse_failed", raw_len=len(raw))

    logger.info(
        "email_send_new.draft_generated",
        to=to_address,
        subject=subject,
        chars=len(body),
    )

    # 5. WRITE_EXTERNAL → ToolRunner creates PendingAction, NEVER sends immediately
    pending_action: PendingAction = await runner.execute(
        "gmail.send_email",
        params={
            "to": to_address,
            "subject": subject,
            "body": body,
        },
        user_context=user_context,
        db=db,
        provenance={
            "skill": "email_send_new",
            "instruction": instruction,
            "model": "PREMIUM",
        },
    )
    return pending_action
