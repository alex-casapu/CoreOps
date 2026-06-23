"""
Action Gate Service — gestisce l'approvazione/rifiuto delle PendingAction.

Endpoints pubblici (via router.py):
  GET  /api/actions/pending
  POST /api/actions/{id}/approve
  POST /api/actions/{id}/reject
  POST /api/actions/{id}/edit-and-approve

Task-3 extension:
  ExecutionResult — frozen dataclass with the deterministic outcome of an action.
  ApproveResult   — returned by approve/edit_and_approve, embeds ExecutionResult.
  get_execution_result() — reads from ActionAuditLog, never infers from LLM output.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from caro.action_gate.models import (
    ActionAuditLog,
    ActionStatus,
    AuditEventType,
    PendingAction,
)
from caro.tool_runner.runner import ToolNotFoundError, UserContext, get_tool_runner

logger = structlog.get_logger(__name__)


# ── Deterministic execution result ────────────────────────────────────────────


@dataclass(frozen=True)
class ExecutionResult:
    """
    Outcome of a write-external action — read deterministically from ActionAuditLog.

    Fields
    ------
    action_id  : The PendingAction UUID this result belongs to.
    succeeded  : True  → "executed" audit event found.
                 False → "failed"   audit event found.
                 None  → no execution event yet ("pending").
    event_type : The raw audit event type string ("executed" | "failed" | "pending").
    error      : Error description from the audit log (failed only).
    occurred_at: Timestamp of the execution event (None if pending).
    """

    action_id: uuid.UUID
    succeeded: bool | None
    event_type: str
    error: str | None = None
    occurred_at: datetime | None = None


@dataclass(frozen=True)
class ApproveResult:
    """
    Returned by approve() and edit_and_approve().

    Embeds an ExecutionResult so callers NEVER need to infer execution status
    from LLM output — the deterministic source of truth is always attached.
    """

    action_id: uuid.UUID
    action_type: str
    execution_result: ExecutionResult


class ActionGateError(Exception):
    pass


class ActionNotFoundError(ActionGateError):
    pass


class ActionAlreadyProcessedError(ActionGateError):
    pass


class ActionGateService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def list_pending(
        self,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
        limit: int = 50,
    ) -> list[PendingAction]:
        result = await self._db.execute(
            select(PendingAction)
            .where(
                PendingAction.user_id == user_id,
                PendingAction.tenant_id == tenant_id,
                PendingAction.status == ActionStatus.PENDING,
            )
            .order_by(PendingAction.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_execution_result(
        self,
        action_id: uuid.UUID,
        *,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> ExecutionResult:
        """
        Read the execution outcome for an action from ActionAuditLog.

        This is the ONLY authoritative source of truth — never infer status from
        LLM output or PendingAction.status alone.

        Returns an ExecutionResult with:
          succeeded=True   if an "executed" event is found (last wins)
          succeeded=False  if a "failed"   event is found (last wins)
          succeeded=None   if no execution event exists yet ("pending")
        """
        result = await self._db.execute(
            select(ActionAuditLog)
            .where(
                ActionAuditLog.pending_action_id == action_id,
                ActionAuditLog.user_id == user_id,
                ActionAuditLog.tenant_id == tenant_id,
            )
            .order_by(ActionAuditLog.occurred_at.asc())
        )
        rows = result.scalars().all()

        # Walk rows to find the last "executed" or "failed" event
        last_exec_row = None
        for row in rows:
            if row.event_type in (AuditEventType.EXECUTED, AuditEventType.FAILED):
                last_exec_row = row

        if last_exec_row is None:
            return ExecutionResult(
                action_id=action_id,
                succeeded=None,
                event_type="pending",
            )

        if last_exec_row.event_type == AuditEventType.EXECUTED:
            return ExecutionResult(
                action_id=action_id,
                succeeded=True,
                event_type=last_exec_row.event_type,
                occurred_at=last_exec_row.occurred_at,
            )

        # FAILED
        error_detail = last_exec_row.event_data.get("error") if last_exec_row.event_data else None
        return ExecutionResult(
            action_id=action_id,
            succeeded=False,
            event_type=last_exec_row.event_type,
            error=error_detail or "execution failed",
            occurred_at=last_exec_row.occurred_at,
        )

    async def approve(
        self,
        action_id: uuid.UUID,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> PendingAction:
        action = await self._get_and_validate(action_id, user_id, tenant_id)
        return await self._execute_and_log(action, user_id, tenant_id)

    async def reject(
        self,
        action_id: uuid.UUID,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
        reason: str = "",
    ) -> PendingAction:
        action = await self._get_and_validate(action_id, user_id, tenant_id)
        now = datetime.now(UTC)
        await self._db.execute(
            update(PendingAction)
            .where(PendingAction.id == action_id)
            .values(status=ActionStatus.REJECTED, updated_at=now)
        )
        await self._append_audit(
            pending_action_id=action_id,
            tenant_id=tenant_id,
            user_id=user_id,
            event_type=AuditEventType.REJECTED,
            event_data={"reason": reason},
        )
        await self._db.commit()
        await self._db.refresh(action)
        logger.info("action_gate.rejected", action_id=str(action_id))
        return action

    async def edit_and_approve(
        self,
        action_id: uuid.UUID,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
        new_payload: dict[str, Any],
    ) -> PendingAction:
        action = await self._get_and_validate(action_id, user_id, tenant_id)
        # Update payload with user-edited values before execution
        await self._db.execute(
            update(PendingAction)
            .where(PendingAction.id == action_id)
            .values(payload=new_payload, updated_at=datetime.now(UTC))
        )
        await self._db.commit()
        await self._db.refresh(action)
        return await self._execute_and_log(action, user_id, tenant_id)

    # ── Internals ─────────────────────────────────────────────────────────────

    async def _get_and_validate(
        self,
        action_id: uuid.UUID,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> PendingAction:
        result = await self._db.execute(
            select(PendingAction).where(
                PendingAction.id == action_id,
                PendingAction.user_id == user_id,
                PendingAction.tenant_id == tenant_id,
            )
        )
        action = result.scalar_one_or_none()
        if action is None:
            raise ActionNotFoundError(f"Action {action_id} not found")
        if action.status != ActionStatus.PENDING:
            raise ActionAlreadyProcessedError(f"Action {action_id} is already {action.status}")
        return action

    async def _execute_and_log(
        self,
        action: PendingAction,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> PendingAction:
        """Approve → execute via ToolRunner → log result."""
        now = datetime.now(UTC)
        # Mark approved first
        await self._db.execute(
            update(PendingAction)
            .where(PendingAction.id == action.id)
            .values(status=ActionStatus.APPROVED, updated_at=now)
        )
        await self._append_audit(
            pending_action_id=action.id,
            tenant_id=tenant_id,
            user_id=user_id,
            event_type=AuditEventType.APPROVED,
            event_data={},
        )
        await self._db.commit()

        # Execute via ToolRunner
        user_ctx = UserContext(
            user_id=user_id,
            tenant_id=tenant_id,
            conversation_id=action.conversation_id,
        )
        runner = get_tool_runner()

        # Re-register the relevant MCP client tools using THIS request's DB session.
        # The ToolRunner is a global singleton; its handlers capture a DB session via
        # closure at registration time.  By the time an action is approved (a separate
        # HTTP request), the original session is closed → stale closure.  Re-registering
        # here overwrites the handler with a fresh closure that captures self._db.
        _prefix = action.action_type.split(".")[0]
        try:
            if _prefix == "gmail":
                from caro.mcp_clients.gmail_client import register_gmail_tools

                register_gmail_tools(runner, self._db)
            elif _prefix == "imap":
                from caro.mcp_clients.imap_client import register_imap_tools

                register_imap_tools(runner, self._db)
            elif _prefix == "outlook":
                from caro.mcp_clients.outlook_client import register_outlook_tools

                register_outlook_tools(runner, self._db)
            elif _prefix == "gcal":
                from caro.mcp_clients.gcal_client import register_gcal_tools

                register_gcal_tools(runner, self._db)
            elif _prefix == "slack":
                from caro.mcp_clients.slack_client import register_slack_tools

                register_slack_tools(runner, self._db)
        except Exception:
            logger.warning("action_gate.tool_registration_failed", prefix=_prefix)

        # Resolve document attachments (email sends) into in-memory parts. We keep
        # only the document IDs in the stored payload (small, auditable) and load
        # the bytes here, at send time, into a throwaway copy passed to the tool.
        run_payload = await self._resolve_attachments(action, user_id)

        try:
            tool = runner._tools.get(action.action_type)
            if tool is None:
                raise ToolNotFoundError(
                    f"Tool '{action.action_type}' not registered. "
                    f"Registered: {runner.registered_tools()}"
                )
            result = await runner._run(  # bypasses gate — action already approved
                tool,
                run_payload,
                user_ctx,
            )
            new_status = ActionStatus.EXECUTED
            event_type = AuditEventType.EXECUTED
            event_data: dict[str, Any] = {"result": str(result)[:500]}
        except (ToolNotFoundError, Exception) as exc:
            logger.exception("action_gate.execution_failed", action_id=str(action.id))
            new_status = ActionStatus.FAILED
            event_type = AuditEventType.FAILED
            event_data = {"error": str(exc)}

        await self._db.execute(
            update(PendingAction)
            .where(PendingAction.id == action.id)
            .values(status=new_status, updated_at=datetime.now(UTC))
        )
        await self._append_audit(
            pending_action_id=action.id,
            tenant_id=tenant_id,
            user_id=user_id,
            event_type=event_type,
            event_data=event_data,
        )
        await self._db.commit()
        await self._db.refresh(action)
        logger.info("action_gate.executed", action_id=str(action.id), status=new_status)
        return action

    async def _resolve_attachments(
        self,
        action: PendingAction,
        user_id: uuid.UUID,
    ) -> dict[str, Any]:
        """
        For email send actions, turn `attachment_document_ids` into actual
        `attachments` parts the send_email tools understand:
            [{"filename", "mime_type", "content_b64"}]

        Returns a shallow copy of the payload (never mutates the stored one).
        Missing/foreign documents are skipped — we never block the send for them.
        """
        payload: dict[str, Any] = dict(action.payload or {})
        if not action.action_type.endswith(".send_email"):
            return payload

        raw_ids = payload.get("attachment_document_ids")
        if not raw_ids:
            return payload

        import base64
        import re

        from caro.documents.service import DocumentService

        # Extract UUIDs from whatever shape the payload holds (list, string,
        # stringified list) so a malformed id never silently drops the attachment.
        uuid_re = re.compile(
            r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
        )
        doc_ids = uuid_re.findall(str(raw_ids))

        svc = DocumentService(self._db)
        attachments: list[dict[str, str]] = []
        for raw_id in doc_ids:
            try:
                doc = await svc.get(user_id=user_id, document_id=uuid.UUID(str(raw_id)))
            except (ValueError, TypeError):
                doc = None
            if doc is None:
                logger.warning("action_gate.attachment_not_found", document_id=str(raw_id))
                continue
            attachments.append(
                {
                    "filename": doc.filename,
                    "mime_type": doc.mime_type,
                    "content_b64": base64.b64encode(doc.content).decode("ascii"),
                }
            )

        if attachments:
            payload["attachments"] = attachments
        return payload

    async def _append_audit(
        self,
        *,
        pending_action_id: uuid.UUID,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        event_type: str,
        event_data: dict[str, Any],
    ) -> None:
        entry = ActionAuditLog(
            pending_action_id=pending_action_id,
            tenant_id=tenant_id,
            user_id=user_id,
            event_type=event_type,
            event_data=event_data,
        )
        self._db.add(entry)
