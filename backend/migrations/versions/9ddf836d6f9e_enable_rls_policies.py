"""enable_rls_policies

Enable Row-Level Security on all tenant-scoped tables (Invariante 6).
Policy: SELECT/INSERT/UPDATE/DELETE filtered by app.current_tenant_id session variable.

Revision ID: 9ddf836d6f9e  # pragma: allowlist secret
Revises: 73dbeda0b8cc  # pragma: allowlist secret
Create Date: 2026-05-25

"""

from collections.abc import Sequence

from alembic import op

revision: str = "9ddf836d6f9e"  # pragma: allowlist secret
down_revision: str | Sequence[str] | None = "73dbeda0b8cc"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Tables that get RLS enabled — extend this list as new tenant-scoped tables are added
TENANT_SCOPED_TABLES = ["users", "connectors"]


def upgrade() -> None:
    conn = op.get_bind()
    for table in TENANT_SCOPED_TABLES:
        conn.execute(
            __import__("sqlalchemy").text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        )
        conn.execute(
            __import__("sqlalchemy").text(f"""
                CREATE POLICY tenant_isolation ON {table}
                USING (
                    tenant_id = current_setting('app.current_tenant_id', true)::uuid
                )
            """)
        )

    # Allow the application user to set this session variable
    # (the db user 'cosai' needs USAGE on the setting namespace)
    conn.execute(
        __import__("sqlalchemy").text("""
            DO $$
            BEGIN
                -- Ensure the setting namespace exists by setting a dummy value
                PERFORM set_config('app.current_tenant_id', '', false);
            EXCEPTION WHEN OTHERS THEN
                NULL;
            END;
            $$;
        """)
    )


def downgrade() -> None:
    conn = op.get_bind()
    for table in reversed(TENANT_SCOPED_TABLES):
        conn.execute(
            __import__("sqlalchemy").text(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        )
        conn.execute(
            __import__("sqlalchemy").text(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
        )
