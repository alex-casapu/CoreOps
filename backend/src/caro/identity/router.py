"""
Internal identity provisioning endpoint.

Called by the Next.js Better Auth databaseHooks.user.create.after hook.
Protected by INTERNAL_API_KEY — never exposed publicly.
"""

from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy.ext.asyncio import AsyncSession

from caro.config import get_settings
from caro.db.session import get_db_session
from caro.identity.service import provision_user

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/internal", tags=["internal"])


class ProvisionRequest(BaseModel):
    auth_user_id: str
    email: EmailStr
    name: str


class ProvisionResponse(BaseModel):
    user_id: str
    tenant_id: str
    role: str


def _require_internal_key(x_internal_key: Annotated[str | None, Header()] = None) -> None:
    """Dependency: validates the X-Internal-Key header against INTERNAL_API_KEY setting."""
    settings = get_settings()
    expected = settings.internal_api_key
    if not expected or x_internal_key != expected:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Internal endpoint — forbidden",
        )


@router.post(
    "/provision-user",
    response_model=ProvisionResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_internal_key)],
    summary="Provision Tenant + User after Better Auth signup",
)
async def provision_user_endpoint(
    body: ProvisionRequest,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> Any:
    user = await provision_user(
        db,
        auth_user_id=body.auth_user_id,
        email=body.email,
        name=body.name,
    )
    return ProvisionResponse(
        user_id=str(user.id),
        tenant_id=str(user.tenant_id),
        role=user.role.value,
    )
