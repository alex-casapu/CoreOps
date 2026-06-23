"""add background_goals table

Revision ID: j6k7l8m9n0o1  # pragma: allowlist secret
Revises: i5j6k7l8m9n0  # pragma: allowlist secret
Create Date: 2026-06-01

Stores BackgroundGoal records for the proactive agent watch/trigger system.
Each row represents a user-defined rule: "when email X arrives, do Y".
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "j6k7l8m9n0o1"  # pragma: allowlist secret
down_revision = "i5j6k7l8m9n0"  # pragma: allowlist secret
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "background_goals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("description", sa.String(1024), nullable=False, server_default=""),
        sa.Column("trigger_type", sa.String(64), nullable=False, server_default="email_received"),
        sa.Column(
            "trigger_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("action_type", sa.String(64), nullable=False, server_default="notify_user"),
        sa.Column(
            "action_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("max_triggers", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("trigger_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("triggered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_background_goals_user_id", "background_goals", ["user_id"])
    op.create_index("ix_background_goals_status", "background_goals", ["status"])


def downgrade() -> None:
    op.drop_index("ix_background_goals_status", table_name="background_goals")
    op.drop_index("ix_background_goals_user_id", table_name="background_goals")
    op.drop_table("background_goals")
