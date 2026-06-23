"""
Integration test for the vault soft-delete fix (vault/service.py `_get`).

Bug fixed: after DELETE (archive) a note, GET/PATCH still returned it (200)
because `_get` did not filter `archived`. Now `_get` excludes archived notes,
so reads of a deleted note return None → the router answers 404.

Requires a live Postgres (`make db-up`); skipped in unit runs via the
`integration` mark. The dev DB user bypasses RLS, which is fine here: this
verifies the archived filter, not tenant isolation.
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from caro.config import get_settings
from caro.identity.models import PlanTier, Tenant, User, UserRole
from caro.vault.models import Note
from caro.vault.service import NoteService

pytestmark = pytest.mark.integration


@pytest.fixture
async def session():
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with factory() as s:
        yield s
    await engine.dispose()


@pytest.fixture
async def seeded_user(session):
    """Create a throwaway tenant + user; delete them (and their notes) after."""
    tenant = Tenant(id=uuid.uuid4(), name="vault-test", plan_tier=PlanTier.pro)
    user = User(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=f"vault-{uuid.uuid4().hex}@test.local",
        name="vault tester",
        role=UserRole.owner,
    )
    session.add(tenant)
    session.add(user)
    await session.commit()
    try:
        yield user
    finally:
        await session.execute(delete(Note).where(Note.user_id == user.id))
        await session.execute(delete(User).where(User.id == user.id))
        await session.execute(delete(Tenant).where(Tenant.id == tenant.id))
        await session.commit()


@pytest.mark.asyncio
async def test_archived_note_is_not_readable(session, seeded_user) -> None:
    svc = NoteService(session)
    # Isolate from the embedding job queue / episode store.
    svc._schedule_embed = AsyncMock()  # type: ignore[method-assign]
    svc._delete_episode_for_note = AsyncMock()  # type: ignore[method-assign]

    user = seeded_user
    note = await svc.create_note(
        tenant_id=user.tenant_id, user_id=user.id, title="da archiviare", content="x"
    )

    # Visible before archiving.
    assert await svc.get_note(user.tenant_id, note.id) is not None
    assert await svc.get_note_with_links(user.tenant_id, note.id) is not None

    # Archive (soft delete).
    assert await svc.archive_note(tenant_id=user.tenant_id, note_id=note.id) is True

    # Invisible after archiving — this is the regression guard.
    assert await svc.get_note(user.tenant_id, note.id) is None
    assert await svc.get_note_with_links(user.tenant_id, note.id) is None

    # And excluded from the active list.
    active = await svc.list_notes(user_id=user.id)
    assert all(n.id != note.id for n in active)

    # Archiving again is idempotent (already gone → False).
    assert await svc.archive_note(tenant_id=user.tenant_id, note_id=note.id) is False
