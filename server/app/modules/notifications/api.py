import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit import ActionEvent
from app.modules.notifications.models import DeliveryStatus, OutboxEvent
from app.shared.auth import OperatorDep, PrincipalDep
from app.shared.database.session import get_db
from app.shared.errors import ApiError
from app.shared.pagination import decode_cursor, encode_cursor

router = APIRouter(prefix="/deliveries", tags=["Deliveries"])

SessionDep = Annotated[AsyncSession, Depends(get_db)]


class DeliveryResponse(BaseModel):
    id: uuid.UUID
    webhook_id: uuid.UUID
    action_id: uuid.UUID
    event_id: uuid.UUID
    event_type: str
    status: DeliveryStatus
    tries: int
    next_try_at: datetime | None
    last_error: str | None
    created_at: datetime
    delivered_at: datetime | None


class DeliveryPage(BaseModel):
    items: list[DeliveryResponse]
    next_cursor: str | None


@router.get("")
async def list_deliveries(
    principal: PrincipalDep,
    session: SessionDep,
    status: DeliveryStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> DeliveryPage:
    query = (
        select(OutboxEvent, ActionEvent)
        .join(ActionEvent, ActionEvent.id == OutboxEvent.action_event_id)
        .where(
            OutboxEvent.tenant_id == principal.tenant_id,
            OutboxEvent.project_id == principal.project_id,
        )
    )
    if status is not None:
        query = query.where(OutboxEvent.status == status)
    if before := decode_cursor(cursor):
        query = query.where(tuple_(OutboxEvent.created_at, OutboxEvent.id) < before)
    query = query.order_by(OutboxEvent.created_at.desc(), OutboxEvent.id.desc())
    rows = (await session.execute(query.limit(limit + 1))).all()
    page = rows[:limit]
    return DeliveryPage(
        items=[
            DeliveryResponse(
                id=item.id,
                webhook_id=item.webhook_id,
                action_id=event.action_id,
                event_id=event.id,
                event_type=event.event_type,
                status=item.status,
                tries=item.tries,
                next_try_at=item.next_try_at if item.status == DeliveryStatus.PENDING else None,
                last_error=item.last_error,
                created_at=item.created_at,
                delivered_at=item.delivered_at,
            )
            for item, event in page
        ],
        next_cursor=(
            encode_cursor((page[-1][0].created_at, page[-1][0].id)) if len(rows) > limit else None
        ),
    )


@router.post("/{delivery_id}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_delivery(
    delivery_id: uuid.UUID, principal: OperatorDep, session: SessionDep
) -> None:
    """Send a failed event again. This repeats the message, never the action."""
    found = await session.scalar(
        update(OutboxEvent)
        .where(
            OutboxEvent.id == delivery_id,
            OutboxEvent.tenant_id == principal.tenant_id,
            OutboxEvent.project_id == principal.project_id,
            OutboxEvent.status == DeliveryStatus.FAILED,
        )
        .values(status=DeliveryStatus.PENDING, tries=0, next_try_at=func.clock_timestamp())
        .returning(OutboxEvent.id)
        .execution_options(synchronize_session=False)
    )
    if found is None:
        raise ApiError(404, "NOT_FOUND", "No such failed delivery.")
    await session.commit()
