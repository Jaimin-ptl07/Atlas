"""Attempt persistence. Never commits."""

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.attempts.models import ActionAttempt, AttemptStatus, Outcome
from app.shared.auth import Principal


async def database_time(session: AsyncSession) -> datetime:
    """The time now, unlike now(), which is when the transaction started."""
    return (await session.execute(select(func.clock_timestamp()))).scalar_one()


def _scoped(principal: Principal, action_id: uuid.UUID):
    return select(ActionAttempt).where(
        ActionAttempt.tenant_id == principal.tenant_id,
        ActionAttempt.project_id == principal.project_id,
        ActionAttempt.action_id == action_id,
    )


async def get_by_claim_request(
    session: AsyncSession, principal: Principal, action_id: uuid.UUID, claim_request_id: uuid.UUID
) -> ActionAttempt | None:
    return await session.scalar(
        _scoped(principal, action_id).where(ActionAttempt.claim_request_id == claim_request_id)
    )


async def get_attempt(
    session: AsyncSession, principal: Principal, action_id: uuid.UUID, attempt_id: uuid.UUID
) -> ActionAttempt | None:
    return await session.scalar(
        _scoped(principal, action_id)
        .where(ActionAttempt.id == attempt_id)
        .execution_options(populate_existing=True)
    )


async def list_attempts(
    session: AsyncSession, principal: Principal, action_id: uuid.UUID
) -> Sequence[ActionAttempt]:
    return (
        await session.scalars(_scoped(principal, action_id).order_by(ActionAttempt.number))
    ).all()


async def last_number(session: AsyncSession, action_id: uuid.UUID) -> int:
    last = await session.scalar(
        select(func.max(ActionAttempt.number)).where(ActionAttempt.action_id == action_id)
    )
    return last or 0


async def another_attempt_was_applied(session: AsyncSession, attempt: ActionAttempt) -> bool:
    found = await session.scalar(
        select(ActionAttempt.id)
        .where(
            ActionAttempt.action_id == attempt.action_id,
            ActionAttempt.id != attempt.id,
            ActionAttempt.outcome == Outcome.APPLIED,
        )
        .limit(1)
    )
    return found is not None


async def extend_lease(
    session: AsyncSession, attempt_id: uuid.UUID, duration: timedelta
) -> datetime | None:
    """Extend an active, unexpired lease in one statement; None if it is lost."""
    now = func.clock_timestamp()
    return await session.scalar(
        update(ActionAttempt)
        .where(
            ActionAttempt.id == attempt_id,
            ActionAttempt.status == AttemptStatus.ACTIVE,
            ActionAttempt.lease_expires_at > now,
        )
        .values(heartbeat_at=now, lease_expires_at=now + duration)
        .returning(ActionAttempt.lease_expires_at)
        .execution_options(synchronize_session=False)
    )


async def find_expired(session: AsyncSession, limit: int) -> Sequence[ActionAttempt]:
    """Candidates only: check again under the action's lock before acting."""
    return (
        await session.scalars(
            select(ActionAttempt)
            .where(
                ActionAttempt.status == AttemptStatus.ACTIVE,
                ActionAttempt.lease_expires_at <= func.clock_timestamp(),
            )
            .order_by(ActionAttempt.lease_expires_at)
            .limit(limit)
        )
    ).all()


async def get_if_expired(session: AsyncSession, attempt_id: uuid.UUID) -> ActionAttempt | None:
    """Lock the attempt if its lease has run out, so no heartbeat can revive it."""
    return await session.scalar(
        select(ActionAttempt)
        .where(
            ActionAttempt.id == attempt_id,
            ActionAttempt.status == AttemptStatus.ACTIVE,
            ActionAttempt.lease_expires_at <= func.clock_timestamp(),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
