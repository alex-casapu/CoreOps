"""merge heads: c289db6ee8aa + j6k7l8m9n0o1

Revision ID: k7l8m9n0o1p2  # pragma: allowlist secret
Revises: c289db6ee8aa, j6k7l8m9n0o1  # pragma: allowlist secret
Create Date: 2026-06-01

"""

from collections.abc import Sequence

revision: str = "k7l8m9n0o1p2"
down_revision: tuple[str, str] = ("c289db6ee8aa", "j6k7l8m9n0o1")  # pragma: allowlist secret
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
