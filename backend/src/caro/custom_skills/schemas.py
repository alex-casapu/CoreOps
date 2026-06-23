"""Pydantic schemas for the user-facing custom-skills REST API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SkillCreate(BaseModel):
    """Payload to create a custom skill from the UI."""

    skill_name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1)
    code: str = Field(min_length=1)
    parameters_schema: dict[str, Any] = Field(default_factory=dict)


class SkillUpdate(BaseModel):
    """Partial update — only the provided fields are changed."""

    description: str | None = Field(default=None, min_length=1)
    code: str | None = Field(default=None, min_length=1)
    parameters_schema: dict[str, Any] | None = None


class SkillOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    skill_name: str
    description: str
    code: str
    parameters_schema: dict[str, Any]
    execution_count: int
    last_executed_at: datetime | None
    created_at: datetime
    updated_at: datetime
