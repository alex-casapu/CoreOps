"""add composio to connector_provider_enum

Revision ID: i5j6k7l8m9n0  # pragma: allowlist secret
Revises: h4i5j6k7l8m9  # pragma: allowlist secret
Create Date: 2026-05-28

Adds 'composio' as a ConnectorProvider to support the Composio integration
layer (ADR-020). Stores the encrypted Composio API key in oauth_token_encrypted.
"""

from __future__ import annotations

from alembic import op

revision = "i5j6k7l8m9n0"  # pragma: allowlist secret
down_revision = "h4i5j6k7l8m9"  # pragma: allowlist secret
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ALTER TYPE ADD VALUE cannot run inside a transaction in PostgreSQL.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE connector_provider_enum ADD VALUE IF NOT EXISTS 'composio'")


def downgrade() -> None:
    # Cannot remove PostgreSQL enum values — intentional no-op.
    pass
