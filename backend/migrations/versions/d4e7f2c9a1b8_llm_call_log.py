"""llm_call_log

Revision ID: d4e7f2c9a1b8  # pragma: allowlist secret
Revises: c3f8a21b9e05  # pragma: allowlist secret
Create Date: 2026-05-25

"""

from collections.abc import Sequence

from alembic import op

revision: str = "d4e7f2c9a1b8"  # pragma: allowlist secret
down_revision: str | Sequence[str] | None = "c3f8a21b9e05"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE llm_call_logs (
            id                UUID        NOT NULL DEFAULT gen_random_uuid(),
            tenant_id         UUID,
            model             VARCHAR(120) NOT NULL,
            tier              VARCHAR(50)  NOT NULL,
            tokens_in         INTEGER      NOT NULL DEFAULT 0,
            tokens_out        INTEGER      NOT NULL DEFAULT 0,
            cost_usd_estimate NUMERIC(10,6) NOT NULL DEFAULT 0,
            latency_ms        INTEGER      NOT NULL DEFAULT 0,
            called_at         TIMESTAMPTZ  NOT NULL DEFAULT now(),
            PRIMARY KEY (id)
        )
    """)
    op.execute("CREATE INDEX ix_llm_call_logs_tenant_id ON llm_call_logs (tenant_id)")
    op.execute("CREATE INDEX ix_llm_call_logs_called_at ON llm_call_logs (called_at)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_llm_call_logs_called_at")
    op.execute("DROP INDEX IF EXISTS ix_llm_call_logs_tenant_id")
    op.execute("DROP TABLE IF EXISTS llm_call_logs")
