"""
Tests for multi-tenancy isolation (Invariante 6 — RLS).

These tests require a live Postgres instance with RLS enabled.
In CI: Postgres service container is used.
Locally: requires `make db-up && make db-migrate`.
"""

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from caro.auth.models import BetterAuthSession, BetterAuthUser
from caro.config import get_settings
from caro.identity.models import Tenant, User

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Raw DB session bypassing RLS (superuser context for test setup)."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async with factory() as session:
        yield session
        await session.rollback()

    await engine.dispose()


async def _create_tenant_and_user(
    db: AsyncSession,
    email: str,
    name: str,
) -> tuple[Tenant, User, BetterAuthUser, BetterAuthSession]:
    """Helper: create a full tenant + user + Better Auth records."""
    tenant = Tenant(name=f"Tenant for {name}")
    db.add(tenant)
    await db.flush()

    ba_user = BetterAuthUser(
        id=str(uuid.uuid4()),
        name=name,
        email=email,
        email_verified=True,
    )
    db.add(ba_user)
    await db.flush()

    user = User(
        tenant_id=tenant.id,
        auth_user_id=ba_user.id,
        email=email,
        name=name,
    )
    db.add(user)
    await db.flush()

    session_token = str(uuid.uuid4())
    ba_session = BetterAuthSession(
        id=str(uuid.uuid4()),
        user_id=ba_user.id,
        token=session_token,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(ba_session)
    await db.commit()

    return tenant, user, ba_user, ba_session


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.integration  # skipped in unit-only runs
async def test_tenant_rls_isolation(db_session: AsyncSession) -> None:
    """
    Invariante 6 acceptance test.

    User from Tenant A MUST NOT see users from Tenant B via RLS policy.

    The check runs through an unprivileged probe role: the regular dev user
    (cosai) is superuser AND table owner, and Postgres exempts both from RLS.
    """
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from tests.conftest import make_rls_probe_engine

    # Setup: two separate tenants + users (created with the privileged session)
    tenant_a, user_a, _, _session_a = await _create_tenant_and_user(
        db_session, f"alice-{uuid.uuid4().hex[:8]}@tenant-a.test", "Alice"
    )
    _tenant_b, user_b, _, _session_b = await _create_tenant_and_user(
        db_session, f"bob-{uuid.uuid4().hex[:8]}@tenant-b.test", "Bob"
    )

    probe_engine = await make_rls_probe_engine(db_session)
    try:
        probe_factory = async_sessionmaker(bind=probe_engine, expire_on_commit=False)
        async with probe_factory() as probe:
            # Set RLS context as Tenant A
            await probe.execute(
                text("SELECT set_config('app.current_tenant_id', :tid, true)"),
                {"tid": str(tenant_a.id)},
            )

            # Query users — should only see Tenant A's user
            result = await probe.execute(select(User).where(User.deleted_at.is_(None)))
            visible_ids = {str(u.id) for u in result.scalars().all()}
    finally:
        await probe_engine.dispose()

    assert str(user_a.id) in visible_ids, "User A should be visible in Tenant A context"
    assert str(user_b.id) not in visible_ids, (
        "User B MUST NOT be visible in Tenant A context — RLS isolation broken!"
    )


@pytest.mark.asyncio
async def test_health_endpoint_accessible_without_auth(client: AsyncClient) -> None:
    """Health endpoint is public."""
    response = await client.get("/health")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_me_endpoint_requires_auth(client: AsyncClient) -> None:
    """GET /api/me must return 401 without a valid session token."""
    response = await client.get("/api/me")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_me_endpoint_rejects_invalid_token(client: AsyncClient) -> None:
    """GET /api/me must return 401 for an invalid/expired token."""
    response = await client.get(
        "/api/me",
        headers={"Authorization": "Bearer totally-invalid-token-12345"},
    )
    assert response.status_code == 401
