"""
Row-Level Security helpers (Invariante 6).

Every tenant-scoped table has RLS enabled via Postgres policy.
The policy reads the session-local variable `app.current_tenant_id`.
This variable MUST be set at the beginning of every authenticated request.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# Tables that have RLS policies applied (updated as new tables are added)
RLS_TABLES: list[str] = [
    "users",
    "connectors",
    "notes",
    "note_links",
]


async def set_tenant_context(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    """
    Set the Postgres session-local variable used by RLS policies.
    Must be called at the start of every authenticated DB transaction.
    """
    await session.execute(
        text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
        {"tenant_id": str(tenant_id)},
    )


async def clear_tenant_context(session: AsyncSession) -> None:
    """Reset tenant context (called on request cleanup if needed)."""
    await session.execute(
        text("SELECT set_config('app.current_tenant_id', '', true)"),
    )
