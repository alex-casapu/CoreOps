from typing import Any

from fastapi import APIRouter

from caro.auth.dependencies import CurrentUser

router = APIRouter(prefix="/api", tags=["auth"])


@router.get("/me")
async def get_me(current_user: CurrentUser) -> dict[str, Any]:
    """Return the authenticated user's profile."""
    return {
        "id": str(current_user.id),
        "email": current_user.email,
        "name": current_user.name,
        "tenant_id": str(current_user.tenant_id),
        "role": current_user.role.value,
    }
