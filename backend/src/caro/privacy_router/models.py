"""
LLMCallLog — audit record for every LLM call routed through the Privacy Router.

Retention: aggregated/anonymised after 90 days per ADR-002.
No RLS: internal audit data, never exposed directly to tenants via API.
"""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Numeric, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from caro.db.base import Base


class LLMCallLog(Base):
    __tablename__ = "llm_call_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    tier: Mapped[str] = mapped_column(String(50), nullable=False)
    tokens_in: Mapped[int] = mapped_column(nullable=False, default=0)
    tokens_out: Mapped[int] = mapped_column(nullable=False, default=0)
    cost_usd_estimate: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), nullable=False, default=Decimal("0")
    )
    latency_ms: Mapped[int] = mapped_column(nullable=False, default=0)
    called_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )

    def __repr__(self) -> str:
        return (
            f"<LLMCallLog id={self.id} model={self.model!r} "
            f"tokens={self.tokens_in}+{self.tokens_out} latency={self.latency_ms}ms>"
        )

    @classmethod
    def estimate_cost(cls, model: str, tokens_in: int, tokens_out: int) -> Decimal:
        """Rough USD cost estimate. Update as pricing changes."""
        pricing: dict[str, tuple[float, float]] = {
            # (input $/token, output $/token)
            "anthropic/claude-haiku-4-5": (0.00000025, 0.00000125),
            "anthropic/claude-sonnet-4-5": (0.000003, 0.000015),
        }
        in_rate, out_rate = pricing.get(model, (0.000001, 0.000005))
        total = tokens_in * in_rate + tokens_out * out_rate
        return Decimal(str(round(total, 6)))
