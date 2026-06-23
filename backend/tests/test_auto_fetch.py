"""
Tests for F4 — Proactive Auto-fetch (ADR-018).
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from caro.jobs.auto_fetch import _fetch_email, _fetch_slack

# ── episode_exists_by_source_id ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_episode_exists_returns_true_when_found() -> None:
    from caro.memory.service import MemoryService

    db = MagicMock()
    source_id = uuid.uuid4()
    user_id = uuid.uuid4()

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = uuid.uuid4()  # found
    db.execute = AsyncMock(return_value=mock_result)

    svc = MemoryService(db)
    assert await svc.episode_exists_by_source_id(source_id=source_id, user_id=user_id) is True


@pytest.mark.asyncio
async def test_episode_exists_returns_false_when_not_found() -> None:
    from caro.memory.service import MemoryService

    db = MagicMock()
    source_id = uuid.uuid4()
    user_id = uuid.uuid4()

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None  # not found
    db.execute = AsyncMock(return_value=mock_result)

    svc = MemoryService(db)
    assert await svc.episode_exists_by_source_id(source_id=source_id, user_id=user_id) is False


# ── source_id derivation (deduplication key) ──────────────────────────────────


def test_email_source_id_is_deterministic() -> None:
    email_id = "1234567890abcdef"
    sid1 = uuid.uuid5(uuid.NAMESPACE_URL, f"email:{email_id}")
    sid2 = uuid.uuid5(uuid.NAMESPACE_URL, f"email:{email_id}")
    assert sid1 == sid2


def test_slack_source_id_is_deterministic() -> None:
    channel = "C12345"
    ts = "1716000000.000100"
    sid1 = uuid.uuid5(uuid.NAMESPACE_URL, f"slack:{channel}:{ts}")
    sid2 = uuid.uuid5(uuid.NAMESPACE_URL, f"slack:{channel}:{ts}")
    assert sid1 == sid2


def test_email_and_slack_source_ids_differ() -> None:
    sid_email = uuid.uuid5(uuid.NAMESPACE_URL, "email:abc123")
    sid_slack = uuid.uuid5(uuid.NAMESPACE_URL, "slack:abc123:ts")
    assert sid_email != sid_slack


# ── _fetch_email deduplication ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_email_fetch_skips_duplicates() -> None:
    user_id = uuid.uuid4()
    tenant_id = uuid.uuid4()

    email = MagicMock()
    email.email_id = "dup-id"
    email.from_ = "sender@example.com"
    email.subject = "Test"
    email.summary = "Summary"
    email.priority = "normal"

    runner = MagicMock()
    user_ctx = MagicMock()
    privacy_router = MagicMock()
    privacy_router.embed = AsyncMock(return_value=[0.1, 0.2])
    db = MagicMock()

    mem_svc = MagicMock()
    mem_svc.episode_exists_by_source_id = AsyncMock(return_value=True)  # already exists
    mem_svc.store_episode = AsyncMock()

    with patch(
        "caro.skills.email_triage.email_triage_skill", new=AsyncMock(return_value=[email])
    ):
        await _fetch_email(
            runner=runner,
            user_ctx=user_ctx,
            privacy_router=privacy_router,
            mem_svc=mem_svc,
            user_id=user_id,
            tenant_id=tenant_id,
            db=db,
        )

    # store_episode should NOT have been called
    mem_svc.store_episode.assert_not_called()


@pytest.mark.asyncio
async def test_email_fetch_stores_new_episode() -> None:
    user_id = uuid.uuid4()
    tenant_id = uuid.uuid4()

    email = MagicMock()
    email.email_id = "new-id"
    email.from_ = "sender@example.com"
    email.subject = "New Email"
    email.summary = "Some summary"
    email.priority = "high"

    runner = MagicMock()
    user_ctx = MagicMock()
    privacy_router = MagicMock()
    privacy_router.embed = AsyncMock(return_value=[0.3])
    db = MagicMock()

    mem_svc = MagicMock()
    mem_svc.episode_exists_by_source_id = AsyncMock(return_value=False)  # new item
    stored_episode = MagicMock()
    mem_svc.store_episode = AsyncMock(return_value=stored_episode)

    with patch(
        "caro.skills.email_triage.email_triage_skill", new=AsyncMock(return_value=[email])
    ):
        await _fetch_email(
            runner=runner,
            user_ctx=user_ctx,
            privacy_router=privacy_router,
            mem_svc=mem_svc,
            user_id=user_id,
            tenant_id=tenant_id,
            db=db,
        )

    mem_svc.store_episode.assert_called_once()
    call_kwargs = mem_svc.store_episode.call_args.kwargs
    assert call_kwargs["source_type"] == "auto_fetch"
    assert call_kwargs["importance_score"] == 0.3
    assert "New Email" in call_kwargs["text"]


# ── _fetch_slack deduplication ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_slack_fetch_skips_duplicates() -> None:
    user_id = uuid.uuid4()
    tenant_id = uuid.uuid4()

    msg = {"channel_id": "C123", "ts": "1716000000.001", "user": "U1", "text": "Hello"}

    runner = MagicMock()
    runner.execute = AsyncMock(return_value=[msg])
    user_ctx = MagicMock()
    db = MagicMock()

    mem_svc = MagicMock()
    mem_svc.episode_exists_by_source_id = AsyncMock(return_value=True)  # already exists
    mem_svc.store_episode = AsyncMock()

    await _fetch_slack(
        runner=runner,
        user_ctx=user_ctx,
        mem_svc=mem_svc,
        user_id=user_id,
        tenant_id=tenant_id,
        db=db,
    )

    mem_svc.store_episode.assert_not_called()


@pytest.mark.asyncio
async def test_slack_fetch_stores_new_message() -> None:
    user_id = uuid.uuid4()
    tenant_id = uuid.uuid4()

    msg = {"channel_id": "C456", "ts": "1716000000.002", "user": "U2", "text": "New message"}

    runner = MagicMock()
    runner.execute = AsyncMock(return_value=[msg])
    user_ctx = MagicMock()
    db = MagicMock()

    mem_svc = MagicMock()
    mem_svc.episode_exists_by_source_id = AsyncMock(return_value=False)
    mem_svc.store_episode = AsyncMock()

    await _fetch_slack(
        runner=runner,
        user_ctx=user_ctx,
        mem_svc=mem_svc,
        user_id=user_id,
        tenant_id=tenant_id,
        db=db,
    )

    mem_svc.store_episode.assert_called_once()
    call_kwargs = mem_svc.store_episode.call_args.kwargs
    assert call_kwargs["source_type"] == "auto_fetch"
    assert call_kwargs["importance_score"] == 0.3
    assert "New message" in call_kwargs["text"]


@pytest.mark.asyncio
async def test_slack_fetch_skips_empty_text() -> None:
    user_id = uuid.uuid4()
    tenant_id = uuid.uuid4()

    msg = {"channel_id": "C789", "ts": "1716000000.003", "user": "U3", "text": "  "}

    runner = MagicMock()
    runner.execute = AsyncMock(return_value=[msg])
    user_ctx = MagicMock()
    db = MagicMock()

    mem_svc = MagicMock()
    mem_svc.episode_exists_by_source_id = AsyncMock(return_value=False)
    mem_svc.store_episode = AsyncMock()

    await _fetch_slack(
        runner=runner,
        user_ctx=user_ctx,
        mem_svc=mem_svc,
        user_id=user_id,
        tenant_id=tenant_id,
        db=db,
    )

    mem_svc.store_episode.assert_not_called()
