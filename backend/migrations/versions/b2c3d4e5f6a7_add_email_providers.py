"""add outlook and imap to connector_provider_enum

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6  # pragma: allowlist secret
Create Date: 2026-05-25 00:00:00.000000

"""

from __future__ import annotations

from alembic import op

# revision identifiers, used by Alembic.
revision = "b2c3d4e5f6a7"  # pragma: allowlist secret
down_revision = "a1b2c3d4e5f6"  # pragma: allowlist secret
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ALTER TYPE ADD VALUE cannot run inside a transaction in PostgreSQL.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE connector_provider_enum ADD VALUE IF NOT EXISTS 'outlook'")
        op.execute("ALTER TYPE connector_provider_enum ADD VALUE IF NOT EXISTS 'imap'")


def downgrade() -> None:
    # Cannot remove enum values in Postgres — no-op.
    pass
