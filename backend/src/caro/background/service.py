"""
BackgroundGoalService — CRUD and evaluation logic for BackgroundGoal records.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from caro.background.models import BackgroundGoal

logger = structlog.get_logger(__name__)


class BackgroundGoalService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def create(
        self,
        *,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        description: str,
        trigger_type: str,
        trigger_config: dict[str, Any],
        action_type: str,
        action_config: dict[str, Any],
        max_triggers: int = 1,
    ) -> BackgroundGoal:
        goal = BackgroundGoal(
            id=uuid.uuid4(),
            user_id=user_id,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            description=description,
            trigger_type=trigger_type,
            trigger_config=trigger_config,
            action_type=action_type,
            action_config=action_config,
            status="active",
            max_triggers=max_triggers,
        )
        self._db.add(goal)
        await self._db.commit()
        await self._db.refresh(goal)
        logger.info("background_goal.created", goal_id=str(goal.id), user_id=str(user_id))
        return goal

    async def list_active(
        self,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> list[BackgroundGoal]:
        """Return all active goals for a user."""
        result = await self._db.execute(
            select(BackgroundGoal).where(
                BackgroundGoal.user_id == user_id,
                BackgroundGoal.tenant_id == tenant_id,
                BackgroundGoal.status == "active",
            )
        )
        return list(result.scalars().all())

    def evaluate_email_trigger(self, goal: BackgroundGoal, email: dict[str, Any]) -> bool:
        """
        Check whether an email matches the goal's trigger_config.

        trigger_config fields (all optional, case-insensitive substring match):
          from_contains     — match against email["from_"]
          subject_contains  — match against email["subject"]
          body_contains     — match against email["body"] / email["summary"]
        """
        if goal.trigger_type not in ("email_received", "email_reply"):
            return False

        cfg = goal.trigger_config or {}

        from_val = str(email.get("from_", "")).lower()
        subject_val = str(email.get("subject", "")).lower()
        body_val = str(email.get("body", email.get("summary", ""))).lower()

        from_ok = not cfg.get("from_contains") or cfg["from_contains"].lower() in from_val
        subj_ok = not cfg.get("subject_contains") or cfg["subject_contains"].lower() in subject_val
        body_ok = not cfg.get("body_contains") or cfg["body_contains"].lower() in body_val

        return from_ok and subj_ok and body_ok

    async def mark_triggered(self, goal_id: uuid.UUID) -> None:
        """Increment trigger_count; set status=triggered/completed when limit reached."""
        result = await self._db.execute(select(BackgroundGoal).where(BackgroundGoal.id == goal_id))
        goal = result.scalar_one_or_none()
        if goal is None:
            return

        goal.trigger_count = (goal.trigger_count or 0) + 1
        goal.triggered_at = datetime.now(UTC)
        goal.last_checked_at = datetime.now(UTC)

        if goal.max_triggers != -1 and goal.trigger_count >= goal.max_triggers:
            goal.status = "completed"
        else:
            goal.status = "triggered"

        await self._db.commit()
        logger.info(
            "background_goal.triggered",
            goal_id=str(goal_id),
            trigger_count=goal.trigger_count,
            status=goal.status,
        )

    async def cancel(
        self,
        goal_id: uuid.UUID,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> bool:
        """Cancel a goal. Returns True if found and cancelled, False otherwise."""
        result = await self._db.execute(
            select(BackgroundGoal).where(
                BackgroundGoal.id == goal_id,
                BackgroundGoal.user_id == user_id,
                BackgroundGoal.tenant_id == tenant_id,
            )
        )
        goal = result.scalar_one_or_none()
        if goal is None:
            return False

        goal.status = "cancelled"
        await self._db.commit()
        logger.info("background_goal.cancelled", goal_id=str(goal_id))
        return True

    async def update_last_checked(self, goal_id: uuid.UUID) -> None:
        await self._db.execute(
            update(BackgroundGoal)
            .where(BackgroundGoal.id == goal_id)
            .values(last_checked_at=datetime.now(UTC))
        )
        await self._db.commit()
