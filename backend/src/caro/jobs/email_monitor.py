"""
Proactive email monitor job — runs every 5 minutes.

For each user with an active email connector:
  1. Fetch recent emails (up to 20).
  2. Filter to emails newer than the last-check timestamp (deduplication).
  3. For each new email:
     a. Skip noise via email_prefilter.
     b. Analyse with a lightweight LLM call → structured JSON.
     c. If actionable → store a proactive message in the conversation
        (and push via WS if user is connected to this process).
  4. Evaluate active BackgroundGoals against each new email.
  5. Persist the new last-check timestamp.

Architecture note
-----------------
The procrastinate worker runs in a **separate process** from the ASGI app, so
ConnectionRegistry.push() returns False here.  proactive_service then emits a
Postgres NOTIFY which the ASGI process's proactive_listener forwards into the
WebSocket connection — so an open chat receives the message live.  Messages are
also persisted in the DB and surface via REST polling as a fallback.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import structlog
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from caro.config import get_settings
from caro.db.rls import set_tenant_context
from caro.jobs.app import procrastinate_app

logger = structlog.get_logger(__name__)

_EMAIL_MONITOR_PROFILE_KEY = "email_monitor_last_check"
_MAX_EMAILS = 20

_ANALYSIS_PROMPT = """\
Analyze this email and determine if it requires the user's attention or action.
Email:
From: {from_}
Subject: {subject}
Date: {date}
Body (first 500 chars): {body}

Rules for "suggested_reply" (if any):
- Write a COMPLETE, ready-to-send email body. NEVER use placeholders like
  "[Il tuo nome]", "[data]", "[azienda]". If you don't know a value, omit it.
- Sign with the user's real name "{user_name}" if it is not "sconosciuto",
  otherwise use a neutral closing with no name.
- NEVER claim to attach or send a file ("in allegato", "ti allego", "ti invio il file"):
  this is an automatic reply with no attachments. Do not mention attachments at all.

Respond ONLY with JSON (no markdown fences):
{{
  "needs_attention": true or false,
  "urgency": "high" or "medium" or "low",
  "summary": "1-sentence summary in Italian",
  "suggested_reply": "optional draft reply in Italian if reply_needed, otherwise null",
  "reply_needed": true or false
}}"""


@procrastinate_app.periodic(cron="*/5 * * * *")
@procrastinate_app.task(queue="email_monitor")
async def email_monitor_dispatcher(timestamp: int) -> None:
    """Every 5 minutes: dispatch per-user email-monitor jobs."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    try:
        async with factory() as db:
            from sqlalchemy import select

            from caro.identity.models import Connector, ConnectorStatus

            email_providers = {"gmail", "google", "outlook", "imap"}
            result = await db.execute(
                select(Connector.user_id, Connector.tenant_id)
                .where(
                    Connector.status == ConnectorStatus.active,
                    Connector.provider.in_(list(email_providers)),
                )
                .distinct()
            )
            rows = result.all()

        for user_id, tenant_id in rows:
            await email_monitor_user.defer_async(
                user_id=str(user_id),
                tenant_id=str(tenant_id),
            )

        logger.info("email_monitor.dispatched", users=len(rows), timestamp=timestamp)
    except Exception:
        logger.exception("email_monitor.dispatcher_failed")
    finally:
        await engine.dispose()


@procrastinate_app.task(queue="email_monitor")
async def email_monitor_user(user_id: str, tenant_id: str) -> None:
    """Fetch and analyse new emails for one user."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    try:
        async with factory() as db:
            user_uuid = uuid.UUID(user_id)
            tenant_uuid = uuid.UUID(tenant_id)
            await set_tenant_context(db, tenant_uuid)

            await _monitor_for_user(
                db=db,
                user_id=user_uuid,
                tenant_id=tenant_uuid,
                settings=settings,
            )
    except Exception:
        logger.exception("email_monitor.user_failed", user_id=user_id)
    finally:
        await engine.dispose()


async def _monitor_for_user(
    *,
    db: Any,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    settings: Any,
) -> None:
    from caro.mcp_clients.gmail_client import register_gmail_tools
    from caro.mcp_clients.imap_client import register_imap_tools
    from caro.mcp_clients.outlook_client import register_outlook_tools
    from caro.skills.email_triage import email_triage_skill
    from caro.tool_runner.runner import UserContext, get_tool_runner

    runner = get_tool_runner()
    register_gmail_tools(runner, db)
    register_outlook_tools(runner, db)
    register_imap_tools(runner, db)

    ctx = UserContext(user_id=user_id, tenant_id=tenant_id)

    # 1. Get last-check timestamp from user profile
    from caro.memory.service import MemoryService

    mem_svc = MemoryService(db)
    # User's real name, used to sign auto-drafted replies (no "[Il tuo nome]").
    _name_fact = await mem_svc.retrieve_memory_fact(user_id=user_id, key="name")
    user_name = str(_name_fact.value) if _name_fact.found and _name_fact.value else "sconosciuto"
    last_check_result = await mem_svc.retrieve_memory_fact(
        user_id=user_id, key=_EMAIL_MONITOR_PROFILE_KEY
    )
    # Dedup by a rolling set of already-processed email ids. (Old format was a
    # single id string + positional filter, which re-sent emails whenever the
    # triage reordered them by priority.)
    raw_seen = last_check_result.value if last_check_result.found else None
    if isinstance(raw_seen, list):
        seen_list: list[str] = [str(x) for x in raw_seen]
    elif isinstance(raw_seen, str):
        seen_list = [raw_seen]
    else:
        seen_list = []
    seen_ids = set(seen_list)

    # 2. Fetch recent emails
    try:
        from caro.privacy_router.client import PrivacyRouter

        privacy_router = PrivacyRouter(settings)
        emails = await email_triage_skill(
            user_context=ctx,
            runner=runner,
            privacy_router=privacy_router,
            db=db,
        )
    except Exception:
        logger.warning("email_monitor.fetch_failed", user_id=str(user_id))
        return

    if not emails:
        return

    # 3. Keep only emails we have never processed before.
    new_emails = [e for e in emails if str(e.email_id) not in seen_ids]
    if not new_emails:
        return

    logger.info("email_monitor.new_emails", user_id=str(user_id), count=len(new_emails))

    # Get the conversation to post proactive messages into
    from caro.conversation.service import ConversationService

    conv_svc = ConversationService(db)
    convs = await conv_svc.list_conversations(user_id=user_id, limit=1)
    if not convs:
        logger.warning("email_monitor.no_conversation", user_id=str(user_id))
        return
    conversation_id = convs[0].id

    # 4. Analyse each new email
    from caro.skills.email_prefilter import is_noise

    # Use the configured OpenAI-compatible LLM provider (Ollama Cloud / OpenRouter).
    openai_client = AsyncOpenAI(
        api_key=(settings.llm_api_key or settings.openrouter_api_key),
        base_url=settings.llm_base_url,
    )

    processed_ids: list[str] = []

    for email in new_emails[:_MAX_EMAILS]:
        # Mark as processed up-front so a noisy/low-priority email is not
        # re-analysed next run (we always advance the cursor for it).
        processed_ids.append(str(email.email_id))

        # a. Prefilter noise
        email_dict = {
            "from_": email.from_,
            "subject": email.subject,
            "body": email.summary,
        }
        try:
            if is_noise(email_dict):
                continue
        except Exception:
            pass

        # b. Fetch the FULL body (list_inbox only returns a snippet; a single-part
        # email has no snippet-worthy body). Without this the agent thinks the
        # message is empty and drafts a "please resend" reply.
        full_body = ""
        try:
            thread = await runner.execute(
                "gmail.get_thread",
                params={"thread_id": email.thread_id},
                user_context=ctx,
                db=db,
            )
            tmsgs = thread.get("messages", []) if isinstance(thread, dict) else []
            chosen = next(
                (m for m in tmsgs if m.get("id") == email.email_id),
                tmsgs[-1] if tmsgs else None,
            )
            if chosen:
                full_body = str(chosen.get("body", ""))
        except Exception:
            logger.debug("email_monitor.body_fetch_failed", email_id=str(email.email_id))

        # c. LLM analysis (with the real body)
        analysis = await _analyse_email(
            openai_client, email, settings.llm_model_economy, body=full_body, user_name=user_name
        )
        if analysis is None:
            await _mark_read_safe(runner, ctx, db, email.email_id)
            continue

        # c. If the agent drafted a reply, queue it as an approvable action so it
        # shows up in the Actions panel (not just as chat text).
        action_id: str | None = None
        if analysis.get("reply_needed") and analysis.get("suggested_reply"):
            action_id = await _queue_reply_action(
                db=db,
                user_id=user_id,
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                email=email,
                suggested_reply=str(analysis["suggested_reply"]),
                user_name=user_name,
            )

        # d. Post proactive message if actionable
        if analysis.get("needs_attention"):
            content = _build_proactive_message(email, analysis)
            if action_id:
                content += "\n\n_(Trovi questa risposta pronta da approvare nel pannello **Azioni**.)_"
            from caro.background.proactive import proactive_service

            await proactive_service.send(
                user_id=user_id,
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                content=content,
                source="email_monitor",
                db=db,
            )

        # 5. Evaluate BackgroundGoals
        await _evaluate_goals(
            db=db,
            user_id=user_id,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            email_dict={
                "from_": email.from_,
                "subject": email.subject,
                "body": full_body or email.summary,
                "email_id": email.email_id,
            },
        )

        # 6. Mark as read on Gmail so it never resurfaces as new next run.
        await _mark_read_safe(runner, ctx, db, email.email_id)

    # 7. Persist the rolling set of seen email ids (cap to the last 300).
    if processed_ids:
        updated_seen = (seen_list + processed_ids)[-300:]
        await mem_svc.update_user_profile(
            tenant_id=tenant_id,
            user_id=user_id,
            profile_key=_EMAIL_MONITOR_PROFILE_KEY,
            profile_value=updated_seen,
            confidence_signal={"source": "system", "strength": "definitive"},
            source_refs=[{"type": "system", "id": "email_monitor"}],
        )


async def _mark_read_safe(runner: Any, ctx: Any, db: Any, email_id: str) -> None:
    """Mark a Gmail message read; never raise (best-effort, e.g. non-Gmail providers)."""
    try:
        await runner.execute(
            "gmail.mark_read",
            params={"message_id": email_id},
            user_context=ctx,
            db=db,
        )
    except Exception:
        logger.debug("email_monitor.mark_read_failed", email_id=str(email_id))


async def _analyse_email(
    client: AsyncOpenAI,
    email: Any,
    model: str = "gpt-oss:120b",
    body: str | None = None,
    user_name: str = "sconosciuto",
) -> dict[str, Any] | None:
    """Call the LLM to determine if the email needs attention. Returns parsed JSON or None.

    *body* is the full message body when available; falls back to the short
    triage summary. Passing the real body is what lets the agent draft a
    relevant reply instead of "the message seems empty".
    """
    body_text = (body or "").strip() or str(email.summary)
    prompt = _ANALYSIS_PROMPT.format(
        from_=email.from_,
        subject=email.subject,
        date=getattr(email, "date", ""),
        user_name=user_name,
        body=body_text[:2000],
    )
    try:
        resp = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=400,
            temperature=0.1,
            # Force pure JSON — gpt-oss otherwise prepends reasoning/markdown and
            # json.loads fails (email_monitor.analysis_failed). Ollama supports this.
            response_format={"type": "json_object"},
        )
        raw = (resp.choices[0].message.content or "").strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
            raw = raw.strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            # Last resort: decode the first JSON object embedded in the text.
            start = raw.find("{")
            if start != -1:
                obj, _ = json.JSONDecoder().raw_decode(raw[start:])
                if isinstance(obj, dict):
                    return obj
            raise
    except Exception as exc:
        logger.warning(
            "email_monitor.analysis_failed", subject=email.subject[:60], error=str(exc)[:120]
        )
        return None


def _build_proactive_message(email: Any, analysis: dict[str, Any]) -> str:
    urgency = analysis.get("urgency", "medium")
    summary = analysis.get("summary", "")
    suggested_reply = analysis.get("suggested_reply")
    reply_needed = analysis.get("reply_needed", False)

    urgency_label = {"high": "URGENTE", "medium": "In attesa di risposta", "low": ""}.get(
        urgency, ""
    )
    header = f"**{urgency_label} — " if urgency_label else "**"
    msg = f"{header}Email da {email.from_}**\n\n"
    msg += f"Oggetto: _{email.subject}_\n\n"
    msg += f"{summary}\n"

    if reply_needed and suggested_reply:
        msg += f"\n**Risposta suggerita:**\n{suggested_reply}\n\nVuoi che la invii?"

    return msg


def _extract_email_address(sender: str) -> str:
    """Pull the bare address out of 'Name <addr@x>' (or return the string as-is)."""
    import re

    match = re.search(r"<([^>]+)>", sender)
    return match.group(1).strip() if match else sender.strip()


def _clean_reply(body: str, user_name: str) -> str:
    """Strip template placeholders and attachment claims from an auto-drafted
    reply (it has no attachments and must never contain '[Il tuo nome]')."""
    import re

    ph = re.compile(r"\[(?:il tuo nome|tuo nome|nome|firma|data|azienda)\]", re.IGNORECASE)
    if user_name and user_name != "sconosciuto":
        body = ph.sub(user_name, body)
    else:
        body = ph.sub("", body)
    # Remove any other leftover [bracket] placeholder.
    body = re.sub(r"\[[^\]\n]{1,40}\]", "", body)
    # Drop lines promising an attachment — this auto-reply can't attach anything.
    att_kw = (
        "in allegato", "ti allego", "allego ", "allegato", "in allegata",
        "ti invio il file", "ti invio subito il file", "attached",
    )
    lines = [ln for ln in body.splitlines() if not any(k in ln.lower() for k in att_kw)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


async def _queue_reply_action(
    *,
    db: Any,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    email: Any,
    suggested_reply: str,
    user_name: str = "sconosciuto",
) -> str | None:
    """Create a pending gmail.send_email action for the drafted reply.

    Surfaces the proposal in the Actions panel so the user can approve/reject it
    directly, instead of having to ask the agent to send it in chat.
    """
    from caro.action_gate.models import PendingAction

    suggested_reply = _clean_reply(suggested_reply, user_name)
    if not suggested_reply.strip():
        logger.info("email_monitor.reply_skipped_empty_after_clean")
        return None

    subject = str(getattr(email, "subject", "") or "") or "(nessun oggetto)"
    reply_subject = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    to_addr = _extract_email_address(str(getattr(email, "from_", "") or ""))
    thread_id = str(getattr(email, "thread_id", "") or "")

    try:
        pa = PendingAction(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            user_id=user_id,
            conversation_id=conversation_id,
            action_type="gmail.send_email",
            payload={
                "to": to_addr,
                "subject": reply_subject,
                "body": suggested_reply,
                "thread_id": thread_id,
            },
            provenance={"source": "email_monitor", "in_reply_to": str(getattr(email, "email_id", ""))},
            risk_level="write_external",
        )
        db.add(pa)
        await db.flush()
        await db.commit()
        logger.info("email_monitor.reply_action_queued", action_id=str(pa.id), to=to_addr)
        return str(pa.id)
    except Exception:
        await db.rollback()
        logger.exception("email_monitor.reply_action_failed")
        return None


async def _evaluate_goals(
    *,
    db: Any,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    email_dict: dict[str, Any],
) -> None:
    """Check all active BackgroundGoals for this user against the email."""
    from caro.background.proactive import proactive_service
    from caro.background.service import BackgroundGoalService

    goal_svc = BackgroundGoalService(db)
    goals = await goal_svc.list_active(user_id=user_id, tenant_id=tenant_id)

    for goal in goals:
        await goal_svc.update_last_checked(goal.id)

        if not goal_svc.evaluate_email_trigger(goal, email_dict):
            continue

        # Goal matched — fire it
        logger.info(
            "background_goal.match",
            goal_id=str(goal.id),
            trigger_type=goal.trigger_type,
        )

        notify_content = (
            f"**Watch attivato**: {goal.description}\n\n"
            f"Email da **{email_dict.get('from_', '?')}** — "
            f"_{email_dict.get('subject', '')}_"
        )

        await proactive_service.send(
            user_id=user_id,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            content=notify_content,
            source="background_goal",
            db=db,
        )

        await goal_svc.mark_triggered(goal.id)
