"""
Skill: Email Compose Reply (Task 5.6)

Flow:
  1. gmail.get_thread (READ_ONLY)
  2. Memory: lookup persona + stile utente
  3. Privacy Router PREMIUM: genera bozza
  4. gmail.send_email (WRITE_EXTERNAL) → PendingAction (NON invia)
  Returns the PendingAction, not the sent email.
"""

from __future__ import annotations

from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from caro.action_gate.models import PendingAction
from caro.tool_runner.runner import ToolRunner, UserContext

logger = structlog.get_logger(__name__)


async def email_compose_skill(
    *,
    user_context: UserContext,
    runner: ToolRunner,
    privacy_router: Any,
    db: AsyncSession,
    thread_id: str,
    instruction: str,
) -> PendingAction:
    """
    Draft a reply to an email thread based on user instruction.
    Creates a PendingAction (WRITE_EXTERNAL) — user must approve before sending.
    """
    # 1. Fetch thread
    thread: dict[str, Any] = await runner.execute(
        "gmail.get_thread",
        params={"thread_id": thread_id},
        user_context=user_context,
        db=db,
    )

    messages_text = "\n\n".join(
        f"[{m.get('from', '')}]: {m.get('body', '')}" for m in thread.get("messages", [])
    )
    last_from = thread.get("messages", [{}])[-1].get("from", "")
    subject = thread.get("subject", "")

    # 2. Memory: stile utente (best-effort)
    from caro.memory.service import MemoryService

    mem_svc = MemoryService(db)
    profile = await mem_svc.get_user_profile(user_context.user_id)
    user_style = profile.get("writing_style", "professional and concise")

    # 3. Privacy Router PREMIUM: genera bozza
    system_prompt = (
        f"You are a writing assistant. Draft a reply email in this style: {user_style}. "
        "Return ONLY the email body text, no subject, no salutation unless natural. "
        "Write in the same language as the thread."
    )
    compose_messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": (
                f"Email thread:\n{messages_text}\n\nInstruction: {instruction}\n\nWrite the reply:"
            ),
        },
    ]

    from caro.privacy_router.models import CallStats, ModelTier

    stats = CallStats()
    tokens: list[str] = []
    async for token in privacy_router.chat(
        messages=compose_messages, tier=ModelTier.PREMIUM, stats=stats
    ):
        tokens.append(token)
    draft_body = "".join(tokens).strip()

    logger.info(
        "email_compose.draft_generated",
        thread_id=thread_id,
        chars=len(draft_body),
    )

    # 4. WRITE_EXTERNAL → ToolRunner creates PendingAction, NEVER sends
    pending_action: PendingAction = await runner.execute(
        "gmail.send_email",
        params={
            "to": last_from,
            "subject": f"Re: {subject}" if not subject.startswith("Re:") else subject,
            "body": draft_body,
            "thread_id": thread_id,
        },
        user_context=user_context,
        db=db,
        provenance={
            "skill": "email_compose",
            "instruction": instruction,
            "thread_id": thread_id,
            "model": "PREMIUM",
        },
    )
    return pending_action
