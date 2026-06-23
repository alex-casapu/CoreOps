"""
Shared pytest fixtures for Caro backend tests.

The default `client` fixture overrides the DB dependency with a no-op mock so
that endpoint unit tests run without a live Postgres instance.  Integration
tests that need a real DB should use their own session fixture and are skipped
unless the `integration` mark is active (requires `make db-up`).
"""

from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from caro.db.session import get_db_session
from caro.main import app

# ── RLS probe role (integration tests) ─────────────────────────────────────────
#
# Postgres superusers and table owners BYPASS row-level security, and the dev
# database user (cosai) is both.  RLS policies can therefore only be verified
# through a dedicated unprivileged role: the tests below create it once and
# open a second connection with it to probe tenant isolation.

RLS_PROBE_USER = "rls_probe"
RLS_PROBE_PASSWORD = "rls_probe_test_pw"  # pragma: allowlist secret


async def make_rls_probe_engine(privileged_session: AsyncSession) -> AsyncEngine:
    """Create (idempotently) the unprivileged probe role and return an engine for it."""
    await privileged_session.execute(
        text(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{RLS_PROBE_USER}') THEN
                    CREATE ROLE {RLS_PROBE_USER} LOGIN PASSWORD '{RLS_PROBE_PASSWORD}'
                        NOSUPERUSER NOBYPASSRLS;
                END IF;
            END $$;
            """
        )
    )
    await privileged_session.execute(text(f"GRANT USAGE ON SCHEMA public TO {RLS_PROBE_USER}"))
    await privileged_session.execute(
        text(f"GRANT SELECT ON users, conversations TO {RLS_PROBE_USER}")
    )
    await privileged_session.commit()

    from caro.config import get_settings

    url = make_url(get_settings().database_url).set(
        username=RLS_PROBE_USER, password=RLS_PROBE_PASSWORD
    )
    return create_async_engine(url, pool_pre_ping=True)


def _make_empty_db_session() -> AsyncMock:
    """Return a mock AsyncSession that always returns no rows."""
    mock_result: MagicMock = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_result.scalars.return_value.all.return_value = []

    mock_db: AsyncMock = AsyncMock()
    mock_db.execute = AsyncMock(return_value=mock_result)
    return mock_db


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, Any]:
    """
    Test client with mocked DB session (no Postgres required).

    The dependency override ensures that any SELECT against ba_sessions
    returns None, triggering the 401 path for invalid/missing tokens.
    """

    async def _override_db() -> AsyncGenerator[AsyncMock, None]:
        yield _make_empty_db_session()

    app.dependency_overrides[get_db_session] = _override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()
