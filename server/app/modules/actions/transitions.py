"""How other modules change an action's state, inside their own transaction."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.actions.domain.state_machine import ActionState, ensure_transition
from app.modules.actions.models import Action
from app.modules.approvals import supersede_open_approval
from app.modules.audit import append_event
from app.modules.reconciliation import RequestStatus, close_request, open_request


async def lock_action(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    project_id: uuid.UUID,
    action_id: uuid.UUID,
    skip_locked: bool = False,
) -> Action | None:
    """Read the action and hold its row lock until the transaction ends.

    Take this lock before touching the action's attempts, so that every writer
    uses the same order.
    """
    return await session.scalar(
        select(Action)
        .where(
            Action.tenant_id == tenant_id,
            Action.project_id == project_id,
            Action.id == action_id,
        )
        .with_for_update(skip_locked=skip_locked)
        .execution_options(populate_existing=True)
    )


async def transition_action(
    session: AsyncSession,
    action: Action,
    target: ActionState,
    *,
    event_type: str,
    actor_type: str,
    actor_id: str,
    data: dict[str, Any],
    state_reason: str | None = None,
) -> None:
    """Change the state and append its event. The caller holds the row lock."""
    previous = action.state
    ensure_transition(previous, target)
    action.state = target
    action.version += 1
    action.state_reason = state_reason
    if target in (ActionState.DENIED, ActionState.MANUAL_REVIEW):
        # Nobody may approve, or use an approval of, an action that was stopped.
        await supersede_open_approval(session, action.id)
    if previous == ActionState.EXECUTING and target == ActionState.OUTCOME_UNKNOWN:
        await open_request(
            session,
            tenant_id=action.tenant_id,
            project_id=action.project_id,
            action_id=action.id,
        )
    elif previous == ActionState.RECONCILING and target != ActionState.OUTCOME_UNKNOWN:
        review = target == ActionState.MANUAL_REVIEW
        await close_request(
            session, action.id, RequestStatus.EXHAUSTED if review else RequestStatus.RESOLVED
        )
    await append_event(
        session,
        tenant_id=action.tenant_id,
        project_id=action.project_id,
        action_id=action.id,
        event_type=event_type,
        from_state=previous,
        to_state=target,
        actor_type=actor_type,
        actor_id=actor_id,
        data=data,
    )
