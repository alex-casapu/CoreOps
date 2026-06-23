"""conversation_schema

Revision ID: c3f8a21b9e05  # pragma: allowlist secret
Revises: 9ddf836d6f9e  # pragma: allowlist secret
Create Date: 2026-05-25

"""

from collections.abc import Sequence

from alembic import op

revision: str = "c3f8a21b9e05"  # pragma: allowlist secret
down_revision: str | Sequence[str] | None = "9ddf836d6f9e"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Written as raw SQL to avoid SQLAlchemy's automatic CREATE TYPE emission
    # inside op.create_table(), which does not honour checkfirst and would
    # raise DuplicateObject if the type was already created.

    # ── Enums ──────────────────────────────────────────────────────────────────
    op.execute("CREATE TYPE message_role_enum AS ENUM ('user', 'assistant', 'system')")
    op.execute("CREATE TYPE content_type_enum AS ENUM ('text', 'markdown', 'json')")

    # ── conversations ──────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE conversations (
            id         UUID         NOT NULL DEFAULT gen_random_uuid(),
            tenant_id  UUID         NOT NULL REFERENCES tenants(id)  ON DELETE CASCADE,
            user_id    UUID         NOT NULL REFERENCES users(id)    ON DELETE CASCADE,
            title      VARCHAR(255),
            created_at TIMESTAMPTZ  NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ  NOT NULL DEFAULT now(),
            deleted_at TIMESTAMPTZ,
            PRIMARY KEY (id)
        )
    """)
    op.execute("CREATE INDEX ix_conversations_tenant_id ON conversations (tenant_id)")
    op.execute("CREATE INDEX ix_conversations_user_id   ON conversations (user_id)")

    # ── messages ───────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE messages (
            id              UUID               NOT NULL DEFAULT gen_random_uuid(),
            conversation_id UUID               NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            role            message_role_enum  NOT NULL,
            content         TEXT               NOT NULL,
            content_type    content_type_enum  NOT NULL DEFAULT 'text',
            metadata        JSONB,
            created_at      TIMESTAMPTZ        NOT NULL DEFAULT now(),
            PRIMARY KEY (id)
        )
    """)
    op.execute(
        "CREATE INDEX ix_messages_conversation_created ON messages (conversation_id, created_at)"
    )

    # ── RLS on conversations and messages ──────────────────────────────────────
    op.execute("ALTER TABLE conversations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE messages ENABLE ROW LEVEL SECURITY")

    op.execute("""
        CREATE POLICY tenant_isolation ON conversations
        USING (
            tenant_id = (current_setting('app.current_tenant_id', true)::text)::uuid
        )
    """)

    op.execute("""
        CREATE POLICY tenant_isolation ON messages
        USING (
            conversation_id IN (
                SELECT id FROM conversations
                WHERE tenant_id = (current_setting('app.current_tenant_id', true)::text)::uuid
            )
        )
    """)


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON messages")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON conversations")

    op.execute("DROP INDEX IF EXISTS ix_messages_conversation_created")
    op.execute("DROP TABLE IF EXISTS messages")

    op.execute("DROP INDEX IF EXISTS ix_conversations_user_id")
    op.execute("DROP INDEX IF EXISTS ix_conversations_tenant_id")
    op.execute("DROP TABLE IF EXISTS conversations")

    op.execute("DROP TYPE IF EXISTS content_type_enum")
    op.execute("DROP TYPE IF EXISTS message_role_enum")
