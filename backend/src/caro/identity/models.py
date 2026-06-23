import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from caro.db.base import Base


class PlanTier(enum.StrEnum):
    pro = "pro"
    business = "business"
    enterprise = "enterprise"


class UserRole(enum.StrEnum):
    owner = "owner"
    admin = "admin"
    member = "member"


class ConnectorProvider(enum.StrEnum):
    google = "google"  # unified Google connector (Gmail + Calendar + future)
    gmail = "gmail"  # legacy — kept for backward compat with existing rows
    gcal = "gcal"  # legacy — kept for backward compat with existing rows
    outlook = "outlook"
    imap = "imap"
    slack = "slack"
    composio = "composio"


class ConnectorStatus(enum.StrEnum):
    active = "active"
    revoked = "revoked"
    error = "error"


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    name: Mapped[str] = mapped_column(String(255))
    plan_tier: Mapped[PlanTier] = mapped_column(
        Enum(PlanTier, name="plan_tier_enum"),
        default=PlanTier.pro,
        server_default="pro",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    users: Mapped[list["User"]] = relationship("User", back_populates="tenant")
    connectors: Mapped[list["Connector"]] = relationship("Connector", back_populates="tenant")


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Links to Better Auth's user table (same DB, different table)
    auth_user_id: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role_enum"),
        default=UserRole.owner,
        server_default="owner",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="users")
    connectors: Mapped[list["Connector"]] = relationship("Connector", back_populates="user")


class Connector(Base):
    __tablename__ = "connectors"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider: Mapped[ConnectorProvider] = mapped_column(
        Enum(ConnectorProvider, name="connector_provider_enum"),
        nullable=False,
    )
    # OAuth token encrypted with Fernet (key derived from JWT_SECRET)
    oauth_token_encrypted: Mapped[str | None] = mapped_column(nullable=True)
    # OAuth scopes granted (e.g. ["https://www.googleapis.com/auth/gmail.readonly"])
    scopes: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    status: Mapped[ConnectorStatus] = mapped_column(
        Enum(ConnectorStatus, name="connector_status_enum"),
        default=ConnectorStatus.active,
        server_default="active",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="connectors")
    user: Mapped["User"] = relationship("User", back_populates="connectors")
