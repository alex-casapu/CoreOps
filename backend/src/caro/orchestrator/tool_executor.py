"""
Tool Executor — bridges the ReAct loop's LLM tool-call names
(from tool_schemas.py) to the backend ToolRunner implementations.

Architecture:
  READ tools  → execute via ToolRunner, return JSON result string
  WRITE tools → ToolRunner creates PendingAction (NEVER executes),
                return receipt with status="pending_approval".
                The LLM sees this receipt and CANNOT hallucinate completion.

Injection guard applied to every tool output.

Tool name mapping:
  email_read_inbox  → gmail.list_inbox / outlook.list_inbox
  email_send        → gmail.send_email / outlook.send_email   (WRITE)
  calendar_read     → gcal.list_events / outlook.list_events
  calendar_create   → gcal.create_event                       (WRITE)
  slack_read        → slack.get_messages
  slack_send        → slack.send_message                      (WRITE)
  memory_save       → MemoryService.upsert_profile
"""

from __future__ import annotations

import json
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from caro.orchestrator.injection_guard import sanitize_tool_result
from caro.tool_runner.runner import ToolRunner, UserContext

logger = structlog.get_logger(__name__)


class ToolExecutor:
    """
    Executes LLM tool calls from the ReAct loop against backend implementations.

    Tracks the last pending_action_id so the caller can surface it after the loop.
    """

    def __init__(
        self,
        runner: ToolRunner,
        user_context: UserContext,
        db: AsyncSession,
        connected_providers: list[str],
    ) -> None:
        self.runner = runner
        self.user_context = user_context
        self.db = db
        # Normalise to plain strings in case enum values sneak in
        self.connected_providers: list[str] = [
            str(p.value if hasattr(p, "value") else p) for p in connected_providers
        ]
        self._last_pending_action_id: str | None = None

    @property
    def last_pending_action_id(self) -> str | None:
        """UUID string of the most recent PendingAction created, or None."""
        return self._last_pending_action_id

    # ── Provider helpers ──────────────────────────────────────────────────────

    def _email_provider(self) -> str:
        """Return the active email provider slug (gmail > outlook > imap)."""
        for p in ("gmail", "outlook", "imap"):
            if p in self.connected_providers:
                return p
        return "gmail"  # will fail at runtime — surfaced as error to LLM

    def _calendar_provider(self) -> str:
        for p in ("gcal", "outlook"):
            if p in self.connected_providers:
                return p
        return "gcal"

    def _check_providers(self, category: str, providers: list[str]) -> None:
        """Raise ConnectorMissingError if none of *providers* is active."""
        if not any(p in self.connected_providers for p in providers):
            from caro.tool_runner.errors import ConnectorMissingError

            raise ConnectorMissingError(category=category, providers=providers)

    # ── Public dispatch ───────────────────────────────────────────────────────

    async def execute(self, tool_name: str, arguments: dict[str, Any]) -> str:
        """
        Execute *tool_name* with *arguments* and return a JSON string receipt.

        Never raises — errors are returned as {"status": "error", "error": "..."}.
        Injection guard is applied to the result before returning.
        """
        try:
            raw = await self._dispatch(tool_name, arguments)
            result_str = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
            return sanitize_tool_result(result_str, tool_name=tool_name)
        except Exception as exc:
            logger.exception("tool_executor.error", tool=tool_name)
            return json.dumps({"status": "error", "error": str(exc)})

    async def _dispatch(self, tool_name: str, args: dict[str, Any]) -> Any:
        handlers = {
            "email_read_inbox": self._email_read_inbox,
            "email_send": self._email_send,
            "calendar_read": self._calendar_read,
            "calendar_create": self._calendar_create,
            "slack_read": self._slack_read,
            "slack_send": self._slack_send,
            "memory_save": self._memory_save,
        }
        handler = handlers.get(tool_name)
        if handler is None:
            return {"status": "error", "error": f"Unknown tool: {tool_name!r}"}
        return await handler(args)

    # ── Email ─────────────────────────────────────────────────────────────────

    async def _email_read_inbox(self, args: dict[str, Any]) -> Any:
        self._check_providers("email", ["gmail", "outlook", "imap"])
        provider = self._email_provider()
        tool_name = f"{provider}.list_inbox"

        params: dict[str, Any] = {}
        if args.get("date_range") == "this_week":
            params["days"] = 7

        result = await self.runner.execute(
            tool_name, params=params, user_context=self.user_context, db=self.db
        )
        if not result:
            return {"emails": [], "summary": "No emails found."}

        emails = []
        for e in result:
            if hasattr(e, "from_"):
                emails.append(
                    {
                        "from": getattr(e, "from_", ""),
                        "subject": getattr(e, "subject", ""),
                        "snippet": getattr(e, "snippet", "") or getattr(e, "summary", ""),
                        "thread_id": getattr(e, "thread_id", ""),
                        "priority": getattr(e, "priority", "normal"),
                    }
                )
            elif isinstance(e, dict):
                emails.append(e)

        logger.info("tool_executor.email_read", count=len(emails))
        return {"emails": emails}

    async def _email_send(self, args: dict[str, Any]) -> Any:
        self._check_providers("email", ["gmail", "outlook"])
        provider = self._email_provider()
        if provider == "imap":
            # IMAP is read-only; prefer gmail or outlook
            provider = next(
                (p for p in ("gmail", "outlook") if p in self.connected_providers),
                "gmail",
            )

        params = {
            "to": args.get("to", ""),
            "subject": args.get("subject", ""),
            "body": args.get("body", ""),
        }
        if thread_id := args.get("thread_id"):
            params["thread_id"] = thread_id

        # WRITE_EXTERNAL: ToolRunner creates PendingAction, NEVER sends directly.
        pending_action = await self.runner.execute(
            f"{provider}.send_email",
            params=params,
            user_context=self.user_context,
            db=self.db,
            provenance={"skill": "react_email_send"},
        )
        action_id = str(pending_action.id)
        self._last_pending_action_id = action_id

        logger.info(
            "tool_executor.email_send_staged",
            action_id=action_id,
            to=params["to"],
            subject=params["subject"],
        )
        return {
            "status": "pending_approval",
            "action_id": action_id,
            "to": pending_action.payload.get("to", params["to"]),
            "subject": pending_action.payload.get("subject", params["subject"]),
            "message": (
                "Email draft created and staged for your approval. "
                "The email has NOT been sent yet. "
                "Approve or edit it in the widget below."
            ),
        }

    # ── Calendar ──────────────────────────────────────────────────────────────

    async def _calendar_read(self, args: dict[str, Any]) -> Any:
        self._check_providers("calendar", ["gcal", "outlook"])
        provider = self._calendar_provider()
        tool_name = f"{provider}.list_events"

        params: dict[str, Any] = {}
        if time_min := args.get("time_min"):
            params["time_min"] = time_min
        if time_max := args.get("time_max"):
            params["time_max"] = time_max

        result = await self.runner.execute(
            tool_name, params=params, user_context=self.user_context, db=self.db
        )
        if not result:
            return {"events": [], "summary": "No events found."}

        events = []
        for e in result if isinstance(result, list) else [result]:
            if hasattr(e, "title") or hasattr(e, "summary"):
                events.append(
                    {
                        "title": getattr(e, "title", "") or getattr(e, "summary", ""),
                        "start": str(getattr(e, "start", "")),
                        "end": str(getattr(e, "end", "")),
                        "attendees": getattr(e, "attendees", []),
                        "location": getattr(e, "location", ""),
                    }
                )
            elif isinstance(e, dict):
                events.append(e)

        logger.info("tool_executor.calendar_read", count=len(events))
        return {"events": events}

    async def _calendar_create(self, args: dict[str, Any]) -> Any:
        self._check_providers("calendar", ["gcal", "outlook"])
        provider = self._calendar_provider()

        params = {
            "title": args.get("title", ""),
            "start": args.get("start", ""),
            "end": args.get("end", ""),
            "attendees": args.get("attendees", []),
            "description": args.get("description", ""),
            "location": args.get("location", ""),
        }

        pending_action = await self.runner.execute(
            f"{provider}.create_event",
            params=params,
            user_context=self.user_context,
            db=self.db,
            provenance={"skill": "react_calendar_create"},
        )
        action_id = str(pending_action.id)
        self._last_pending_action_id = action_id

        logger.info(
            "tool_executor.calendar_create_staged",
            action_id=action_id,
            title=params["title"],
        )
        return {
            "status": "pending_approval",
            "action_id": action_id,
            "title": params["title"],
            "start": params["start"],
            "end": params["end"],
            "message": (
                "Calendar event staged for your approval. "
                "It has NOT been created yet. "
                "Approve or edit it in the widget below."
            ),
        }

    # ── Slack ─────────────────────────────────────────────────────────────────

    async def _slack_read(self, args: dict[str, Any]) -> Any:
        self._check_providers("messaging", ["slack"])

        result = await self.runner.execute(
            "slack.get_messages",
            params={"limit": args.get("limit", 15)},
            user_context=self.user_context,
            db=self.db,
        )
        if not result:
            return {"messages": [], "summary": "No recent Slack messages found."}

        messages = []
        for m in result[:20]:
            if isinstance(m, dict):
                messages.append(m)
            elif hasattr(m, "text"):
                messages.append(
                    {
                        "channel": getattr(m, "channel_id", ""),
                        "user": getattr(m, "user", ""),
                        "text": getattr(m, "text", ""),
                    }
                )

        logger.info("tool_executor.slack_read", count=len(messages))
        return {"messages": messages}

    async def _slack_send(self, args: dict[str, Any]) -> Any:
        self._check_providers("messaging", ["slack"])

        params = {
            "channel": args.get("channel", ""),
            "text": args.get("text", ""),
        }

        pending_action = await self.runner.execute(
            "slack.send_message",
            params=params,
            user_context=self.user_context,
            db=self.db,
            provenance={"skill": "react_slack_send"},
        )
        action_id = str(pending_action.id)
        self._last_pending_action_id = action_id

        logger.info(
            "tool_executor.slack_send_staged",
            action_id=action_id,
            channel=params["channel"],
        )
        return {
            "status": "pending_approval",
            "action_id": action_id,
            "channel": params["channel"],
            "message": (
                "Slack message staged for your approval. "
                "It has NOT been sent yet. "
                "Approve or edit it in the widget below."
            ),
        }

    # ── Memory ────────────────────────────────────────────────────────────────

    async def _memory_save(self, args: dict[str, Any]) -> Any:
        from caro.memory.service import MemoryService

        key = args.get("key", "").strip()
        value = args.get("value", "")

        if not key:
            return {"status": "error", "error": "key is required"}

        mem_svc = MemoryService(self.db)
        await mem_svc.upsert_profile(self.user_context.user_id, {key: value})

        logger.info("tool_executor.memory_saved", key=key)
        return {"status": "saved", "key": key, "value": str(value)}
