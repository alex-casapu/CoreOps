"""
Identity provisioning service.

Called once per user, immediately after Better Auth creates the ba_users record.
Creates the application Tenant and User records in a single transaction.
"""

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from caro.identity.models import Tenant, User

logger = structlog.get_logger(__name__)


async def provision_user(
    db: AsyncSession,
    *,
    auth_user_id: str,
    email: str,
    name: str,
) -> User:
    """
    Idempotent: if the User already exists (by auth_user_id), return it.
    Otherwise create a new Tenant (Pro plan) + User (owner role) in one transaction.
    """
    # Idempotency check — re-entrant safe for retries
    existing = await db.execute(select(User).where(User.auth_user_id == auth_user_id))
    if user := existing.scalar_one_or_none():
        logger.info("provision_user.already_exists", auth_user_id=auth_user_id)
        return user

    tenant = Tenant(name=f"{name}'s Workspace")
    db.add(tenant)
    await db.flush()  # get tenant.id

    user = User(
        tenant_id=tenant.id,
        auth_user_id=auth_user_id,
        email=email,
        name=name,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    logger.info(
        "provision_user.created",
        auth_user_id=auth_user_id,
        tenant_id=str(tenant.id),
        user_id=str(user.id),
    )
    return user
