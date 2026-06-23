"""
FastAPI authentication dependencies.

Verifies Better Auth session tokens by looking them up in the shared
Postgres database (ba_sessions table). Returns the application User.
"""

from datetime import UTC, datetime
from typing import Annotated

import structlog
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from caro.auth.models import BetterAuthSession
from caro.db.rls import set_tenant_context
from caro.db.session import get_db_session
from caro.identity.models import User

logger = structlog.get_logger(__name__)

_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> User:
    """
    FastAPI dependency that:
    1. Extracts the Bearer token from Authorization header
    2. Looks up the session in ba_sessions (Better Auth)
    3. Verifies it's not expired
    4. Loads the application User record
    5. Sets RLS tenant context for the rest of the request
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials

    # Look up the session in Better Auth's sessions table
    session_result = await db.execute(
        select(BetterAuthSession).where(BetterAuthSession.token == token)
    )
    ba_session = session_result.scalar_one_or_none()

    if ba_session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Check expiry
    now = datetime.now(UTC)
    if ba_session.expires_at.replace(tzinfo=UTC) < now:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Load application User linked to this Better Auth user
    user_result = await db.execute(
        select(User).where(
            User.auth_user_id == ba_session.user_id,
            User.deleted_at.is_(None),
        )
    )
    user = user_result.scalar_one_or_none()

    if user is None:
        logger.warning("auth_user_has_no_app_user", auth_user_id=ba_session.user_id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found",
        )

    # Set RLS tenant context for the rest of this request (Invariante 6)
    await set_tenant_context(db, user.tenant_id)

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
