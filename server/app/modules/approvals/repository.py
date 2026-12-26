"""Approval persistence. Never commits. Writers hold the action's row lock."""

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.approvals.models import Approval, ApprovalStatus

_OPEN = (ApprovalStatus.PENDING, ApprovalStatus.APPROVED)


async def open_approval(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    project_id: uuid.UUID,
    action_id: uuid.UUID,
    policy_version_id: uuid.UUID,
    input_fingerprint: str,
    policy_reason: str,
    ttl_seconds: int,
    now: datetime,
) -> Approval:
    """Replace any open approval of the action with a new pending one."""
    await supersede_open_approval(session, action_id)
    approval = Approval(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        project_id=project_id,
        action_id=action_id,
        policy_version_id=policy_version_id,
        input_fingerprint=input_fingerprint,
        status=ApprovalStatus.PENDING,
        policy_reason=policy_reason,
        requested_at=now,
        expires_at=now + timedelta(seconds=ttl_seconds),
    )
    session.add(approval)
    await session.flush()
    return approval


async def supersede_open_approval(session: AsyncSession, action_id: uuid.UUID) -> None:
    await session.execute(
        update(Approval)
        .where(Approval.action_id == action_id, Approval.status.in_(_OPEN))
        .values(status=ApprovalStatus.SUPERSEDED)
        .execution_options(synchronize_session="fetch")
    )


async def get_open_approval(session: AsyncSession, action_id: uuid.UUID) -> Approval | None:
    return await session.scalar(
        select(Approval)
        .where(Approval.action_id == action_id, Approval.status.in_(_OPEN))
        .execution_options(populate_existing=True)
    )


async def get_approval(
    session: AsyncSession, tenant_id: uuid.UUID, project_id: uuid.UUID, approval_id: uuid.UUID
) -> Approval | None:
    return await session.scalar(
        select(Approval)
        .where(
            Approval.tenant_id == tenant_id,
            Approval.project_id == project_id,
            Approval.id == approval_id,
        )
        .execution_options(populate_existing=True)
    )


def _awaiting_decision():
    return (
        Approval.status == ApprovalStatus.PENDING,
        Approval.expires_at > func.clock_timestamp(),
    )


async def count_pending_approvals(
    session: AsyncSession, tenant_id: uuid.UUID, project_id: uuid.UUID
) -> int:
    return await session.scalar(
        select(func.count())
        .select_from(Approval)
        .where(
            Approval.tenant_id == tenant_id,
            Approval.project_id == project_id,
            *_awaiting_decision(),
        )
    )


async def list_approvals(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    project_id: uuid.UUID,
    *,
    pending_only: bool,
    action_id: uuid.UUID | None,
    before: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> Sequence[Approval]:
    query = select(Approval).where(
        Approval.tenant_id == tenant_id, Approval.project_id == project_id
    )
    if pending_only:
        query = query.where(*_awaiting_decision())
    if action_id is not None:
        query = query.where(Approval.action_id == action_id)
    if before is not None:
        query = query.where(tuple_(Approval.requested_at, Approval.id) < before)
    query = query.order_by(Approval.requested_at.desc(), Approval.id.desc()).limit(limit)
    return (await session.scalars(query)).all()
