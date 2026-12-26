"""Turn expired leases into OUTCOME_UNKNOWN. Run by the control plane worker."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.actions import ActionState, lock_action, transition_action
from app.modules.attempts import repository
from app.modules.attempts.models import ActionAttempt, AttemptStatus

logger = logging.getLogger(__name__)

BATCH = 100


async def expire_leases(sessions: async_sessionmaker[AsyncSession]) -> int:
    """Process one batch and return how many leases expired.

    Never frees the action for another worker: the attempt may already have
    called the provider (ADR-0013). Several workers can run this together.
    """
    async with sessions() as session:
        candidates = await repository.find_expired(session, BATCH)
    expired = 0
    for candidate in candidates:
        try:
            async with sessions() as session, session.begin():
                expired += await _expire(session, candidate)
        except Exception as exc:  # noqa: BLE001 - one bad row must not stop the rest
            logger.error("Could not expire attempt %s: %s", candidate.id, type(exc).__name__)
    return expired


async def _expire(session: AsyncSession, candidate: ActionAttempt) -> bool:
    action = await lock_action(
        session,
        tenant_id=candidate.tenant_id,
        project_id=candidate.project_id,
        action_id=candidate.action_id,
        skip_locked=True,
    )
    if action is None:
        return False
    # A report or heartbeat may have arrived since the search.
    attempt = await repository.get_if_expired(session, candidate.id)
    if attempt is None:
        return False
    attempt.status = AttemptStatus.EXPIRED
    await transition_action(
        session,
        action,
        ActionState.OUTCOME_UNKNOWN,
        event_type="attempt.lease_expired",
        actor_type="system",
        actor_id="worker",
        data={"attempt_id": str(attempt.id), "attempt_number": attempt.number},
    )
    return True
