"""add slack to connector_provider_enum

Revision ID: c3d4e5f6a7b8  # pragma: allowlist secret
Revises: b2c3d4e5f6a7  # pragma: allowlist secret
Create Date: 2026-05-25

"""

from __future__ import annotations

from alembic import op

revision = "c3d4e5f6a7b8"  # pragma: allowlist secret
down_revision = "b2c3d4e5f6a7"  # pragma: allowlist secret
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ALTER TYPE ADD VALUE cannot run inside a transaction in PostgreSQL.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE connector_provider_enum ADD VALUE IF NOT EXISTS 'slack'")


def downgrade() -> None:
    # Cannot remove enum values in PostgreSQL — no-op.
    pass
