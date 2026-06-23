"""
Vault models — Note and NoteLink (Second Brain).

ADR-023: notes are a first-class store, separate from Episode. They are bridged
into episodic memory (Episode source_type='note') by the embed_note job so they
enter the existing semantic-retrieval path, but the canonical representation —
with title, backlinks and markdown — lives here.

Retention/RLS: both tables carry tenant_id + RLS (Invariante 6).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from caro.db.base import Base

# Hard limit on note body length (chars). Mirrors the DB CHECK constraint.
# ~5K tokens — well under the embedding model window, and keeps the vault
# section of the system prompt bounded. See docs/second-brain.md.
MAX_NOTE_CONTENT_CHARS = 20_000
MAX_NOTE_TAGS = 50


class NoteSourceType:
    MANUAL = "manual"  # written by the user, or by an AI tool on explicit command
    AI_EXTRACTED = "ai_extracted"  # created autonomously by the AI (future)


class Note(Base):
    """A markdown note in the user's vault."""

    __tablename__ = "notes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Always stored lowercase (case-insensitive wikilink matching).
    title: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    source_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="manual", server_default=text("'manual'")
    )
    archived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    def __repr__(self) -> str:
        return f"<Note id={self.id} title={self.title!r} archived={self.archived}>"


class NoteLink(Base):
    """A directed [[wikilink]] from one note to another (or a dangling link)."""

    __tablename__ = "note_links"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    source_note_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("notes.id", ondelete="CASCADE"), nullable=False
    )
    # NULL when the target note does not exist yet (dangling link).
    target_note_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("notes.id", ondelete="SET NULL"), nullable=True
    )
    # Normalized lowercase text inside [[...]].
    link_text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    def __repr__(self) -> str:
        target = self.target_note_id or "DANGLING"
        return f"<NoteLink {self.source_note_id} --[{self.link_text}]--> {target}>"


# ── Indexes (DDL lives in the migration; declared here for IDE navigation) ─────

_idx_notes_tenant = Index("ix_notes_tenant_id", Note.tenant_id)
_idx_notes_user = Index("ix_notes_user_id", Note.user_id)
_idx_links_source = Index("ix_note_links_source", NoteLink.source_note_id)
_idx_links_target = Index("ix_note_links_target", NoteLink.target_note_id)
_idx_links_text = Index("ix_note_links_link_text", NoteLink.tenant_id, NoteLink.link_text)
