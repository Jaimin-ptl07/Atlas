"""Every query is scoped by the principal's tenant and project. Never commits."""

import uuid
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.actions.domain.state_machine import ActionState
from app.modules.actions.models import Action
from app.shared.auth import Principal
from app.shared.auth.models import Agent


def _scoped(principal: Principal):
    return select(Action).where(
        Action.tenant_id == principal.tenant_id, Action.project_id == principal.project_id
    )


async def find_agent_id(
    session: AsyncSession, principal: Principal, name: str
) -> uuid.UUID | None:
    return await session.scalar(
        select(Agent.id).where(
            Agent.tenant_id == principal.tenant_id,
            Agent.project_id == principal.project_id,
            Agent.name == name,
        )
    )


async def insert_action(
    session: AsyncSession, principal: Principal, values: dict[str, Any]
) -> Action | None:
    """Insert, or return None if the operation key exists.

    Waits for a concurrent insert of the same key to commit or roll back.
    """
    return await session.scalar(
        insert(Action)
        .values(tenant_id=principal.tenant_id, project_id=principal.project_id, **values)
        .on_conflict_do_nothing(constraint="uq_actions_operation_key")
        .returning(Action)
    )


async def get_by_operation_key(
    session: AsyncSession, principal: Principal, operation_key: str
) -> Action | None:
    return await session.scalar(
        _scoped(principal).where(Action.operation_key == operation_key)
    )


async def get_action(
    session: AsyncSession, principal: Principal, action_id: uuid.UUID
) -> Action | None:
    return await session.scalar(_scoped(principal).where(Action.id == action_id))


async def get_actions(
    session: AsyncSession, principal: Principal, action_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, Action]:
    actions = await session.scalars(
        _scoped(principal)
        .where(Action.id.in_(action_ids))
        .execution_options(populate_existing=True)
    )
    return {action.id: action for action in actions}


async def count_actions(
    session: AsyncSession, principal: Principal
) -> Sequence[tuple[ActionState, int, datetime]]:
    """For each state in use: how many actions, and the oldest last change."""
    rows = await session.execute(
        select(Action.state, func.count(), func.min(Action.updated_at))
        .where(
            Action.tenant_id == principal.tenant_id, Action.project_id == principal.project_id
        )
        .group_by(Action.state)
    )
    return [row._tuple() for row in rows]


async def list_actions(
    session: AsyncSession,
    principal: Principal,
    *,
    limit: int,
    states: Collection[ActionState],
    name: str | None,
    search: str | None,
    before: tuple[datetime, uuid.UUID] | None,
) -> Sequence[Action]:
    query = _scoped(principal)
    if states:
        query = query.where(Action.state.in_(states))
    if name is not None:
        query = query.where(Action.name == name)
    if search is not None:
        query = query.where(
            or_(
                Action.operation_key.startswith(search, autoescape=True),
                Action.resource_id.startswith(search, autoescape=True),
            )
        )
    if before is not None:
        query = query.where(tuple_(Action.created_at, Action.id) < before)
    query = query.order_by(Action.created_at.desc(), Action.id.desc()).limit(limit)
    return (await session.scalars(query)).all()
