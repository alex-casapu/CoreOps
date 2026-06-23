"""
Memory Service models — Episode, Entity, Relationship, Fact, UserProfile.

ADR-009: pgvector, no external graph engine.
ADR-010: provenance differenziata — ogni fatto traccia la sua fonte.
Invariante 3: confidence_signal è sempre un oggetto JSON, mai un numero.

Retention/RLS: tutte le tabelle hanno tenant_id + RLS abilitato.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, ClassVar

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from caro.db.base import Base

_EMBEDDING_DIM = 1536  # openai/text-embedding-3-small


# ── Enums (raw strings — avoid SQLAlchemy enum DDL issues) ────────────────────


class SourceType:
    CONVERSATION = "conversation"
    EMAIL = "email"
    DOCUMENT = "document"


class EntityType:
    PERSON = "person"
    COMPANY = "company"
    PROJECT = "project"
    TOPIC = "topic"


class PrefClass:
    STYLE = "style"
    IDENTITY = "identity"
    TOOLING = "tooling"
    VETO = "veto"
    GOAL = "goal"
    CHANNEL = "channel"

    ALL = frozenset({"style", "identity", "tooling", "veto", "goal", "channel"})


class PrefSourceType:
    EXPLICIT = "explicit"
    STRUCTURAL = "structural"
    BEHAVIORAL = "behavioral"
    INFERRED = "inferred"

    BASE_SCORES: ClassVar[dict[str, float]] = {
        "explicit": 1.0,
        "structural": 0.9,
        "behavioral": 0.7,
        "inferred": 0.6,
    }

    HALF_LIVES: ClassVar[dict[str, int]] = {
        "identity": 90,
        "style": 30,
        "tooling": 60,
        "goal": 60,
        "veto": 60,
        "channel": 7,
    }


# ── Models ────────────────────────────────────────────────────────────────────


class Episode(Base):
    """
    A snippet of content (conversation turn, email excerpt, …) stored with
    its embedding for semantic retrieval.
    """

    __tablename__ = "episodes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_embedding: Mapped[Any] = mapped_column(Vector(_EMBEDDING_DIM), nullable=True)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False, default="conversation")
    source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    metadata_: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)
    importance_score: Mapped[float] = mapped_column(
        nullable=False,
        default=0.5,
        server_default=text("0.5"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    def __repr__(self) -> str:
        return f"<Episode id={self.id} source={self.source_type} chars={len(self.content_text)}>"


class Entity(Base):
    """A named entity (person, company, project, topic) known to the system."""

    __tablename__ = "entities"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", "entity_type", name="uq_entity_tenant_name_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    properties: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    facts: Mapped[list[Fact]] = relationship("Fact", back_populates="entity", lazy="select")

    def __repr__(self) -> str:
        return f"<Entity id={self.id} name={self.name!r} type={self.entity_type}>"


class Relationship(Base):
    """A directed relationship between two entities."""

    __tablename__ = "relationships"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    source_entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    target_entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    rel_type: Mapped[str] = mapped_column(String(100), nullable=False)
    metadata_: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    def __repr__(self) -> str:
        return (
            f"<Relationship {self.source_entity_id} --{self.rel_type}--> {self.target_entity_id}>"
        )


class Fact(Base):
    """
    A specific fact about an entity, with full provenance tracking.

    Immutable once created — corrections create a new Fact and set
    superseded_at + superseded_by on the old one.
    """

    __tablename__ = "facts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    fact_key: Mapped[str] = mapped_column(String(255), nullable=False)
    fact_value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    # Array of {type: str, id: str, excerpt: str}
    source_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("facts.id", ondelete="SET NULL"),
        nullable=True,
    )

    entity: Mapped[Entity] = relationship("Entity", back_populates="facts")

    def __repr__(self) -> str:
        return f"<Fact id={self.id} key={self.fact_key!r} value={self.fact_value!r}>"


class UserProfile(Base):
    """
    Key-value profile data for a specific user.

    confidence_signal MUST be a JSON object (Invariante 3), never a float.
    Example: {"source": "inferred", "strength": "high", "evidence_count": 3}
    """

    __tablename__ = "user_profiles"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "profile_key", name="uq_profile_tenant_user_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    profile_key: Mapped[str] = mapped_column(String(255), nullable=False)
    profile_value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    # NEVER a number — always a JSON object with qualitative signal
    confidence_signal: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    source_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    def __repr__(self) -> str:
        return (
            f"<UserProfile user={self.user_id} key={self.profile_key!r} "
            f"value={self.profile_value!r}>"
        )


class UserPreference(Base):
    """
    Structured personalization cache entry.

    Preferences are typed (pref_class), stability-scored, and support time
    decay at read-time. pinned entries never decay; forgotten ones are never
    injected into the system prompt.

    ADR-017: Structured Personalization Cache.
    """

    __tablename__ = "user_preferences"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "user_id",
            "pref_class",
            "pref_key",
            name="uq_pref_tenant_user_class_key",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    pref_class: Mapped[str] = mapped_column(String(20), nullable=False)
    pref_key: Mapped[str] = mapped_column(String(255), nullable=False)
    pref_value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    stability_score: Mapped[float] = mapped_column(
        nullable=False, default=0.5, server_default=text("0.5")
    )
    source_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="inferred", server_default=text("'inferred'")
    )
    evidence_count: Mapped[int] = mapped_column(nullable=False, default=1, server_default=text("1"))
    last_confirmed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    pinned: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    forgotten: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    def __repr__(self) -> str:
        return (
            f"<UserPreference user={self.user_id} class={self.pref_class} "
            f"key={self.pref_key!r} stability={self.stability_score:.2f}>"
        )


# ── Indexes (defined here for IDE navigation; DDL is in migrations) ───────────

_idx_episodes_tenant = Index("ix_episodes_tenant_id", Episode.tenant_id)
_idx_episodes_user = Index("ix_episodes_user_id", Episode.user_id)
_idx_entities_tenant = Index("ix_entities_tenant_id", Entity.tenant_id)
_idx_facts_entity = Index("ix_facts_entity_id", Fact.entity_id)
_idx_facts_tenant_key = Index("ix_facts_tenant_key", Fact.tenant_id, Fact.fact_key)
_idx_profiles_user = Index("ix_user_profiles_user_id", UserProfile.user_id)
_idx_prefs_user = Index("ix_user_preferences_user_id", UserPreference.user_id)
_idx_prefs_tenant = Index("ix_user_preferences_tenant_id", UserPreference.tenant_id)
