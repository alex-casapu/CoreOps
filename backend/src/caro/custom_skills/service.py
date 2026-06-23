"""
CustomSkillService — CRUD for user-authored skills.

Mirrors the validation the agent's ``skill_save`` tool applies (name
normalization + reserved built-in names) so a skill created from the UI behaves
identically to one the agent saves. Saved skills are picked up by
``get_tool_definitions`` at the start of each turn, so they become available to
the agent automatically — no extra wiring.
"""

from __future__ import annotations

import re
import uuid

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from caro.custom_skills.schemas import SkillCreate, SkillUpdate
from caro.orchestrator.custom_skills import CustomSkill

logger = structlog.get_logger(__name__)

# Tool name exposed to the LLM is skill_{skill_name}; the name must be a valid
# identifier so the function-calling schema is well-formed.
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class SkillValidationError(ValueError):
    """Raised when a skill name is invalid or reserved."""


class SkillConflictError(ValueError):
    """Raised when a skill with the same name already exists for the user."""


class CustomSkillService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    @staticmethod
    def normalize_name(raw: str) -> str:
        return raw.strip().replace(" ", "_").lower()

    @staticmethod
    def _reserved_names() -> set[str]:
        # Imported lazily: tools.py pulls the orchestrator graph which is heavy.
        from caro.orchestrator.tools import BUILTIN_TOOL_DEFINITIONS

        return {d["function"]["name"] for d in BUILTIN_TOOL_DEFINITIONS}

    def _validate_name(self, name: str) -> None:
        if not _NAME_RE.match(name):
            raise SkillValidationError(
                "Il nome deve iniziare con una lettera e contenere solo lettere "
                "minuscole, numeri e underscore."
            )
        if name in self._reserved_names():
            raise SkillValidationError(
                f"Il nome '{name}' è riservato a un tool built-in. Scegline un altro."
            )

    async def list(self, *, user_id: uuid.UUID) -> list[CustomSkill]:
        result = await self._db.execute(
            select(CustomSkill)
            .where(CustomSkill.user_id == user_id)
            .order_by(CustomSkill.skill_name)
        )
        return list(result.scalars().all())

    async def get(self, *, user_id: uuid.UUID, skill_id: uuid.UUID) -> CustomSkill | None:
        result = await self._db.execute(
            select(CustomSkill).where(
                CustomSkill.id == skill_id,
                CustomSkill.user_id == user_id,
            )
        )
        return result.scalar_one_or_none()

    async def create(
        self,
        *,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
        data: SkillCreate,
    ) -> CustomSkill:
        name = self.normalize_name(data.skill_name)
        self._validate_name(name)

        existing = await self._db.execute(
            select(CustomSkill.id).where(
                CustomSkill.user_id == user_id,
                CustomSkill.skill_name == name,
            )
        )
        if existing.scalar_one_or_none() is not None:
            raise SkillConflictError(f"Esiste già uno skill chiamato '{name}'.")

        skill = CustomSkill(
            tenant_id=tenant_id,
            user_id=user_id,
            skill_name=name,
            description=data.description.strip(),
            code=data.code,
            parameters_schema=data.parameters_schema or {},
        )
        self._db.add(skill)
        await self._db.commit()
        await self._db.refresh(skill)
        logger.info("custom_skill.created", skill_id=str(skill.id), name=name)
        return skill

    async def update(
        self,
        *,
        user_id: uuid.UUID,
        skill_id: uuid.UUID,
        data: SkillUpdate,
    ) -> CustomSkill | None:
        skill = await self.get(user_id=user_id, skill_id=skill_id)
        if skill is None:
            return None

        if data.description is not None:
            skill.description = data.description.strip()
        if data.code is not None:
            skill.code = data.code
        if data.parameters_schema is not None:
            skill.parameters_schema = data.parameters_schema

        await self._db.commit()
        await self._db.refresh(skill)
        logger.info("custom_skill.updated", skill_id=str(skill.id))
        return skill

    async def delete(self, *, user_id: uuid.UUID, skill_id: uuid.UUID) -> bool:
        skill = await self.get(user_id=user_id, skill_id=skill_id)
        if skill is None:
            return False
        await self._db.delete(skill)
        await self._db.commit()
        logger.info("custom_skill.deleted", skill_id=str(skill_id))
        return True
