"""
BackgroundGoal — persisted watch/trigger rules for proactive agent behaviour.

A BackgroundGoal encodes "when condition X occurs, do action Y and notify the
user in conversation Z".  The email_monitor job evaluates active goals on every
new email, and marks them triggered when the condition matches.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from caro.db.base import Base


class BackgroundGoal(Base):
    __tablename__ = "background_goals"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Human-readable description shown in watch_list
    description: Mapped[str] = mapped_column(String(1024), nullable=False, default="")

    # What event fires this goal
    # "email_received" | "email_reply" | "schedule" | "manual"
    trigger_type: Mapped[str] = mapped_column(String(64), nullable=False, default="email_received")
    # e.g. {"from_contains": "...", "subject_contains": "...", "body_contains": "..."}
    trigger_config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    # What to do when triggered
    # "create_calendar_event" | "send_email" | "notify_user" | "run_agent_with_context"
    action_type: Mapped[str] = mapped_column(String(64), nullable=False, default="notify_user")
    # action-specific parameters
    action_config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    # Lifecycle
    # "active" | "triggered" | "completed" | "cancelled"
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    # 1 = one-shot, -1 = recurring (fire every match)
    max_triggers: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    trigger_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    __table_args__ = (
        Index("ix_background_goals_user_id", "user_id"),
        Index("ix_background_goals_status", "status"),
    )

    def __repr__(self) -> str:
        return (
            f"<BackgroundGoal id={self.id} user={self.user_id} "
            f"trigger={self.trigger_type} status={self.status}>"
        )
