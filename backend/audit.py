"""General system activity-log helper.

Callers add an :class:`ActivityLog` row via ``record_activity`` and persist it
as part of their existing transaction (no commit is performed here).
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from .models import ActivityLog

# Scope used when an action has no company behind it. Only a Super Admin can
# produce such a row (it belongs to no tenant, `ARCHITECTURE.md` §6a-9). The
# column stays NOT NULL, so the scope is written explicitly rather than left
# blank: the Audit Log shows this instead of a company name.
PLATFORM_SCOPE = "platform"


def record_activity(
    db: AsyncSession,
    *,
    organization_id: Optional[str],
    action: str,
    actor: Any = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[Any] = None,
    detail: Optional[str] = None,
) -> None:
    """Queue an activity-log row for the given actor and action.

    ``organization_id`` falls back to :data:`PLATFORM_SCOPE` when the actor has no
    tenant, so no call site can write a NULL scope into the NOT NULL column.
    """
    db.add(
        ActivityLog(
            organization_id=organization_id or PLATFORM_SCOPE,
            actor_id=getattr(actor, "id", None),
            actor_name=getattr(actor, "full_name", None),
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            detail=detail,
        )
    )


__all__ = ["PLATFORM_SCOPE", "record_activity"]
