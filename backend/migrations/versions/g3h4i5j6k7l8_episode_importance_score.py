"""add importance_score to episodes

Revision ID: g3h4i5j6k7l8  # pragma: allowlist secret
Revises: f2b3c4d5e6f7  # pragma: allowlist secret
Create Date: 2026-05-28

Adds importance_score FLOAT to episodes table (default 0.5, range 0.0-1.0).
Used by memory compression (ADR-016) to decide which episodes to preserve
verbatim vs. truncate when the memory context exceeds the token budget.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "g3h4i5j6k7l8"  # pragma: allowlist secret
down_revision: str | Sequence[str] | None = "f2b3c4d5e6f7"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Guard: column may already exist if the feature branch migration ran first
    conn = op.get_bind()
    col_exists = conn.execute(
        sa.text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_name='episodes' AND column_name='importance_score'"
        )
    ).scalar()
    if not col_exists:
        op.add_column(
            "episodes",
            sa.Column(
                "importance_score",
                sa.Float(),
                nullable=False,
                server_default="0.5",
            ),
        )


def downgrade() -> None:
    op.drop_column("episodes", "importance_score")
