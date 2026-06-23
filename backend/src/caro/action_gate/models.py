"""
Action Gate models — PendingAction, ActionAuditLog.

ADR-008: Action Gate prima classe.
Invariante 2: tool write-external MAI eseguito senza approvazione utente.

Schema rules:
  - ActionAuditLog è IMMUTABILE: nessun updated_at, nessun deleted_at,
    nessun ON DELETE CASCADE sulla FK → PendingAction.
  - PendingAction.risk_level usa stringhe raw (no SQLAlchemy Enum DDL).
  - Connector vive in caro.identity.models — non ridefinire qui.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from caro.db.base import Base

# ── Raw-string enums (avoid SQLAlchemy enum DDL issues) ───────────────────────


class RiskLevel:
    READ_ONLY = "read_only"
    WRITE_INTERNAL = "write_internal"
    WRITE_EXTERNAL = "write_external"


class ActionStatus:
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


class AuditEventType:
    CREATED = "created"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


# ── Models ────────────────────────────────────────────────────────────────────


class PendingAction(Base):
    """
    An action proposed by the orchestrator that requires explicit user approval
    before it is executed.

    Immutable once approved/rejected/executed — create a new one to retry.
    """

    __tablename__ = "pending_actions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    action_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    assumptions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # "read_only" | "write_internal" | "write_external"
    risk_level: Mapped[str] = mapped_column(String(50), nullable=False)
    # "pending" | "approved" | "rejected" | "executed" | "failed"
    status: Mapped[str] = mapped_column(String(50), nullable=False, default=ActionStatus.PENDING)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    def __repr__(self) -> str:
        return (
            f"<PendingAction id={self.id} type={self.action_type!r} "
            f"status={self.status} risk={self.risk_level}>"
        )


class ActionAuditLog(Base):
    """
    Immutable append-only audit trail for every state transition of a PendingAction.

    NEVER add:
      - updated_at
      - deleted_at
      - ON DELETE CASCADE on pending_action_id FK
    The log must survive even if the PendingAction is deleted.
    """

    __tablename__ = "action_audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    # SET NULL — log survives deletion of PendingAction
    pending_action_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("pending_actions.id", ondelete="SET NULL"),
        nullable=True,
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # "created" | "approved" | "rejected" | "executed" | "failed"
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    event_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    def __repr__(self) -> str:
        return (
            f"<ActionAuditLog id={self.id} action={self.pending_action_id} event={self.event_type}>"
        )
