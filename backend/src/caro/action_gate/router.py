"""
Action Gate API router.

Endpoints:
  GET  /api/actions/pending
  POST /api/actions/{id}/approve
  POST /api/actions/{id}/reject
  POST /api/actions/{id}/edit-and-approve
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from caro.action_gate.service import (
    ActionAlreadyProcessedError,
    ActionGateService,
    ActionNotFoundError,
    ExecutionResult,
)
from caro.auth.dependencies import get_current_user
from caro.db.session import get_db_session as get_db
from caro.identity.models import User

router = APIRouter(prefix="/api/actions", tags=["actions"])


# ── Schemas ───────────────────────────────────────────────────────────────────


class PendingActionOut(BaseModel):
    id: uuid.UUID
    action_type: str
    payload: dict[str, Any]
    assumptions: dict[str, Any]
    provenance: dict[str, Any]
    risk_level: str
    status: str
    conversation_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class RejectRequest(BaseModel):
    reason: str = ""


class EditAndApproveRequest(BaseModel):
    payload: dict[str, Any]


class ExecutionResultOut(BaseModel):
    """Deterministic execution outcome — read from ActionAuditLog, never from LLM."""

    action_id: uuid.UUID
    succeeded: bool | None  # None = still pending
    event_type: str
    error: str | None = None
    occurred_at: datetime | None = None

    model_config = {"from_attributes": True}

    @classmethod
    def from_domain(cls, r: ExecutionResult) -> ExecutionResultOut:
        return cls(
            action_id=r.action_id,
            succeeded=r.succeeded,
            event_type=r.event_type,
            error=r.error,
            occurred_at=r.occurred_at,
        )


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.get("/pending", response_model=list[PendingActionOut])
async def list_pending_actions(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[PendingActionOut]:
    svc = ActionGateService(db)
    actions = await svc.list_pending(user_id=user.id, tenant_id=user.tenant_id)
    return [PendingActionOut.model_validate(a) for a in actions]


@router.post("/{action_id}/approve", response_model=PendingActionOut)
async def approve_action(
    action_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PendingActionOut:
    svc = ActionGateService(db)
    try:
        action = await svc.approve(action_id, user_id=user.id, tenant_id=user.tenant_id)
    except ActionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Action not found"
        ) from exc
    except ActionAlreadyProcessedError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e)) from e
    return PendingActionOut.model_validate(action)


@router.post("/{action_id}/reject", response_model=PendingActionOut)
async def reject_action(
    action_id: uuid.UUID,
    body: RejectRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PendingActionOut:
    svc = ActionGateService(db)
    try:
        action = await svc.reject(
            action_id, user_id=user.id, tenant_id=user.tenant_id, reason=body.reason
        )
    except ActionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Action not found"
        ) from exc
    except ActionAlreadyProcessedError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e)) from e
    return PendingActionOut.model_validate(action)


@router.post("/{action_id}/edit-and-approve", response_model=PendingActionOut)
async def edit_and_approve_action(
    action_id: uuid.UUID,
    body: EditAndApproveRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PendingActionOut:
    svc = ActionGateService(db)
    try:
        action = await svc.edit_and_approve(
            action_id,
            user_id=user.id,
            tenant_id=user.tenant_id,
            new_payload=body.payload,
        )
    except ActionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Action not found"
        ) from exc
    except ActionAlreadyProcessedError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e)) from e
    return PendingActionOut.model_validate(action)


@router.get("/{action_id}/execution-result", response_model=ExecutionResultOut)
async def get_execution_result(
    action_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ExecutionResultOut:
    """
    Return the deterministic execution outcome for an action.

    Reads from ActionAuditLog — NEVER infers from LLM output.
    Returns succeeded=None when no execution event has been recorded yet.
    """
    svc = ActionGateService(db)
    result = await svc.get_execution_result(action_id, user_id=user.id, tenant_id=user.tenant_id)
    return ExecutionResultOut.from_domain(result)
