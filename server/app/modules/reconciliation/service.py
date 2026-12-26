"""Settle unknown outcomes (docs/architecture/reconciliation.md).

Lookups run in the application's process, which has the provider's credentials
(ADR-0017). Atlas decides when to look, and what an answer proves.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.actions import (
    Action,
    ActionNotFoundError,
    ActionState,
    lock_action,
    transition_action,
)
from app.modules.audit import append_event
from app.modules.reconciliation import repository
from app.modules.reconciliation.models import (
    Effect,
    LookupResult,
    ReceiptSource,
    ReconciliationRequest,
    RequestStatus,
)
from app.shared.auth import Principal
from app.shared.database.clock import database_time

logger = logging.getLogger(__name__)

UNSETTLED = (ActionState.OUTCOME_UNKNOWN, ActionState.RECONCILING, ActionState.MANUAL_REVIEW)

BATCH = 100
_FIRST_BACKOFF = timedelta(seconds=10)
_LONGEST_BACKOFF = timedelta(hours=1)


class LookupNotCurrentError(Exception):
    """The request was settled, or another lookup took over."""


class NotUnsettledError(Exception):
    def __init__(self, state: ActionState) -> None:
        super().__init__(f"Action is {state}")
        self.state = state


@dataclass(frozen=True, slots=True)
class Lookup:
    request_id: uuid.UUID
    number: int
    lease: timedelta
    action: Action


@dataclass(frozen=True, slots=True)
class Answer:
    """What the application's lookup saw. Facts only: Atlas draws the conclusion."""

    result: LookupResult
    provider_reference: str | None = None
    # How long after the call a missing operation proves that it never happened.
    # None if the provider can never prove it.
    absence_proven_after: timedelta | None = None
    reason: str | None = None


def backoff(lookups: int) -> timedelta:
    """10 s, 30 s, 90 s, ... up to an hour."""
    return min(_FIRST_BACKOFF * 3 ** (min(lookups, 10) - 1), _LONGEST_BACKOFF)


async def claim_lookup(
    session: AsyncSession, principal: Principal, action_names: Sequence[str], lease: timedelta
) -> Lookup | None:
    """Give one caller the next due lookup for these action names, if there is one."""
    now = await database_time(session)
    due = (
        ReconciliationRequest.status == RequestStatus.PENDING,
        ReconciliationRequest.next_lookup_at <= now,
    )
    candidates = await session.execute(
        select(ReconciliationRequest.id, ReconciliationRequest.action_id)
        .join(Action, Action.id == ReconciliationRequest.action_id)
        .where(
            ReconciliationRequest.tenant_id == principal.tenant_id,
            ReconciliationRequest.project_id == principal.project_id,
            Action.name.in_(action_names),
            *due,
        )
        .order_by(ReconciliationRequest.next_lookup_at)
        .limit(BATCH)
    )
    for request_id, action_id in candidates.all():
        action = await lock_action(
            session,
            tenant_id=principal.tenant_id,
            project_id=principal.project_id,
            action_id=action_id,
            skip_locked=True,
        )
        if action is None or action.state != ActionState.OUTCOME_UNKNOWN:
            continue
        request = await session.scalar(
            select(ReconciliationRequest)
            .where(ReconciliationRequest.id == request_id, *due)
            .execution_options(populate_existing=True)
        )
        if request is None:  # another caller took it since the search
            continue
        started = await database_time(session)
        request.status = RequestStatus.RUNNING
        request.lookups += 1
        request.lookup_started_at = started
        request.lease_expires_at = started + lease
        await _transition(
            session,
            action,
            ActionState.RECONCILING,
            "reconciliation.lookup_started",
            {"lookup_number": request.lookups, "api_key_id": str(principal.api_key_id)},
        )
        await session.commit()
        return Lookup(request.id, request.lookups, lease, action)
    await session.rollback()
    return None


async def record_answer(
    session: AsyncSession,
    principal: Principal,
    request_id: uuid.UUID,
    number: int,
    answer: Answer,
    *,
    max_lookups: int,
) -> Action:
    """Draw the conclusion from a lookup. Repeating the same answer changes nothing."""
    action_id = await session.scalar(
        select(ReconciliationRequest.action_id).where(
            ReconciliationRequest.id == request_id,
            ReconciliationRequest.tenant_id == principal.tenant_id,
            ReconciliationRequest.project_id == principal.project_id,
        )
    )
    action = action_id and await lock_action(
        session,
        tenant_id=principal.tenant_id,
        project_id=principal.project_id,
        action_id=action_id,
    )
    if not action:
        raise ActionNotFoundError
    request = await session.get_one(ReconciliationRequest, request_id, populate_existing=True)
    if request.lookups != number:
        raise LookupNotCurrentError
    if request.status != RequestStatus.RUNNING:
        if request.last_result != answer.result:
            raise LookupNotCurrentError
        return action
    await _conclude(session, action, request, answer, max_lookups)
    await session.commit()
    return action


async def _conclude(
    session: AsyncSession,
    action: Action,
    request: ReconciliationRequest,
    answer: Answer,
    max_lookups: int,
) -> None:
    assert request.lookup_started_at is not None
    now = await database_time(session)
    number = {"lookup_number": request.lookups}
    request.last_result = answer.result
    request.last_reason = answer.reason

    proven_at = (
        request.unknown_since + answer.absence_proven_after
        if answer.result == LookupResult.NOT_FOUND and answer.absence_proven_after is not None
        else None
    )
    if answer.result == LookupResult.FOUND:
        await _receipt(
            session,
            action,
            Effect.APPLIED,
            provider_reference=answer.provider_reference,
        )
        await _transition(
            session,
            action,
            ActionState.SUCCEEDED,
            "reconciliation.resolved",
            number | {"outcome": "applied", "provider_reference": answer.provider_reference},
        )
        return
    # The start counts, not the answer: the provider was asked at that moment.
    if proven_at is not None and request.lookup_started_at >= proven_at:
        detail = "The provider has no such operation, and would show it by now."
        contradicted = await repository.has_proof_of_effect(session, action.id)
        await _receipt(session, action, Effect.NOT_APPLIED, detail=detail)
        data = number | {"outcome": "not_applied", "reason": detail}
        if contradicted:
            reason = "The provider has no such operation, but an attempt reported it as done."
            await _transition(
                session,
                action,
                ActionState.MANUAL_REVIEW,
                "action.review_required",
                data,
                state_reason=reason,
            )
        else:
            await _transition(
                session, action, ActionState.NOT_APPLIED, "reconciliation.resolved", data
            )
        return

    if answer.result == LookupResult.NOT_FOUND:
        request.last_reason = (
            "Not found, but the provider may not show it yet."
            if proven_at is not None
            else "Not found, which proves nothing at this provider."
        )
    await _retry_or_give_up(session, action, request, now, max_lookups, not_before=proven_at)


async def _retry_or_give_up(
    session: AsyncSession,
    action: Action,
    request: ReconciliationRequest,
    now: datetime,
    max_lookups: int,
    not_before: datetime | None = None,
) -> None:
    data = {"lookup_number": request.lookups, "reason": request.last_reason}
    if request.lookups >= max_lookups:
        await _transition(
            session,
            action,
            ActionState.MANUAL_REVIEW,
            "reconciliation.exhausted",
            data,
            state_reason=f"{request.lookups} lookups did not settle it.",
        )
        return
    request.status = RequestStatus.PENDING
    request.lease_expires_at = None
    request.next_lookup_at = max(now + backoff(request.lookups), not_before or now)
    await _transition(
        session, action, ActionState.OUTCOME_UNKNOWN, "reconciliation.inconclusive", data
    )


async def expire_lookups(sessions: async_sessionmaker[AsyncSession], max_lookups: int) -> int:
    """Take back lookups whose caller stopped responding. Run by the worker."""
    async with sessions() as session:
        now = await database_time(session)
        expired = (
            ReconciliationRequest.status == RequestStatus.RUNNING,
            ReconciliationRequest.lease_expires_at <= now,
        )
        candidates = (
            await session.scalars(select(ReconciliationRequest).where(*expired).limit(BATCH))
        ).all()
    done = 0
    for candidate in candidates:
        try:
            async with sessions() as session, session.begin():
                action = await lock_action(
                    session,
                    tenant_id=candidate.tenant_id,
                    project_id=candidate.project_id,
                    action_id=candidate.action_id,
                    skip_locked=True,
                )
                request = action and await session.scalar(
                    select(ReconciliationRequest).where(
                        ReconciliationRequest.id == candidate.id, *expired
                    )
                )
                if not action or not request:
                    continue
                request.last_result = LookupResult.FAILED
                request.last_reason = "The lookup stopped responding."
                await _retry_or_give_up(session, action, request, now, max_lookups)
                done += 1
        except Exception as exc:  # noqa: BLE001 - one bad row must not stop the rest
            logger.error("Could not expire lookup %s: %s", candidate.id, type(exc).__name__)
    return done


async def resolve_manually(
    session: AsyncSession,
    principal: Principal,
    action_id: uuid.UUID,
    *,
    effect: Effect,
    reason: str,
    evidence: str,
) -> Action:
    """An operator decides what happened. The caller has checked the role."""
    action = await _lock_unsettled(session, principal, action_id, UNSETTLED)
    who = {"actor_type": "user", "actor_id": str(principal.user_id)}
    if action.state == ActionState.OUTCOME_UNKNOWN:
        await _transition(
            session, action, ActionState.RECONCILING, "reconciliation.review_started", {}, **who
        )
    await _receipt(
        session,
        action,
        effect,
        source=ReceiptSource.OPERATOR,
        detail=evidence,
        recorded_by=principal.user_id,
    )
    await _transition(
        session,
        action,
        ActionState.SUCCEEDED if effect == Effect.APPLIED else ActionState.NOT_APPLIED,
        "reconciliation.resolved",
        {"outcome": effect, "reason": reason, "evidence": evidence},
        state_reason=reason,
        **who,
    )
    await session.commit()
    return action


async def request_lookup(
    session: AsyncSession, principal: Principal, action_id: uuid.UUID
) -> Action:
    """Make the next lookup due now. The caller has checked the role."""
    action = await _lock_unsettled(
        session, principal, action_id, (ActionState.OUTCOME_UNKNOWN,)
    )
    request = (await repository.latest_requests(session, [action.id])).get(action.id)
    if request is None or request.status != RequestStatus.PENDING:
        raise NotUnsettledError(action.state)
    request.next_lookup_at = await database_time(session)
    await append_event(
        session,
        tenant_id=action.tenant_id,
        project_id=action.project_id,
        action_id=action.id,
        event_type="reconciliation.requested",
        actor_type="user",
        actor_id=str(principal.user_id),
    )
    await session.commit()
    return action


async def list_unsettled(
    session: AsyncSession,
    principal: Principal,
    *,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> Sequence[Action]:
    """Oldest first: they have waited longest."""
    query = select(Action).where(
        Action.tenant_id == principal.tenant_id,
        Action.project_id == principal.project_id,
        Action.state.in_(UNSETTLED),
    )
    if after is not None:
        query = query.where(tuple_(Action.created_at, Action.id) > after)
    rows = await session.scalars(query.order_by(Action.created_at, Action.id).limit(limit))
    return rows.all()


async def _lock_unsettled(
    session: AsyncSession,
    principal: Principal,
    action_id: uuid.UUID,
    states: Sequence[ActionState],
) -> Action:
    action = await lock_action(
        session,
        tenant_id=principal.tenant_id,
        project_id=principal.project_id,
        action_id=action_id,
    )
    if action is None:
        raise ActionNotFoundError
    if action.state not in states:
        raise NotUnsettledError(action.state)
    return action


async def _receipt(
    session: AsyncSession,
    action: Action,
    effect: Effect,
    *,
    source: ReceiptSource = ReceiptSource.LOOKUP,
    **evidence: Any,
) -> None:
    await repository.record_receipt(
        session,
        tenant_id=action.tenant_id,
        project_id=action.project_id,
        action_id=action.id,
        source=source,
        effect=effect,
        **evidence,
    )


async def _transition(
    session: AsyncSession,
    action: Action,
    target: ActionState,
    event_type: str,
    data: dict[str, Any],
    *,
    actor_type: str = "system",
    actor_id: str = "reconciliation",
    state_reason: str | None = None,
) -> None:
    # Leaving the unsettled states closes the request: see transition_action.
    await transition_action(
        session,
        action,
        target,
        event_type=event_type,
        actor_type=actor_type,
        actor_id=actor_id,
        data=data,
        state_reason=state_reason,
    )
