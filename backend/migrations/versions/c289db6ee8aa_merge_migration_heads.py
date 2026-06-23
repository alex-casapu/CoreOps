"""merge_migration_heads

Revision ID: c289db6ee8aa
Revises: c3d4e5f6a7b8, i5j6k7l8m9n0
Create Date: 2026-05-30 09:05:59.269538

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "c289db6ee8aa"  # pragma: allowlist secret
down_revision: str | Sequence[str] | None = (
    "c3d4e5f6a7b8",  # pragma: allowlist secret
    "i5j6k7l8m9n0",  # pragma: allowlist secret
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
