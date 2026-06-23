"""add custom_skills table

Revision ID: l8m9n0o1p2q3  # pragma: allowlist secret
Revises: k7l8m9n0o1p2  # pragma: allowlist secret
Create Date: 2026-06-10

Stores user-defined Python skills the agent writes via python_exec and saves
with skill_save. Loaded as tool definitions at the start of each conversation.
The model (caro.orchestrator.custom_skills.CustomSkill) shipped without a
migration; this creates the missing table.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "l8m9n0o1p2q3"  # pragma: allowlist secret
down_revision = "k7l8m9n0o1p2"  # pragma: allowlist secret
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "custom_skills",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("skill_name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column(
            "parameters_schema",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column("execution_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("user_id", "skill_name", name="uq_custom_skill_user_name"),
    )
    op.create_index("ix_custom_skills_user_id", "custom_skills", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_custom_skills_user_id", table_name="custom_skills")
    op.drop_table("custom_skills")
