"""
Unit tests for ConversationService.

Uses unittest.mock to simulate the async DB session — no live Postgres required.
Integration tests (marked) verify RLS isolation against a real DB.
"""

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from caro.auth.models import BetterAuthUser
from caro.config import get_settings
from caro.conversation.models import ContentType, MessageRole
from caro.conversation.service import ConversationService
from caro.identity.models import Tenant, User

# ---------------------------------------------------------------------------
# Mock helpers
# ---------------------------------------------------------------------------


def _make_conversation(
    user_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
) -> MagicMock:
    conv = MagicMock()
    conv.id = uuid.uuid4()
    conv.user_id = user_id or uuid.uuid4()
    conv.tenant_id = tenant_id or uuid.uuid4()
    conv.title = None
    conv.deleted_at = None
    return conv


def _make_message(
    conversation_id: uuid.UUID | None = None,
    role: MessageRole = MessageRole.user,
    content: str = "hello",
) -> MagicMock:
    msg = MagicMock()
    msg.id = uuid.uuid4()
    msg.conversation_id = conversation_id or uuid.uuid4()
    msg.role = role
    msg.content = content
    msg.content_type = ContentType.text
    msg.metadata_ = None
    msg.created_at = datetime.now(UTC)
    return msg


# ---------------------------------------------------------------------------
# Unit tests (no DB)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_conversation_returns_conversation() -> None:
    """create_conversation adds a Conversation to the session and commits."""
    db = AsyncMock(spec=AsyncSession)

    # Capture the Conversation added to the session
    added: list[object] = []
    db.add.side_effect = added.append

    # Simulate refresh setting an id
    async def _refresh(obj: object) -> None:
        if hasattr(obj, "id") and obj.id is None:  # type: ignore[union-attr]
            object.__setattr__(obj, "id", uuid.uuid4())

    db.refresh.side_effect = _refresh

    svc = ConversationService(db)
    user_id = uuid.uuid4()
    tenant_id = uuid.uuid4()

    conv = await svc.create_conversation(user_id=user_id, tenant_id=tenant_id)

    assert db.add.called
    assert db.commit.called
    assert conv.user_id == user_id
    assert conv.tenant_id == tenant_id


@pytest.mark.asyncio
async def test_get_conversation_returns_none_when_missing() -> None:
    db = AsyncMock(spec=AsyncSession)
    result_mock = MagicMock()
    result_mock.scalar_one_or_none.return_value = None
    db.execute = AsyncMock(return_value=result_mock)

    svc = ConversationService(db)
    result = await svc.get_conversation(uuid.uuid4())
    assert result is None


@pytest.mark.asyncio
async def test_append_message_sets_title_on_first_user_message() -> None:
    """The conversation title is auto-set from the first user message."""
    db = AsyncMock(spec=AsyncSession)

    conv = _make_conversation()
    conv.title = None

    # execute returns conversation on get_conversation calls
    msg_result = MagicMock()
    msg_result.scalar_one_or_none.return_value = None  # get_recent placeholder
    conv_result = MagicMock()
    conv_result.scalar_one_or_none.return_value = conv

    call_count = 0

    async def _execute(_query: object) -> MagicMock:
        nonlocal call_count
        # First call: append_message itself (Message added via db.add)
        # Second call: get_conversation inside append_message
        call_count += 1
        return conv_result

    db.execute = _execute

    added: list[object] = []
    db.add.side_effect = added.append

    async def _refresh(obj: object) -> None:
        pass

    db.refresh.side_effect = _refresh

    svc = ConversationService(db)
    long_content = "a" * 100  # longer than 60-char title limit
    await svc.append_message(conv.id, MessageRole.user, long_content)

    # Title should be trimmed to 60 chars
    assert conv.title == long_content[:60]


@pytest.mark.asyncio
async def test_list_conversations_empty() -> None:
    db = AsyncMock(spec=AsyncSession)
    result_mock = MagicMock()
    result_mock.scalars.return_value.all.return_value = []
    db.execute = AsyncMock(return_value=result_mock)

    svc = ConversationService(db)
    convs = await svc.list_conversations(uuid.uuid4())
    assert convs == []


# ---------------------------------------------------------------------------
# Integration tests (require live Postgres with RLS)
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async with factory() as session:
        yield session
        await session.rollback()

    await engine.dispose()


async def _seed_user(db: AsyncSession, suffix: str) -> tuple[Tenant, User]:
    """Create a tenant + user for integration tests."""
    tenant = Tenant(name=f"Test Tenant {suffix}")
    db.add(tenant)
    await db.flush()

    ba_user = BetterAuthUser(
        id=str(uuid.uuid4()),
        name=f"User {suffix}",
        email=f"user-{suffix}@test.example",
        email_verified=True,
    )
    db.add(ba_user)
    await db.flush()

    user = User(
        tenant_id=tenant.id,
        auth_user_id=ba_user.id,
        email=f"user-{suffix}@test.example",
        name=f"User {suffix}",
    )
    db.add(user)
    await db.commit()
    return tenant, user


@pytest.mark.asyncio
@pytest.mark.integration
async def test_conversation_rls_isolation(db_session: AsyncSession) -> None:
    """
    User A cannot see User B's conversations via RLS.

    The check runs through an unprivileged probe role: the regular dev user
    (cosai) is superuser AND table owner, and Postgres exempts both from RLS.
    """
    from sqlalchemy import text

    from tests.conftest import make_rls_probe_engine

    tenant_a, _user_a = await _seed_user(db_session, f"conv-a-{uuid.uuid4().hex[:8]}")
    tenant_b, user_b = await _seed_user(db_session, f"conv-b-{uuid.uuid4().hex[:8]}")

    # Create a conversation as User B (privileged session — setup only)
    svc_b = ConversationService(db_session)
    conv_b = await svc_b.create_conversation(user_id=user_b.id, tenant_id=tenant_b.id)

    probe_engine = await make_rls_probe_engine(db_session)
    try:
        probe_factory = async_sessionmaker(bind=probe_engine, expire_on_commit=False)
        async with probe_factory() as probe:
            # Sanity check: in Tenant B context the conversation IS visible
            await probe.execute(
                text("SELECT set_config('app.current_tenant_id', :tid, true)"),
                {"tid": str(tenant_b.id)},
            )
            conv_via_b = await ConversationService(probe).get_conversation(conv_b.id)
            assert conv_via_b is not None, "Probe role cannot see its own tenant's data"
            await probe.rollback()  # end transaction → local tenant context resets

            # Tenant A context — conv_b must be invisible
            await probe.execute(
                text("SELECT set_config('app.current_tenant_id', :tid, true)"),
                {"tid": str(tenant_a.id)},
            )
            conv_via_a = await ConversationService(probe).get_conversation(conv_b.id)
    finally:
        await probe_engine.dispose()

    assert conv_via_a is None, "RLS broken: Tenant A can see Tenant B's conversation"


@pytest.mark.asyncio
@pytest.mark.integration
async def test_append_and_retrieve_messages(db_session: AsyncSession) -> None:
    """Create a conversation, append messages, retrieve them in order."""
    from sqlalchemy import text

    tenant, user = await _seed_user(db_session, f"msg-test-{uuid.uuid4().hex[:8]}")

    await db_session.execute(
        text("SELECT set_config('app.current_tenant_id', :tid, true)"),
        {"tid": str(tenant.id)},
    )

    svc = ConversationService(db_session)
    conv = await svc.create_conversation(user_id=user.id, tenant_id=tenant.id)

    await svc.append_message(conv.id, MessageRole.user, "Hello!")
    await svc.append_message(conv.id, MessageRole.assistant, "Hi there!")

    msgs = await svc.get_recent_messages(conv.id)
    assert len(msgs) == 2
    assert msgs[0].role == MessageRole.user
    assert msgs[1].role == MessageRole.assistant
    assert msgs[0].content == "Hello!"
    assert conv.title == "Hello!"  # auto-set from first user message
