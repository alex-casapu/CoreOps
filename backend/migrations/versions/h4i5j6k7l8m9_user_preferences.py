"""add user_preferences table

Revision ID: h4i5j6k7l8m9  # pragma: allowlist secret
Revises: g3h4i5j6k7l8  # pragma: allowlist secret
Create Date: 2026-05-28

Structured personalization cache (ADR-017).
Replaces flat user_profiles with typed, stability-scored preferences that
support time decay, pinning, and explicit user corrections.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "h4i5j6k7l8m9"  # pragma: allowlist secret
down_revision: str | Sequence[str] | None = "g3h4i5j6k7l8"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_preferences",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("pref_class", sa.String(20), nullable=False),
        sa.Column("pref_key", sa.String(255), nullable=False),
        sa.Column("pref_value", sa.dialects.postgresql.JSONB(), nullable=False),
        sa.Column("stability_score", sa.Float(), nullable=False, server_default=sa.text("0.5")),
        sa.Column(
            "source_type", sa.String(20), nullable=False, server_default=sa.text("'inferred'")
        ),
        sa.Column("evidence_count", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "last_confirmed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("pinned", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("forgotten", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "user_id", "pref_class", "pref_key", name="uq_pref_tenant_user_class_key"
        ),
    )
    op.execute("ALTER TABLE user_preferences ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON user_preferences
        USING (tenant_id = (current_setting('app.current_tenant_id', true)::text)::uuid)
        """
    )
    op.create_index("ix_user_preferences_user_id", "user_preferences", ["user_id"])
    op.create_index("ix_user_preferences_tenant_id", "user_preferences", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_user_preferences_tenant_id", table_name="user_preferences")
    op.drop_index("ix_user_preferences_user_id", table_name="user_preferences")
    op.drop_table("user_preferences")
