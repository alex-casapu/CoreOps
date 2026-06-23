"""
Custom skills REST API.

Lets the user create, edit, and delete their own reusable Python skills from the
UI — the same skills the agent can author via ``skill_save``. All endpoints are
scoped to the authenticated user (CurrentUser sets RLS tenant context).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from caro.auth.dependencies import CurrentUser
from caro.custom_skills.schemas import SkillCreate, SkillOut, SkillUpdate
from caro.custom_skills.service import (
    CustomSkillService,
    SkillConflictError,
    SkillValidationError,
)
from caro.db.session import get_db_session

router = APIRouter(prefix="/api/skills", tags=["skills"])


def _get_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> CustomSkillService:
    return CustomSkillService(db)


@router.get("", response_model=list[SkillOut])
async def list_skills(
    current_user: CurrentUser,
    svc: Annotated[CustomSkillService, Depends(_get_service)],
) -> Any:
    """List the authenticated user's custom skills."""
    skills = await svc.list(user_id=current_user.id)
    return [SkillOut.model_validate(s) for s in skills]


@router.post("", response_model=SkillOut, status_code=status.HTTP_201_CREATED)
async def create_skill(
    payload: SkillCreate,
    current_user: CurrentUser,
    svc: Annotated[CustomSkillService, Depends(_get_service)],
) -> Any:
    """Create a new custom skill."""
    try:
        skill = await svc.create(
            user_id=current_user.id,
            tenant_id=current_user.tenant_id,
            data=payload,
        )
    except SkillValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except SkillConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return SkillOut.model_validate(skill)


@router.get("/{skill_id}", response_model=SkillOut)
async def get_skill(
    skill_id: uuid.UUID,
    current_user: CurrentUser,
    svc: Annotated[CustomSkillService, Depends(_get_service)],
) -> Any:
    """Get a single custom skill by id."""
    skill = await svc.get(user_id=current_user.id, skill_id=skill_id)
    if skill is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Skill not found")
    return SkillOut.model_validate(skill)


@router.patch("/{skill_id}", response_model=SkillOut)
async def update_skill(
    skill_id: uuid.UUID,
    payload: SkillUpdate,
    current_user: CurrentUser,
    svc: Annotated[CustomSkillService, Depends(_get_service)],
) -> Any:
    """Update an existing custom skill (name is immutable)."""
    skill = await svc.update(user_id=current_user.id, skill_id=skill_id, data=payload)
    if skill is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Skill not found")
    return SkillOut.model_validate(skill)


@router.delete("/{skill_id}", status_code=status.HTTP_200_OK)
async def delete_skill(
    skill_id: uuid.UUID,
    current_user: CurrentUser,
    svc: Annotated[CustomSkillService, Depends(_get_service)],
) -> dict:
    """Delete a custom skill."""
    deleted = await svc.delete(user_id=current_user.id, skill_id=skill_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Skill not found")
    return {"deleted": True}
