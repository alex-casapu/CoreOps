"""initial_empty

Revision ID: 90b10234907c
Revises:
Create Date: 2026-05-24 22:26:47.915981

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "90b10234907c"  # pragma: allowlist secret
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
