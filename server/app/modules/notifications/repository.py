import uuid

from sqlalchemy import func, insert, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.models import DeliveryStatus, OutboxEvent, Webhook


async def enqueue(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    project_id: uuid.UUID,
    action_event_id: uuid.UUID,
) -> None:
    """Announce an event, in the transaction that recorded it. Never commits."""
    await session.execute(
        insert(OutboxEvent).from_select(
            ["id", "tenant_id", "project_id", "webhook_id", "action_event_id", "status"],
            select(
                func.gen_random_uuid(),
                Webhook.tenant_id,
                Webhook.project_id,
                Webhook.id,
                literal(action_event_id),
                literal(DeliveryStatus.PENDING, OutboxEvent.status.type),
            ).where(
                Webhook.tenant_id == tenant_id,
                Webhook.project_id == project_id,
                Webhook.disabled_at.is_(None),
            ),
            include_defaults=False,
        )
    )
