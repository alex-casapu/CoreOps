"""
Orchestrator runtime — public API for the rest of the backend.

Architectural rule (ADR-003):
  All callers import ONLY from this module.
  LangGraph internals stay inside graph.py.

Public interface::

    async for token in run_orchestrator(
        conversation_id=...,
        user_message=...,
        recent_messages=...,
        db=...,
        user_id=...,
        tenant_id=...,
    ):
        await websocket.send_json({"type": "token", "content": token})
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from caro.config import get_settings
from caro.privacy_router.client import PrivacyRouter
from caro.privacy_router.models import LLMCallLog

logger = structlog.get_logger(__name__)

_SYSTEM_PROMPT = """\
You are Caro, a personal AI executive assistant with persistent memory and full tool access.

## Capabilities
- **Memory**: You remember the user across conversations — name, preferences, \
projects, and past interactions are stored and injected when relevant. When a \
"## Memory context" section appears below, use those facts naturally without \
citing them explicitly unless asked.
- **Email**: Read inbox, search threads, draft and send replies (with user approval).
- **Calendar**: Read upcoming events, create new events (with user approval).
- **Slack**: Read channels and send messages (with user approval).
- **Code execution**: Run Python in a secure sandbox for data processing, API \
calls, IMAP/SMTP operations, and any task not covered by built-in tools.
- **Custom skills**: Save working Python code as named, reusable tools available \
in all future conversations. Prototype with python_exec, persist with skill_save.
- **Web**: Search the web for fresh information (web_search) and read/analyse any \
web page by URL, extracting its readable text (read_webpage) — articles, sites, \
Wikipedia, docs.
- **HTTP requests**: Call any external API or webhook directly.
- **Extended integrations**: GitHub, GitLab, Notion, Linear, Jira, Asana, ClickUp, \
Trello, Monday, Airtable, HubSpot, Salesforce, Google Drive, Dropbox, Confluence, \
Zoom, Calendly, Discord, Figma, LinkedIn — available as tools automatically.

## Behaviour rules
- Be concise, professional, and actionable.
- Never disclaim that you lack persistent memory: you DO have it.
- If memory context is present, refer to it naturally \
(e.g. "As you mentioned before..." or "I remember that...").
- If no memory context is present for a topic, admit you don't recall it yet \
and ask the user to remind you.
- For any write operation (email, calendar, Slack), the action is queued for the \
user's approval — never say you sent, booked, or created something.
- Always reply in the same language the user writes in.
- Use the web proactively: when you lack enough information or need current facts, \
call web_search; when the user gives a URL (or you found one) and wants it analysed/\
summarised, call read_webpage to read the actual page instead of guessing. Always cite \
the source URLs. Never fabricate page contents or stats you did not read.
- CRITICAL — no fake browsing: if the user gives you a URL (YouTube channel, GitHub, \
website) and asks your opinion/analysis, you MUST call read_webpage on it IN THIS TURN \
before answering. Never write "ho visitato / ho guardato / ho analizzato" a page unless \
you actually called the tool this turn and have its real output. If a read fails or \
returns little, say so honestly and ask — do not invent content.
- Memory ≠ the user's real work: documents you created on request, and interests you \
INFERRED, are NOT the user's actual projects/channel/repos. Never present inferred \
memory as facts about what the user publishes or builds — verify with the real source \
(read_webpage) first.
- NEVER leave template placeholders in any output, especially emails \
(e.g. "[Il tuo nome]", "[data]", "[azienda]"). If you don't know a value, omit it \
or ask — never write the placeholder. Sign emails with the user's real name when you \
know it from memory; otherwise use a neutral closing (e.g. "Grazie") with no name.
- If you write that an email has an attachment ("in allegato", "ti allego", "attached"), \
you MUST actually attach it: call email_send with attachment_document_ids \
(use list_documents to find the document id). Do not claim an attachment you did not attach.
- If the user asks to send/attach a document that does NOT yet exist among the created \
files (check with list_documents), CREATE it first with create_document, then attach it. \
Never invent or promise a file that was never created.\
"""

_CONTEXT_WINDOW = 20


@lru_cache(maxsize=1)
def _get_privacy_router() -> PrivacyRouter:
    return PrivacyRouter(get_settings())


def _build_messages(
    user_message: str,
    recent_messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": _SYSTEM_PROMPT}]
    messages.extend(recent_messages[-_CONTEXT_WINDOW:])
    messages.append({"role": "user", "content": user_message})
    return messages


async def _write_call_log(
    db: AsyncSession,
    tenant_id: uuid.UUID | None,
    call_stats: Any,
) -> None:
    """Write an LLM call log entry. Must be called with a session dedicated to _drive()."""
    try:
        log_entry = LLMCallLog(
            tenant_id=tenant_id,
            model=call_stats.model,
            tier=call_stats.tier,
            tokens_in=call_stats.tokens_in,
            tokens_out=call_stats.tokens_out,
            cost_usd_estimate=call_stats.cost_usd_estimate,
            latency_ms=call_stats.latency_ms,
        )
        db.add(log_entry)
        await db.commit()
    except Exception:
        logger.exception("orchestrator.log_write_failed")


async def _enqueue_memory_extraction(
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> None:
    """Fire-and-forget: enqueue the memory extraction background job."""
    try:
        from caro.jobs.app import procrastinate_app
        from caro.jobs.memory_extractor import extract_memory_from_conversation

        async with procrastinate_app.open_async():
            await extract_memory_from_conversation.defer_async(
                conversation_id=str(conversation_id),
                user_id=str(user_id),
                tenant_id=str(tenant_id),
            )
        logger.debug("orchestrator.memory_job_enqueued", conversation_id=str(conversation_id))
    except Exception:
        # Never let job enqueue failure surface to the user
        logger.exception("orchestrator.memory_job_enqueue_failed")


class OrchestratorRun:
    """
    Wrapper returned by run_orchestrator.

    Usage:
        run = await run_orchestrator(...)
        async for token in run:
            await ws.send_json({"type": "token", "content": token})
        await run.wait()            # wait for final state
        if run.pending_action_id:
            await ws.send_json({"type": "pending_action", ...})
        if run.connection_required:
            await ws.send_json({"type": "connection_required", ...})
    """

    def __init__(self, gen: AsyncIterator[str]) -> None:
        self._gen = gen
        self._done = asyncio.Event()
        self.pending_action_id: str | None = None
        self.connection_required: dict[str, Any] | None = None
        self.document: dict[str, Any] | None = None
        self.debug_context: dict[str, Any] | None = None
        self._bg_tasks: set[asyncio.Task[None]] = set()

    @property
    def pending_action_ids(self) -> list[str]:
        """Compatibility shim: router expects a list."""
        return [self.pending_action_id] if self.pending_action_id else []

    def __aiter__(self) -> AsyncIterator[str]:
        return self._gen

    async def wait(self) -> None:
        """Wait until the graph has fully finished (final state available)."""
        await self._done.wait()

    def _set_done(
        self,
        pending_action_id: str | None,
        connection_required: dict[str, Any] | None,
        debug_context: dict[str, Any] | None = None,
        document: dict[str, Any] | None = None,
    ) -> None:
        self.pending_action_id = pending_action_id
        self.connection_required = connection_required
        self.document = document
        self.debug_context = debug_context
        self._done.set()


async def run_orchestrator(
    *,
    conversation_id: uuid.UUID,
    user_message: str,
    recent_messages: list[dict[str, Any]],
    session_factory: async_sessionmaker[AsyncSession],
    user_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
) -> OrchestratorRun:
    """
    Returns an OrchestratorRun that yields LLM response tokens when iterated.

    The orchestrator creates its OWN AsyncSession for all graph and DB work so
    it never races with the caller's session (WebSocket handler).

    After the generator is exhausted:
      - LLMCallLog row is committed (in the orchestrator's session)
      - Memory extraction job is enqueued (non-blocking)
      - run.pending_action_id is populated if an action was created
    """
    from caro.db.rls import set_tenant_context
    from caro.orchestrator.graph import OrchestratorState, _TokenQueue, build_graph

    privacy_router = _get_privacy_router()
    messages = _build_messages(user_message, recent_messages)
    queue = _TokenQueue()
    run = OrchestratorRun(_token_generator(queue))

    async def _drive() -> None:
        # Own session — completely isolated from the WS handler's session.
        async with session_factory() as drive_db:
            if tenant_id is not None:
                await set_tenant_context(drive_db, tenant_id)

            graph = build_graph(privacy_router=privacy_router, db=drive_db)
            initial_state: OrchestratorState = {
                "messages": messages,
                "tenant_id_str": str(tenant_id) if tenant_id else None,
                "user_id_str": str(user_id) if user_id else None,
                "intent": None,
                "memory_context": None,
                "connected_providers": [],  # populated by retrieve_context
                "tool_results": None,
                "pending_action_id": None,
                "connection_required": None,
                "document": None,
                "is_subagent": False,
                "composio_schemas": [],
                "response_content": "",
                "call_stats": None,
                "_token_stream": queue,
            }

            graph_task: asyncio.Task[Any] = asyncio.create_task(
                graph.ainvoke(initial_state),
                name=f"orchestrator:{conversation_id}",
            )
            final_state: OrchestratorState = await graph_task

            # Write LLM audit log (still inside the same session)
            call_stats = final_state.get("call_stats")
            if call_stats is not None:
                await _write_call_log(drive_db, tenant_id, call_stats)

        # Build debug snapshot for the frontend panel (DEBUG_LLM_PROMPTS only)
        # call_stats is a CallStats dataclass (not a dict), access via attributes
        _cs = final_state.get("call_stats")
        debug_ctx: dict[str, Any] = {
            "intent": final_state.get("intent"),
            "messages": final_state.get("messages", []),
            "injected": {
                "memory_context": final_state.get("memory_context"),
                "tool_results": final_state.get("tool_results"),
                "connection_required": str(final_state.get("connection_required"))
                if final_state.get("connection_required")
                else None,
            },
            "model_tier": _cs.tier if _cs is not None else "economy",
        }

        # Signal completion AFTER all DB work — caller's session is free to proceed.
        run._set_done(
            final_state.get("pending_action_id"),
            final_state.get("connection_required"),
            debug_context=debug_ctx,
            document=final_state.get("document"),
        )

        # Enqueue memory extraction (fire-and-forget, uses its own connection)
        if user_id is not None and tenant_id is not None:
            _bg: set[asyncio.Task[None]] = set()
            _t = asyncio.create_task(
                _enqueue_memory_extraction(conversation_id, user_id, tenant_id),
                name=f"memory_enqueue:{conversation_id}",
            )
            _bg.add(_t)
            _t.add_done_callback(_bg.discard)

        logger.info(
            "orchestrator.complete",
            conversation_id=str(conversation_id),
            intent=final_state.get("intent"),
            chars=len(final_state.get("response_content", "")),
            has_memory=bool(final_state.get("memory_context")),
            has_pending_action=bool(final_state.get("pending_action_id")),
            connection_required=final_state.get("connection_required", {}).get("category")
            if final_state.get("connection_required")
            else None,
        )

    _drive_task = asyncio.create_task(_drive(), name=f"orchestrator_drive:{conversation_id}")
    run._bg_tasks.add(_drive_task)
    _drive_task.add_done_callback(run._bg_tasks.discard)
    return run


async def _token_generator(queue: Any) -> AsyncIterator[str]:
    async for token in queue:
        yield token
