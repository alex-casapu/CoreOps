"""memory_vector_index

Revision ID: f2b3c4d5e6f7  # pragma: allowlist secret
Revises: e1a2b3c4d5e6  # pragma: allowlist secret
Create Date: 2026-05-25

HNSW index on episodes.content_embedding for fast ANN search.
Separated from the schema migration so it can be rebuilt independently.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f2b3c4d5e6f7"  # pragma: allowlist secret
down_revision: str | Sequence[str] | None = "e1a2b3c4d5e6"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # HNSW index — cosine similarity, m=16, ef_construction=64
    # These parameters balance build time vs. recall quality for a small dataset.
    op.execute("""
        CREATE INDEX episodes_embedding_hnsw
        ON episodes
        USING hnsw (content_embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS episodes_embedding_hnsw")
