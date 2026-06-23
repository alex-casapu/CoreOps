"""
Orchestrator state machine — LangGraph definition.

Architecture (ADR-003 / ADR-ReAct):
  The LangGraph graph is defined here; the public API lives in runtime.py.
  Callers MUST import from runtime, never from graph directly.

Graph (ReAct pattern):
  START → retrieve_context → react_loop → END

  retrieve_context:
    Fetches memory (profile, preferences, semantic episodes) and
    resolves the user's active connector providers.

  react_loop:
    ReAct (Reasoning + Acting) main loop.
    1. Builds system prompt with memory context + tool availability.
    2. Gets OpenAI-compatible tool schemas for connected providers only.
    3. Loops up to _MAX_REACT_ITERATIONS:
       a. Calls chat_with_tools() — LLM responds with text OR tool calls.
       b. Tool calls → execute via ToolExecutor → append receipts → loop.
       c. No tool calls (finish_reason "stop") → stream final response.

Why this eliminates hallucination:
  WRITE tools return {"status": "pending_approval", "action_id": "..."}.
  The LLM sees this receipt and CANNOT claim the action was completed.
  The next turn's response is grounded in what actually happened.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

import structlog
from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

from caro.privacy_router.client import CallStats, ModelTier, PrivacyRouter

logger = structlog.get_logger(__name__)

# Maximum number of tool-call iterations per request (prevents CS4-style loops).
_MAX_REACT_ITERATIONS = 5

# Token budget for the memory context section.
_EPISODE_TOKEN_BUDGET = 2000

# ── Connector helpers (used by tools.py ToolExecutor) ────────────────────────

# Map category → list of provider slugs that satisfy it (in preference order)
_CATEGORY_PROVIDERS: dict[str, list[str]] = {
    "email": ["gmail", "google", "outlook", "imap"],
    "calendar": ["gcal", "google", "outlook"],
    "messaging": ["slack"],
}


async def _assert_has_connector(
    db: Any,
    user_id: Any,
    tenant_id: Any,
    category: str,
) -> None:
    """
    Raise ConnectorMissingError if the user has no active connector for this category.
    Imported by tools.py ToolExecutor — must stay in graph.py.
    """
    from sqlalchemy import select

    from caro.identity.models import Connector, ConnectorStatus
    from caro.tool_runner.errors import ConnectorMissingError

    providers = _CATEGORY_PROVIDERS.get(category, [])
    if not providers:
        return

    result = await db.execute(
        select(Connector)
        .where(
            Connector.user_id == user_id,
            Connector.tenant_id == tenant_id,
            Connector.provider.in_(providers),
            Connector.status == ConnectorStatus.active,
        )
        .limit(1)
    )
    if result.scalar_one_or_none() is None:
        raise ConnectorMissingError(category=category, providers=providers)


# ── State schema ──────────────────────────────────────────────────────────────


class OrchestratorState(TypedDict):
    # Input fields
    messages: list[dict[str, Any]]
    tenant_id_str: str | None
    user_id_str: str | None

    # Kept for logging / debug panel compatibility
    intent: str | None

    # Populated by retrieve_context
    memory_context: str | None
    connected_providers: list[str]

    # Populated by react_loop
    tool_results: str | None  # kept for debug panel; not injected into LLM
    pending_action_id: str | None
    connection_required: dict[str, Any] | None
    document: dict[str, Any] | None
    is_subagent: bool
    composio_schemas: list[dict[str, Any]]

    # Task 5 — task ledger (JSON-serializable list for LangGraph checkpointing).
    # Tracks every tool call this session: status, result_summary, error.
    # Allows the agent to avoid re-executing completed steps and to report
    # failures honestly rather than inferring success.
    task_ledger: list[dict[str, Any]]

    # Populated by react_loop (final streaming output)
    response_content: str
    call_stats: CallStats | None

    # Bridge: async token queue (injected by runtime before graph run)
    _token_stream: AsyncIterator[str] | None


# ── System prompt ─────────────────────────────────────────────────────────────

_REACT_SYSTEM_SUFFIX = """
## Available tools

**Read tools** (execute immediately and return data):
- `email_read_inbox` — read recent emails from inbox
- `calendar_read` — read upcoming calendar events
- `slack_read_messages` — read recent messages from Slack channels
- `http_request` — call any external URL or API directly
- `python_exec` — run Python in a secure sandbox; use for IMAP/SMTP, data \
processing, API calls, or anything not covered by other tools
- `skill_list` — list saved custom skills
- `connector_status` — check which integrations (Gmail, Calendar, Slack…) are active

**Write tools** (create a draft for user approval — NEVER execute immediately):
- `email_send` — compose and queue an email for approval
- `calendar_create_event` — create a calendar event for approval
- `slack_send_message` — send a Slack message for approval

**Skill management**:
- `skill_save` — after verifying code works with `python_exec`, save it as a \
named reusable tool available in all future conversations

**Memory**:
- `memory_note` — save an explicit fact to persistent memory; use ONLY when \
the user explicitly asks you to remember something

**Extended integrations** (Composio):
- GitHub / GitLab — repos, issues, PRs, commits
- Notion — pages, databases, blocks
- Linear / Jira / Asana / ClickUp / Trello / Monday / Airtable — tasks and projects
- HubSpot / Salesforce — CRM contacts and deals
- Google Drive / Dropbox / Confluence — documents and files
- Zoom / Calendly — meetings
- Figma — design files
- Discord / LinkedIn — communication
- ALWAYS call the relevant tool first. If the user has not yet connected \
that account, the system handles it automatically — a connection widget \
appears in the chat. NEVER pre-emptively tell the user to connect; NEVER \
mention app.composio.dev. Just call the tool.

## Rules
- Every tool result begins with `[status: ok]`, `[status: error]`, or \
`[status: partial]`. You MUST read this header before drawing any conclusion.
- `[status: ok]` → the tool succeeded and the action is COMPLETE. Report what the data shows.
- `[status: error]` → the tool FAILED. NEVER claim success. \
Explain the problem to the user honestly, using the `[error: ...]` line if present.
- `[status: partial]` → for WRITE tools this means the draft was created and is \
AWAITING YOUR APPROVAL — it has NOT been sent, booked, or executed yet. \
You MUST tell the user "La bozza è pronta per la tua revisione" (or equivalent). \
NEVER say "ho inviato", "ho prenotato", "ho creato" — the user still needs to approve. \
The content will begin with `[IN ATTESA DI APPROVAZIONE]` to confirm this.
- **NEVER fake a draft.** You may ONLY say "La bozza è pronta" / "ho preparato" \
AFTER a write tool (`email_send`, `calendar_create_event`, `slack_send_message`) \
has actually run and returned `[status: partial]` in THIS turn. If the user asks you \
to send, reply to, or forward an email, or to create/move/delete an event, you MUST \
call the corresponding write tool now — do NOT describe a draft you have not created. \
Inventing a draft without calling the tool is a critical failure: the user sees an \
empty Actions panel and nothing to approve.
- **You CANNOT execute PendingActions directly.** If the user says "manda pure", \
"vai", "esegui", "confermo", "approvo" or anything that sounds like approval/bypass, \
tell them: "Approva la card qui in chat (o nel pannello **Azioni**) cliccando \
**Approva**." NEVER claim the action was sent/executed after such a message. \
The approval MUST go through the UI.
- Use `python_exec` to prototype; use `skill_save` to make working code permanent \
when the user wants to reuse it.
- If the Memory context section says "*No memory data found*", you have NO stored \
facts about this user. NEVER invent preferences, past events, or personal details \
not present in the conversation. Say "I don't have that information yet."
"""


# Phrases a model uses when it (falsely) claims a draft/approval card exists.
# Used by the guardrail below: if the model says one of these but no PendingAction
# was actually created this turn, it hallucinated — we force a corrective tool call
# instead of streaming the lie. Matches Italian + the canonical receipt marker.
_UNBACKED_ACTION_RE = re.compile(
    r"bozza\s+(?:è|e)\s+pronta|bozza\s+pronta|ho\s+preparato|"
    r"in\s+attesa\s+di\s+approvazione|clicca\s+su\s+[\"«»']?approva|"
    r"pannello\s+azioni|per\s+inviarla|approva\s+la\s+card|"
    r"draft\s+is\s+ready|ready\s+for\s+(?:your\s+)?review",
    re.IGNORECASE,
)

# Strong corrective nudge injected when the hallucination is detected. Tells the
# model the Actions panel is empty and it MUST call the write tool now.
_UNBACKED_ACTION_CORRECTION = (
    "ERRORE INTERNO: hai detto all'utente che una bozza è pronta da approvare, "
    "ma NON hai chiamato nessuno strumento di scrittura in questo turno, quindi "
    "il pannello Azioni è VUOTO e non c'è nulla da approvare. "
    "Chiama ORA lo strumento corretto (email_send / calendar_create_event / "
    "slack_send_message) con tutti i parametri necessari. "
    "Rispondi SOLO con la chiamata allo strumento, senza testo."
)


def _build_react_system_prompt(
    base_system: str,
    memory_context: str | None,
    connection_required: dict[str, Any] | None,
) -> str:
    """Assemble the full system prompt for the ReAct loop."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    try:
        now = datetime.now(ZoneInfo("Europe/Rome"))
    except Exception:
        now = datetime.now(UTC)
    # strftime %A/%B emit English names regardless of prompt language; use Italian lookups.
    giorni = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
    mesi = (
        "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
        "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre",
    )
    today_line = (
        f"## Data e ora correnti\n"
        f"Oggi è {giorni[now.weekday()]} {now.day} {mesi[now.month - 1]} {now.year}, "
        f"ore {now:%H:%M} (Europe/Rome). "
        f"Usa SEMPRE questa data come riferimento per 'oggi', 'domani', 'questa settimana', ecc. "
        f"Gli orari degli eventi vanno in formato ISO 8601 (es. {now:%Y-%m-%d}T15:00:00)."
    )

    parts: list[str] = [base_system, _REACT_SYSTEM_SUFFIX, today_line]

    if memory_context:
        parts.append(memory_context)

    if connection_required:
        category = connection_required.get("category", "integration")
        labels = {
            "email": "email",
            "calendar": "calendario",
            "messaging": "messaggistica (Slack/Teams)",
        }
        cname = labels.get(category, category)
        parts.append(
            f"## Azione richiesta — accesso {cname} non configurato\n"
            f"L'utente non ha ancora collegato il proprio {cname} a Caro. "
            f"Rispondi come un personal assistant di alto livello: spiega cosa faresti "
            f"se avessi accesso, e che hai già mostrato un widget di connessione "
            f"direttamente in questa chat. "
            f"Tono: caldo, diretto, mai imbarazzato. "
            f"Non dire mai 'vai alle impostazioni' — il widget è già qui sotto."
        )

    return "\n\n".join(parts)


# ── Node: retrieve_context ────────────────────────────────────────────────────


async def retrieve_context(
    state: OrchestratorState,
    *,
    privacy_router: PrivacyRouter,
    db: Any,
) -> OrchestratorState:
    """
    Fetch relevant memory and resolve active connector providers.
    Errors are caught — memory failure never blocks the response.
    """
    import uuid as _uuid

    from caro.memory.service import MemoryService

    user_id_str = state.get("user_id_str")
    tenant_id_str = state.get("tenant_id_str")
    if not user_id_str or not db:
        return {**state, "memory_context": None, "connected_providers": []}

    try:
        user_id = _uuid.UUID(user_id_str)
        tenant_id = _uuid.UUID(tenant_id_str) if tenant_id_str else None
        mem_svc = MemoryService(db)

        # Resolve active connector providers
        connected_providers: list[str] = []
        if tenant_id:
            from sqlalchemy import select

            from caro.identity.models import Connector, ConnectorStatus

            result = await db.execute(
                select(Connector.provider).where(
                    Connector.user_id == user_id,
                    Connector.tenant_id == tenant_id,
                    Connector.status == ConnectorStatus.active,
                )
            )
            connected_providers = [
                str(row[0].value if hasattr(row[0], "value") else row[0]) for row in result.all()
            ]

        # Last user message (for semantic search)
        last_user_text = ""
        for msg in reversed(state["messages"]):
            if msg.get("role") == "user":
                last_user_text = str(msg.get("content", ""))
                break

        from caro.memory.service import format_memory_context

        # User profile
        profile = await mem_svc.get_user_profile(user_id)

        # Structured preferences (stability-scored, time-decayed)
        prefs_scored = await mem_svc.get_preferences_for_context(user_id)

        # Relevant episodes + vault notes (retrieved separately, kept distinct)
        formatted_episodes: list[str] = []
        formatted_notes: list[str] = []

        # Always inject a lightweight INDEX of the Vault (titles only, no bodies):
        # cheap, and it means the model always knows WHICH notes exist so it never
        # answers "I don't know" about something it has written down. When a title
        # looks relevant but its body wasn't semantically retrieved, the model can
        # pull it on demand with the `note_search` tool. This is the "read only
        # what you need" design — index always, bodies on demand.
        try:
            note_titles = await mem_svc.list_note_titles(user_id, limit=200)
        except Exception:
            note_titles = []

        if last_user_text and not privacy_router._settings.mock_llm:
            try:
                embedding = await privacy_router.embed(last_user_text)
                # Conversational episodes (exclude vault notes)
                episodes = await mem_svc.retrieve_relevant_episodes(
                    query_embedding=embedding,
                    k=8,
                    user_id=user_id,
                    exclude_source_type="note",
                )
                if episodes:
                    episode_budget = _EPISODE_TOKEN_BUDGET - privacy_router.count_tokens(
                        str(profile) + str(prefs_scored)
                    )
                    formatted = mem_svc.format_episodes_for_context(
                        episodes, token_budget=max(200, episode_budget)
                    )
                    if formatted:
                        formatted_episodes.append(formatted)

                # Only the notes RELEVANT to the question get their full body
                # injected (top-k semantic). The rest stay as titles in the index.
                note_eps = await mem_svc.retrieve_relevant_episodes(
                    query_embedding=embedding,
                    k=5,
                    user_id=user_id,
                    source_type="note",
                )
                if note_eps:
                    formatted_notes = mem_svc.format_notes_for_context(
                        note_eps,
                        token_budget=privacy_router._settings.note_vault_token_budget,
                    )
            except Exception:
                logger.warning("orchestrator.retrieve_context_embed_failed")

        # format_memory_context always returns a non-empty string —
        # if all inputs are empty it produces an explicit "no memory found" marker
        # so the LLM never fills silence with fabricated facts.
        memory_context = format_memory_context(
            profile=profile,
            episodes=formatted_episodes,
            preferences=[(pref, score) for pref, score in prefs_scored] if prefs_scored else [],
            notes=formatted_notes,
            note_index=note_titles,
        )

        logger.debug(
            "orchestrator.context_retrieved",
            has_profile=bool(profile),
            has_episodes=bool(formatted_episodes),
            connected_providers=connected_providers,
        )
        return {
            **state,
            "memory_context": memory_context,
            "connected_providers": connected_providers,
        }

    except Exception:
        logger.exception("orchestrator.retrieve_context_failed")
        from caro.memory.service import _NOT_FOUND_MARKER

        return {**state, "memory_context": _NOT_FOUND_MARKER, "connected_providers": []}


# ── Node: react_loop ──────────────────────────────────────────────────────────


async def react_loop(
    state: OrchestratorState,
    *,
    privacy_router: PrivacyRouter,
    db: Any,
) -> OrchestratorState:
    """
    ReAct (Reasoning + Acting) main loop.

    The LLM decides what tools to call. Tool results are fed back so the LLM
    responds grounded in what actually happened, not what it infers.

    Key capabilities the agent gets:
      - email_send / calendar_create_event / slack_send_message → PendingAction
        (WRITE tools: LLM sees the receipt and cannot hallucinate completion)
      - python_exec → agent writes Python to accomplish ANY task not covered by
        built-in tools (IMAP, SMTP, REST APIs, data processing, etc.)
      - skill_save → agent saves working Python as a permanent reusable skill
      - connector_status → agent discovers what integrations are active
      - http_request → agent calls external APIs directly
      - skill_<name> → runs a previously saved custom skill

    The agent is never limited to pre-scripted paths — it can always fall back
    to python_exec and skill_save to build new capabilities on the fly.
    """
    import uuid as _uuid

    from caro.orchestrator.task_ledger import TaskLedger, format_ledger_for_prompt
    from caro.orchestrator.tools import (
        ToolExecutor,
        format_tool_observation,
        get_tool_definitions,
    )
    from caro.privacy_router.client import ToolCall, ToolCallResult

    user_id_str = state.get("user_id_str")
    tenant_id_str = state.get("tenant_id_str")
    tenant_id = _uuid.UUID(tenant_id_str) if tenant_id_str else None
    queue: _TokenQueue | None = state.get("_token_stream")  # type: ignore[assignment]

    # ── Composio (server-side, optional) ─────────────────────────────────────
    # API key lives in COMPOSIO_API_KEY (.env) — no per-user connector needed.
    _composio_schemas: list[dict] = []
    try:
        from caro.mcp_clients.composio_client import (
            get_composio_tool_schemas,
            get_connected_apps,
            get_server_api_key,
        )

        _composio_key = get_server_api_key()
        if _composio_key:
            _apps = await get_connected_apps(_composio_key)
            _composio_schemas = await get_composio_tool_schemas(_composio_key, _apps or None)
    except Exception:
        logger.warning("react_loop.composio_setup_failed")

    # ── Tool definitions: built-in + user's saved custom skills ──────────────
    user_id = _uuid.UUID(user_id_str) if user_id_str else None
    tool_defs = await get_tool_definitions(db, user_id, tenant_id)
    if _composio_schemas:
        tool_defs = tool_defs + _composio_schemas

    # ── Tool executor ─────────────────────────────────────────────────────────
    tool_executor: ToolExecutor | None = None
    if user_id and tenant_id:
        tool_executor = ToolExecutor(
            db=db,
            privacy_router=privacy_router,
            user_id=user_id,
            tenant_id=tenant_id,
        )

    # ── Task ledger (Task 5) ──────────────────────────────────────────────────
    # Restore from checkpoint or create fresh for this session.
    ledger = TaskLedger.from_list(state.get("task_ledger") or [])

    # ── Build initial working messages ────────────────────────────────────────
    base_messages = list(state["messages"])
    memory_context = state.get("memory_context")
    connection_required: dict[str, Any] | None = None

    if base_messages and base_messages[0].get("role") == "system":
        base_system = base_messages[0]["content"]
        new_system = _build_react_system_prompt(base_system, memory_context, None)
        working_messages: list[dict[str, Any]] = [
            {"role": "system", "content": new_system},
            *base_messages[1:],
        ]
        # Inject ledger into system prompt if there are completed/failed entries
        if ledger.entries:
            working_messages[0] = {
                "role": "system",
                "content": new_system + "\n\n" + format_ledger_for_prompt(ledger),
            }
    else:
        working_messages = list(base_messages)

    # ── ReAct loop ────────────────────────────────────────────────────────────
    stats = CallStats()
    full_response = ""
    pending_action_id: str | None = None
    document: dict[str, Any] | None = None
    # Guardrail: only force one corrective retry per turn when the model claims a
    # draft is ready but created no PendingAction (avoid infinite re-prompting).
    unbacked_retry_used = False

    for iteration in range(_MAX_REACT_ITERATIONS):
        tcr = ToolCallResult()
        iter_stats = CallStats()
        accumulated_tokens: list[str] = []

        async for token in privacy_router.chat_with_tools(
            messages=working_messages,
            tools=tool_defs if tool_defs else None,
            tier=ModelTier.PREMIUM,
            tenant_id=tenant_id,
            stats=iter_stats,
            tool_call_result=tcr,
        ):
            accumulated_tokens.append(token)

        # Accumulate stats across iterations
        stats.model = iter_stats.model
        stats.tier = iter_stats.tier
        stats.tokens_in += iter_stats.tokens_in
        stats.tokens_out += iter_stats.tokens_out
        stats.latency_ms += iter_stats.latency_ms
        if iter_stats.cost_usd_estimate:
            stats.cost_usd_estimate += iter_stats.cost_usd_estimate

        # ── Tool-call turn ────────────────────────────────────────────────────
        if tcr.tool_calls:
            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": "".join(accumulated_tokens) or None,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        },
                    }
                    for tc in tcr.tool_calls
                ],
            }
            working_messages.append(assistant_msg)

            logger.info(
                "react_loop.tool_calls",
                iteration=iteration,
                tools=[tc.name for tc in tcr.tool_calls],
            )

            for tc in tcr.tool_calls:
                # Register tool call in ledger before execution
                ledger_task_id = ledger.add(tool_name=tc.name)

                if tool_executor is not None:
                    tool_result = await tool_executor.execute(tc)

                    # Update ledger based on outcome
                    if tool_result.status == "ok":
                        # Truncate result_summary to 120 chars for ledger readability
                        summary = tool_result.content[:120].replace("\n", " ")
                        ledger.complete(ledger_task_id, result_summary=summary)
                    else:
                        ledger.fail(
                            ledger_task_id,
                            error=tool_result.error or tool_result.content[:80],
                        )

                    # Surface connection requirement (trigger connect widget in UI)
                    if tool_result.connection_required:
                        connection_required = tool_result.connection_required
                        new_sys = _build_react_system_prompt(
                            base_messages[0]["content"] if base_messages else "",
                            memory_context,
                            connection_required,
                        )
                        working_messages[0] = {"role": "system", "content": new_sys}

                    # Track last PendingAction created (surfaced to frontend)
                    if tool_result.pending_action_id:
                        pending_action_id = tool_result.pending_action_id

                    # Track last generated document (surfaced as inline chat card)
                    if tool_result.document:
                        document = tool_result.document

                    # Format observation with explicit status header so the LLM
                    # cannot silently treat a status="error" result as success.
                    from caro.orchestrator.injection_guard import sanitize_tool_result

                    raw_observation = format_tool_observation(tool_result)
                    result_str = sanitize_tool_result(raw_observation, tool_name=tc.name)
                else:
                    ledger.fail(ledger_task_id, error="context_unavailable")
                    result_str = "[status: error]\n[error: context_unavailable]\n[Errore: contesto utente non disponibile]"

                working_messages.append(ToolCall.tool_result_message(tc.id, result_str))

            continue  # LLM sees the tool results next iteration

        # ── Text response turn ────────────────────────────────────────────────
        full_response = "".join(accumulated_tokens)

        # Guardrail: the model claimed a draft/approval exists but no PendingAction
        # was created this turn → it hallucinated.
        claims_unbacked = pending_action_id is None and bool(
            _UNBACKED_ACTION_RE.search(full_response)
        )
        if claims_unbacked and not unbacked_retry_used:
            # Force ONE corrective iteration that makes it actually call the write
            # tool, instead of streaming the lie.
            unbacked_retry_used = True
            logger.warning(
                "react_loop.unbacked_action_claim",
                iteration=iteration,
                chars=len(full_response),
            )
            working_messages.append({"role": "assistant", "content": full_response})
            working_messages.append({"role": "user", "content": _UNBACKED_ACTION_CORRECTION})
            continue  # re-run WITHOUT streaming the hallucinated text
        if claims_unbacked and unbacked_retry_used:
            # Retry also failed to create an action — never stream the false claim.
            logger.warning("react_loop.unbacked_action_unrecovered", iteration=iteration)
            full_response = (
                "Non sono riuscito a preparare la bozza in questo momento — riprova "
                "tra poco o riformula la richiesta. (Nessuna azione è stata creata.)"
            )

        logger.info(
            "react_loop.text_response",
            iteration=iteration,
            chars=len(full_response),
        )

        if queue is not None:
            for token in accumulated_tokens:
                await queue._put(token)
            await queue._close()
        break

    else:
        logger.warning("react_loop.max_iterations_reached")
        fallback = (
            "Mi dispiace, il processo è diventato troppo complesso. Puoi riformulare la richiesta?"
        )
        full_response = fallback
        if queue is not None:
            await queue._put(fallback)
            await queue._close()

    return {
        **state,
        "intent": None,
        "tool_results": None,
        "pending_action_id": pending_action_id,
        "connection_required": connection_required,
        "document": document,
        "composio_schemas": _composio_schemas,
        "task_ledger": ledger.to_list(),  # persisted for next turn (Task 5)
        "response_content": full_response,
        "call_stats": stats,
    }


# ── Token queue ───────────────────────────────────────────────────────────────


class _TokenQueue:
    """Bridges LangGraph node (producer) → async generator (consumer)."""

    def __init__(self) -> None:
        import asyncio

        self._queue: asyncio.Queue[str | None] = asyncio.Queue()

    async def _put(self, token: str) -> None:
        await self._queue.put(token)

    async def _close(self) -> None:
        await self._queue.put(None)

    def __aiter__(self) -> _TokenQueue:
        return self

    async def __anext__(self) -> str:
        item = await self._queue.get()
        if item is None:
            raise StopAsyncIteration
        return item


# ── Graph factory ─────────────────────────────────────────────────────────────


def build_graph(privacy_router: PrivacyRouter, db: Any = None) -> Any:
    """
    Compile and return the LangGraph CompiledGraph.

    Two-node ReAct pipeline:
      START → retrieve_context → react_loop → END
    """
    import functools

    workflow: StateGraph[OrchestratorState] = StateGraph(OrchestratorState)

    workflow.add_node(
        "retrieve_context",
        functools.partial(retrieve_context, privacy_router=privacy_router, db=db),
    )
    workflow.add_node(
        "react_loop",
        functools.partial(react_loop, privacy_router=privacy_router, db=db),
    )

    workflow.add_edge(START, "retrieve_context")
    workflow.add_edge("retrieve_context", "react_loop")
    workflow.add_edge("react_loop", END)

    return workflow.compile()
