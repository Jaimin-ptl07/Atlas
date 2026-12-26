"""Receipt and request persistence. Never commits. Writers hold the action's row lock."""

import uuid
from collections.abc import Collection, Sequence
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reconciliation.models import (
    Effect,
    Receipt,
    ReceiptSource,
    ReconciliationRequest,
    RequestStatus,
)
from app.shared.database.clock import database_time

_OPEN = (RequestStatus.PENDING, RequestStatus.RUNNING)

# Most ambiguous calls are visible at the provider within seconds.
FIRST_LOOKUP_AFTER = timedelta(seconds=5)


async def open_request(
    session: AsyncSession, *, tenant_id: uuid.UUID, project_id: uuid.UUID, action_id: uuid.UUID
) -> None:
    """Ask for the outcome of an action that just became unknown."""
    await close_request(session, action_id, RequestStatus.RESOLVED)
    now = await database_time(session)
    session.add(
        ReconciliationRequest(
            tenant_id=tenant_id,
            project_id=project_id,
            action_id=action_id,
            status=RequestStatus.PENDING,
            unknown_since=now,
            next_lookup_at=now + FIRST_LOOKUP_AFTER,
        )
    )
    await session.flush()


async def close_request(
    session: AsyncSession, action_id: uuid.UUID, status: RequestStatus
) -> None:
    await session.execute(
        update(ReconciliationRequest)
        .where(
            ReconciliationRequest.action_id == action_id,
            ReconciliationRequest.status.in_(_OPEN),
        )
        .values(status=status, lease_expires_at=None, closed_at=await database_time(session))
        .execution_options(synchronize_session="fetch")
    )


async def latest_requests(
    session: AsyncSession, action_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, ReconciliationRequest]:
    """The caller has checked that the actions belong to the principal's project."""
    rows = await session.scalars(
        select(ReconciliationRequest)
        .where(ReconciliationRequest.action_id.in_(action_ids))
        .distinct(ReconciliationRequest.action_id)
        .order_by(ReconciliationRequest.action_id, ReconciliationRequest.unknown_since.desc())
        .execution_options(populate_existing=True)
    )
    return {row.action_id: row for row in rows}


async def record_receipt(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    project_id: uuid.UUID,
    action_id: uuid.UUID,
    source: ReceiptSource,
    effect: Effect,
    provider_reference: str | None = None,
    detail: str | None = None,
    attempt_id: uuid.UUID | None = None,
    recorded_by: uuid.UUID | None = None,
) -> None:
    session.add(
        Receipt(
            tenant_id=tenant_id,
            project_id=project_id,
            action_id=action_id,
            source=source,
            effect=effect,
            provider_reference=provider_reference,
            detail=detail,
            attempt_id=attempt_id,
            recorded_by=recorded_by,
        )
    )
    await session.flush()


async def has_proof_of_effect(session: AsyncSession, action_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(Receipt.id)
        .where(Receipt.action_id == action_id, Receipt.effect == Effect.APPLIED)
        .limit(1)
    )
    return found is not None


async def list_receipts(
    session: AsyncSession, *, tenant_id: uuid.UUID, project_id: uuid.UUID, action_id: uuid.UUID
) -> Sequence[Receipt]:
    rows = await session.scalars(
        select(Receipt)
        .where(
            Receipt.tenant_id == tenant_id,
            Receipt.project_id == project_id,
            Receipt.action_id == action_id,
        )
        .order_by(Receipt.created_at, Receipt.id)
    )
    return rows.all()
