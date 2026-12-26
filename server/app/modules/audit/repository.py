import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.models import ActionEvent
from app.modules.notifications import enqueue


async def append_event(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    project_id: uuid.UUID,
    action_id: uuid.UUID,
    event_type: str,
    actor_type: str,
    actor_id: str,
    from_state: str | None = None,
    to_state: str | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    """Add the next event of an action, and its deliveries, to the caller's transaction.

    The caller must hold the action's row lock, or have just inserted the row.
    """
    last = await session.scalar(
        select(func.max(ActionEvent.sequence)).where(ActionEvent.action_id == action_id)
    )
    event = ActionEvent(
        tenant_id=tenant_id,
        project_id=project_id,
        action_id=action_id,
        sequence=(last or 0) + 1,
        event_type=event_type,
        from_state=from_state,
        to_state=to_state,
        actor_type=actor_type,
        actor_id=actor_id,
        data=data or {},
    )
    session.add(event)
    await session.flush()
    await enqueue(
        session, tenant_id=tenant_id, project_id=project_id, action_event_id=event.id
    )


async def list_events(
    session: AsyncSession, *, tenant_id: uuid.UUID, project_id: uuid.UUID, action_id: uuid.UUID
) -> Sequence[ActionEvent]:
    result = await session.scalars(
        select(ActionEvent)
        .where(
            ActionEvent.tenant_id == tenant_id,
            ActionEvent.project_id == project_id,
            ActionEvent.action_id == action_id,
        )
        .order_by(ActionEvent.sequence)
    )
    return result.all()
