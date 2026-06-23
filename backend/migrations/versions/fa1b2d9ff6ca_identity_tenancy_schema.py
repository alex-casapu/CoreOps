"""identity_tenancy_schema

Revision ID: fa1b2d9ff6ca  # pragma: allowlist secret
Revises: 90b10234907c  # pragma: allowlist secret
Create Date: 2026-05-25

"""

from collections.abc import Sequence

from alembic import op

revision: str = "fa1b2d9ff6ca"  # pragma: allowlist secret
down_revision: str | Sequence[str] | None = "90b10234907c"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Written as raw SQL to avoid SQLAlchemy's automatic CREATE TYPE emission
    # inside op.create_table(), which does not honour checkfirst and would
    # raise DuplicateObject if the type was already created.

    # ── Enums ──────────────────────────────────────────────────────────────────
    op.execute("CREATE TYPE plan_tier_enum AS ENUM ('pro', 'business', 'enterprise')")
    op.execute("CREATE TYPE user_role_enum AS ENUM ('owner', 'admin', 'member')")
    op.execute("CREATE TYPE connector_provider_enum AS ENUM ('gmail', 'gcal')")
    op.execute("CREATE TYPE connector_status_enum AS ENUM ('active', 'revoked', 'error')")

    # ── tenants ────────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE tenants (
            id          UUID        NOT NULL DEFAULT gen_random_uuid(),
            name        VARCHAR(255) NOT NULL,
            plan_tier   plan_tier_enum NOT NULL DEFAULT 'pro',
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            deleted_at  TIMESTAMPTZ,
            PRIMARY KEY (id)
        )
    """)

    # ── users ──────────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE users (
            id           UUID         NOT NULL DEFAULT gen_random_uuid(),
            tenant_id    UUID         NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
            auth_user_id VARCHAR(255) UNIQUE,
            email        VARCHAR(255) NOT NULL UNIQUE,
            name         VARCHAR(255) NOT NULL,
            role         user_role_enum NOT NULL DEFAULT 'owner',
            created_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
            deleted_at   TIMESTAMPTZ,
            PRIMARY KEY (id)
        )
    """)
    op.execute("CREATE INDEX ix_users_tenant_id ON users (tenant_id)")

    # ── connectors ─────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE connectors (
            id                    UUID        NOT NULL DEFAULT gen_random_uuid(),
            tenant_id             UUID        NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            user_id               UUID        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            provider              connector_provider_enum NOT NULL,
            oauth_token_encrypted TEXT,
            status                connector_status_enum NOT NULL DEFAULT 'active',
            created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (id)
        )
    """)
    op.execute("CREATE INDEX ix_connectors_tenant_id ON connectors (tenant_id)")
    op.execute("CREATE INDEX ix_connectors_user_id ON connectors (user_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS connectors")
    op.execute("DROP INDEX IF EXISTS ix_connectors_user_id")
    op.execute("DROP INDEX IF EXISTS ix_connectors_tenant_id")
    op.execute("DROP INDEX IF EXISTS ix_users_tenant_id")
    op.execute("DROP TABLE IF EXISTS users")
    op.execute("DROP TABLE IF EXISTS tenants")

    op.execute("DROP TYPE IF EXISTS connector_status_enum")
    op.execute("DROP TYPE IF EXISTS connector_provider_enum")
    op.execute("DROP TYPE IF EXISTS user_role_enum")
    op.execute("DROP TYPE IF EXISTS plan_tier_enum")
