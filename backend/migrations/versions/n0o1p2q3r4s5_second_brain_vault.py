"""second brain vault — notes + note_links

Revision ID: n0o1p2q3r4s5  # pragma: allowlist secret
Revises: m9n0o1p2q3r4  # pragma: allowlist secret
Create Date: 2026-06-13

Adds the Second Brain vault: user-authored markdown notes linked via
[[wikilinks]], plus a note_links edge table for backlinks and the graph view.
Notes are bridged into the episodic memory (Episode source_type='note') by an
async embed_note job, so they enter the existing semantic-retrieval path.

Design ref: docs/second-brain.md (Fase 1).
"""

from __future__ import annotations

from alembic import op

revision = "n0o1p2q3r4s5"  # pragma: allowlist secret
down_revision = "m9n0o1p2q3r4"  # pragma: allowlist secret
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── notes ───────────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE notes (
            id          UUID         NOT NULL DEFAULT gen_random_uuid(),
            tenant_id   UUID         NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            user_id     UUID         NOT NULL REFERENCES users(id)   ON DELETE CASCADE,
            title       TEXT         NOT NULL,
            content     TEXT         NOT NULL DEFAULT '',
            tags        JSONB        NOT NULL DEFAULT '[]',
            source_type TEXT         NOT NULL DEFAULT 'manual',
            archived    BOOLEAN      NOT NULL DEFAULT false,
            created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
            updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
            PRIMARY KEY (id),
            CONSTRAINT notes_content_length CHECK (length(content) <= 20000),
            CONSTRAINT notes_tags_limit CHECK (jsonb_array_length(tags) < 50)
        )
    """)
    op.execute("CREATE INDEX ix_notes_tenant_id ON notes (tenant_id)")
    op.execute("CREATE INDEX ix_notes_user_id ON notes (user_id)")
    # Case-insensitive uniqueness via lowercase normalization in the app layer:
    # title is always stored lowercase, so a plain unique index is enough.
    # Partial on archived = false so an archived note may share a title with a
    # new active one (Obsidian-style: one active name per vault).
    op.execute("""
        CREATE UNIQUE INDEX uq_notes_user_title_active
        ON notes (tenant_id, user_id, title)
        WHERE archived = false
    """)
    # Full-text search index — 'simple' (no stemming) for multilingual vaults.
    op.execute("""
        CREATE INDEX ix_notes_fts
        ON notes
        USING gin (to_tsvector('simple', title || ' ' || content))
    """)
    op.execute("ALTER TABLE notes ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_isolation ON notes
        USING (
            tenant_id = (current_setting('app.current_tenant_id', true)::text)::uuid
        )
    """)

    # ── note_links ──────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE note_links (
            id             UUID        NOT NULL DEFAULT gen_random_uuid(),
            tenant_id      UUID        NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            source_note_id UUID        NOT NULL REFERENCES notes(id)   ON DELETE CASCADE,
            target_note_id UUID        REFERENCES notes(id)            ON DELETE SET NULL,
            link_text      TEXT        NOT NULL,
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (id)
        )
    """)
    op.execute("CREATE INDEX ix_note_links_source ON note_links (source_note_id)")
    op.execute("CREATE INDEX ix_note_links_target ON note_links (target_note_id)")
    # Required for the dangling-link re-resolve query (WHERE link_text = :title).
    op.execute("CREATE INDEX ix_note_links_link_text ON note_links (tenant_id, link_text)")
    op.execute("ALTER TABLE note_links ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_isolation ON note_links
        USING (
            tenant_id = (current_setting('app.current_tenant_id', true)::text)::uuid
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS note_links CASCADE")
    op.execute("DROP TABLE IF EXISTS notes CASCADE")
