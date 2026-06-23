"""action gate schema: pending_actions, action_audit_logs, connectors.scopes

Revision ID: a1b2c3d4e5f6
Revises: f2b3c4d5e6f7
Create Date: 2026-05-25

ADR-008: Action Gate prima classe.
Invariante 2: write-external MAI senza approvazione.
"""

from __future__ import annotations

from alembic import op

revision = "a1b2c3d4e5f6"  # pragma: allowlist secret
down_revision = "f2b3c4d5e6f7"  # pragma: allowlist secret
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── pending_actions ───────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE pending_actions (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            conversation_id UUID REFERENCES conversations(id) ON DELETE SET NULL,
            action_type     VARCHAR(100) NOT NULL,
            payload         JSONB NOT NULL DEFAULT '{}',
            assumptions     JSONB NOT NULL DEFAULT '{}',
            provenance      JSONB NOT NULL DEFAULT '{}',
            risk_level      VARCHAR(50) NOT NULL,
            status          VARCHAR(50) NOT NULL DEFAULT 'pending',
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    op.execute("ALTER TABLE pending_actions ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_isolation ON pending_actions
        USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
    """)

    op.execute("CREATE INDEX ix_pending_actions_tenant_id ON pending_actions(tenant_id)")
    op.execute("CREATE INDEX ix_pending_actions_user_status ON pending_actions(user_id, status)")

    # ── action_audit_logs ─────────────────────────────────────────────────────
    # IMPORTANT: pending_action_id FK is SET NULL — log is immutable and survives
    # deletion of the parent PendingAction. NO ON DELETE CASCADE here.
    op.execute("""
        CREATE TABLE action_audit_logs (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            pending_action_id   UUID REFERENCES pending_actions(id) ON DELETE SET NULL,
            tenant_id           UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            event_type          VARCHAR(50) NOT NULL,
            event_data          JSONB NOT NULL DEFAULT '{}',
            occurred_at         TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    op.execute("ALTER TABLE action_audit_logs ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_isolation ON action_audit_logs
        USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
    """)

    op.execute("CREATE INDEX ix_audit_logs_pending_action ON action_audit_logs(pending_action_id)")
    op.execute("CREATE INDEX ix_audit_logs_tenant ON action_audit_logs(tenant_id)")

    # ── connectors — add scopes column (table already exists from identity migration) ─
    # The connectors table was created in fa1b2d9ff6ca_identity_tenancy_schema.py.
    # We only add the scopes column and the unique constraint needed by the OAuth flow.
    op.execute("""
        ALTER TABLE connectors
            ADD COLUMN IF NOT EXISTS scopes JSONB NOT NULL DEFAULT '[]'
    """)
    # ADD CONSTRAINT has no IF NOT EXISTS in PostgreSQL — guard with exception block.
    op.execute("""
        DO $$
        BEGIN
            ALTER TABLE connectors
                ADD CONSTRAINT uq_connector_tenant_user_provider
                    UNIQUE (tenant_id, user_id, provider);
        EXCEPTION WHEN duplicate_table THEN NULL;
        END $$
    """)
    # CREATE POLICY has no IF NOT EXISTS in PostgreSQL — guard with exception block.
    op.execute("""
        DO $$
        BEGIN
            CREATE POLICY tenant_isolation ON connectors
            USING (tenant_id = current_setting('app.tenant_id', true)::uuid);
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS action_audit_logs")
    op.execute("DROP TABLE IF EXISTS pending_actions")
    # connectors table is owned by identity migration — only remove what we added
    op.execute("ALTER TABLE connectors DROP COLUMN IF EXISTS scopes")
    op.execute("ALTER TABLE connectors DROP CONSTRAINT IF EXISTS uq_connector_tenant_user_provider")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON connectors")
