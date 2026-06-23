"""memory_schema

Revision ID: e1a2b3c4d5e6  # pragma: allowlist secret
Revises: d4e7f2c9a1b8  # pragma: allowlist secret
Create Date: 2026-05-25

"""

from collections.abc import Sequence

from alembic import op

revision: str = "e1a2b3c4d5e6"  # pragma: allowlist secret
down_revision: str | Sequence[str] | None = "d4e7f2c9a1b8"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_EMBEDDING_DIM = 1536


def upgrade() -> None:
    # Ensure pgvector extension is available
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # ── episodes ──────────────────────────────────────────────────────────────
    op.execute(f"""
        CREATE TABLE episodes (
            id               UUID         NOT NULL DEFAULT gen_random_uuid(),
            tenant_id        UUID         NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            user_id          UUID         NOT NULL REFERENCES users(id)   ON DELETE CASCADE,
            content_text     TEXT         NOT NULL,
            content_embedding vector({_EMBEDDING_DIM}),
            source_type      VARCHAR(50)  NOT NULL DEFAULT 'conversation',
            source_id        UUID,
            metadata         JSONB,
            created_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
            PRIMARY KEY (id)
        )
    """)
    op.execute("CREATE INDEX ix_episodes_tenant_id ON episodes (tenant_id)")
    op.execute("CREATE INDEX ix_episodes_user_id   ON episodes (user_id)")
    op.execute("CREATE INDEX ix_episodes_created_at ON episodes (created_at)")
    op.execute("ALTER TABLE episodes ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_isolation ON episodes
        USING (
            tenant_id = (current_setting('app.current_tenant_id', true)::text)::uuid
        )
    """)

    # ── entities ──────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE entities (
            id          UUID         NOT NULL DEFAULT gen_random_uuid(),
            tenant_id   UUID         NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            name        VARCHAR(255) NOT NULL,
            entity_type VARCHAR(50)  NOT NULL,
            properties  JSONB        NOT NULL DEFAULT '{}',
            created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
            updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
            deleted_at  TIMESTAMPTZ,
            PRIMARY KEY (id),
            CONSTRAINT uq_entity_tenant_name_type UNIQUE (tenant_id, name, entity_type)
        )
    """)
    op.execute("CREATE INDEX ix_entities_tenant_id ON entities (tenant_id)")
    op.execute("ALTER TABLE entities ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_isolation ON entities
        USING (
            tenant_id = (current_setting('app.current_tenant_id', true)::text)::uuid
        )
    """)

    # ── relationships ─────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE relationships (
            id               UUID         NOT NULL DEFAULT gen_random_uuid(),
            tenant_id        UUID         NOT NULL REFERENCES tenants(id)   ON DELETE CASCADE,
            source_entity_id UUID         NOT NULL REFERENCES entities(id)  ON DELETE CASCADE,
            target_entity_id UUID         NOT NULL REFERENCES entities(id)  ON DELETE CASCADE,
            rel_type         VARCHAR(100) NOT NULL,
            metadata         JSONB,
            created_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
            PRIMARY KEY (id)
        )
    """)
    op.execute(
        "CREATE INDEX ix_relationships_source ON relationships (tenant_id, source_entity_id)"
    )
    op.execute(
        "CREATE INDEX ix_relationships_target ON relationships (tenant_id, target_entity_id)"
    )
    op.execute("ALTER TABLE relationships ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_isolation ON relationships
        USING (
            tenant_id = (current_setting('app.current_tenant_id', true)::text)::uuid
        )
    """)

    # ── facts ─────────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE facts (
            id            UUID         NOT NULL DEFAULT gen_random_uuid(),
            tenant_id     UUID         NOT NULL REFERENCES tenants(id)   ON DELETE CASCADE,
            entity_id     UUID         NOT NULL REFERENCES entities(id)  ON DELETE CASCADE,
            fact_key      VARCHAR(255) NOT NULL,
            fact_value    JSONB        NOT NULL,
            source_refs   JSONB        NOT NULL DEFAULT '[]',
            valid_from    TIMESTAMPTZ  NOT NULL DEFAULT now(),
            valid_to      TIMESTAMPTZ,
            superseded_at TIMESTAMPTZ,
            superseded_by UUID         REFERENCES facts(id) ON DELETE SET NULL,
            PRIMARY KEY (id)
        )
    """)
    op.execute("CREATE INDEX ix_facts_entity_id  ON facts (entity_id)")
    op.execute("CREATE INDEX ix_facts_tenant_key ON facts (tenant_id, fact_key)")
    op.execute("ALTER TABLE facts ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_isolation ON facts
        USING (
            tenant_id = (current_setting('app.current_tenant_id', true)::text)::uuid
        )
    """)

    # ── user_profiles ─────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE user_profiles (
            id                UUID         NOT NULL DEFAULT gen_random_uuid(),
            tenant_id         UUID         NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            user_id           UUID         NOT NULL REFERENCES users(id)   ON DELETE CASCADE,
            profile_key       VARCHAR(255) NOT NULL,
            profile_value     JSONB        NOT NULL,
            confidence_signal JSONB        NOT NULL DEFAULT '{}',
            source_refs       JSONB        NOT NULL DEFAULT '[]',
            updated_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
            PRIMARY KEY (id),
            CONSTRAINT uq_profile_tenant_user_key UNIQUE (tenant_id, user_id, profile_key)
        )
    """)
    op.execute("CREATE INDEX ix_user_profiles_user_id ON user_profiles (user_id)")
    op.execute("ALTER TABLE user_profiles ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_isolation ON user_profiles
        USING (
            tenant_id = (current_setting('app.current_tenant_id', true)::text)::uuid
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_profiles CASCADE")
    op.execute("DROP TABLE IF EXISTS facts CASCADE")
    op.execute("DROP TABLE IF EXISTS relationships CASCADE")
    op.execute("DROP TABLE IF EXISTS entities CASCADE")
    op.execute("DROP TABLE IF EXISTS episodes CASCADE")
