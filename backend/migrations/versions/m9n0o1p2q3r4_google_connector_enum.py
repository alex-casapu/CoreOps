"""add 'google' value to connector_provider_enum

Revision ID: m9n0o1p2q3r4  # pragma: allowlist secret
Revises: l8m9n0o1p2q3  # pragma: allowlist secret
Create Date: 2026-06-10

The unified Google connector (Gmail + Calendar in one OAuth grant) uses
provider='google'. The Python enum already defines it but the DB enum was
created without it, so any query binding ConnectorProvider.google (the
gmail/gcal credential loaders use provider.in_([google, ...])) errored with
InvalidTextRepresentation. This adds the missing value.
"""

from __future__ import annotations

from alembic import op

revision = "m9n0o1p2q3r4"  # pragma: allowlist secret
down_revision = "l8m9n0o1p2q3"  # pragma: allowlist secret
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ADD VALUE is allowed inside a transaction on PG 12+; the value just can't
    # be *used* until the transaction commits (which is fine — no later step in
    # this migration uses it).
    op.execute("ALTER TYPE connector_provider_enum ADD VALUE IF NOT EXISTS 'google'")


def downgrade() -> None:
    # PostgreSQL cannot drop a single enum value without recreating the type.
    # Leaving the value in place is harmless, so downgrade is a no-op.
    pass
