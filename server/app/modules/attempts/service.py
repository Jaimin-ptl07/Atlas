"""Claims, leases, and outcome reports (docs/architecture/action-lifecycle.md)."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.actions import (
    Action,
    ActionNotFoundError,
    ActionService,
    ActionState,
    authorize_claim,
    lock_action,
    refresh_authorization,
    transition_action,
)
from app.modules.attempts import repository
from app.modules.attempts.models import ActionAttempt, AttemptStatus, Outcome
from app.modules.audit import append_event
from app.modules.reconciliation import Effect, ReceiptSource, record_receipt
from app.shared.auth import Principal
from app.shared.database.clock import database_time
from app.shared.observability import current_request_id

# Late evidence of an effect stops the action here, before a retry can repeat it.
_RETRY_COULD_START = frozenset(
    {ActionState.NOT_APPLIED, ActionState.AWAITING_APPROVAL, ActionState.AUTHORIZED}
)


_OUTCOME_OPEN = frozenset({ActionState.OUTCOME_UNKNOWN, ActionState.RECONCILING})


class ActionNotClaimableError(Exception):
    def __init__(self, state: ActionState) -> None:
        super().__init__(f"Action is {state}")
        self.state = state


class AttemptNotFoundError(Exception):
    pass


class FencingTokenMismatchError(Exception):
    pass


class LeaseExpiredError(Exception):
    pass


class OutcomeConflictError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Claim:
    attempt: ActionAttempt
    lease_seconds: float


@dataclass(frozen=True, slots=True)
class Report:
    outcome: Outcome
    provider_reference: str | None = None
    retriable: bool | None = None
    reason: str | None = None


class AttemptService:
    def __init__(self, session: AsyncSession, principal: Principal, lease: timedelta) -> None:
        self._session = session
        self._principal = principal
        self._lease = lease

    async def claim(self, action_id: uuid.UUID, claim_request_id: uuid.UUID) -> tuple[Claim, bool]:
        """Give one caller the right to run the action. Returns whether it is new."""
        action = await self._lock(action_id)
        now = await database_time(self._session)

        repeated = await repository.get_by_claim_request(
            self._session, self._principal, action_id, claim_request_id
        )
        if repeated is not None:
            # The caller acts on this answer, so a lost lease must not look usable.
            if repeated.status != AttemptStatus.ACTIVE or repeated.lease_expires_at <= now:
                raise LeaseExpiredError
            remaining = (repeated.lease_expires_at - now).total_seconds()
            return Claim(repeated, remaining), False

        await refresh_authorization(self._session, action)
        permitted_by = None
        if action.state == ActionState.AUTHORIZED:
            permitted_by = await authorize_claim(self._session, action)
        if permitted_by is None:
            await self._session.commit()  # keep the new state and its reason
            raise ActionNotClaimableError(action.state)

        attempt = ActionAttempt(
            id=uuid.uuid4(),
            tenant_id=action.tenant_id,
            project_id=action.project_id,
            action_id=action.id,
            number=await repository.last_number(self._session, action.id) + 1,
            claim_request_id=claim_request_id,
            status=AttemptStatus.ACTIVE,
            claimed_at=now,
            lease_expires_at=now + self._lease,
        )
        self._session.add(attempt)
        await self._transition(action, attempt, ActionState.EXECUTING, "attempt.claimed", permitted_by)
        await self._session.commit()
        return Claim(attempt, self._lease.total_seconds()), True

    async def heartbeat(
        self, action_id: uuid.UUID, attempt_id: uuid.UUID, fencing_token: int
    ) -> Claim:
        attempt = await self._attempt(action_id, attempt_id, fencing_token)
        expires_at = await repository.extend_lease(self._session, attempt.id, self._lease)
        if expires_at is None:
            raise LeaseExpiredError
        await self._session.commit()
        await self._session.refresh(attempt)
        return Claim(attempt, self._lease.total_seconds())

    async def report(
        self, action_id: uuid.UUID, attempt_id: uuid.UUID, fencing_token: int, report: Report
    ) -> tuple[Action, bool]:
        """Record what the attempt says happened.

        Returns whether it decided the action's state. A report from an expired
        attempt decides only while the outcome is still unknown; otherwise it is
        kept as evidence.
        """
        action = await self._lock(action_id)
        attempt = await self._attempt(action_id, attempt_id, fencing_token)

        if attempt.outcome is not None:
            recorded = Report(
                attempt.outcome, attempt.provider_reference, attempt.retriable, attempt.reason
            )
            if recorded != report:
                raise OutcomeConflictError
            return action, attempt.status == AttemptStatus.FINISHED

        decides = current = attempt.status == AttemptStatus.ACTIVE
        attempt.outcome = report.outcome
        attempt.provider_reference = report.provider_reference
        attempt.retriable = report.retriable
        attempt.reason = report.reason
        attempt.reported_at = await database_time(self._session)
        if current:
            attempt.status = AttemptStatus.FINISHED
            await self._decide(action, attempt)
        elif action.state in _OUTCOME_OPEN and attempt.outcome != Outcome.UNKNOWN:
            decides = await self._settle_late(action, attempt)
        else:
            await self._keep_as_evidence(action, attempt)
        if attempt.outcome != Outcome.UNKNOWN:
            await self._record_receipt(action, attempt)
        await self._session.commit()
        return action, decides

    async def list(self, action_id: uuid.UUID) -> Sequence[ActionAttempt]:
        await ActionService(self._session, self._principal).get(action_id)
        return await repository.list_attempts(self._session, self._principal, action_id)

    async def _decide(self, action: Action, attempt: ActionAttempt) -> None:
        duplicate = await repository.another_attempt_was_applied(self._session, attempt)
        extra = {"possible_duplicate": True} if duplicate else {}
        match attempt.outcome:
            case Outcome.APPLIED:
                target = ActionState.SUCCEEDED
            case Outcome.UNKNOWN:
                target = ActionState.OUTCOME_UNKNOWN
            case Outcome.NOT_APPLIED if attempt.retriable or duplicate:
                target = ActionState.NOT_APPLIED
            case _:
                target = ActionState.FAILED
        await self._transition(action, attempt, target, "attempt.reported", extra)
        if duplicate and target == ActionState.NOT_APPLIED:
            await self._transition(
                action, attempt, ActionState.MANUAL_REVIEW, "action.review_required", extra
            )

    async def _settle_late(self, action: Action, attempt: ActionAttempt) -> bool:
        """The process whose lease expired knows what happened after all."""
        applied = attempt.outcome == Outcome.APPLIED
        if attempt.number != await repository.last_number(self._session, action.id):
            # A later attempt's outcome is unknown too, so this one cannot settle it.
            await self._keep_as_evidence(action, attempt)
            return False
        if action.state == ActionState.OUTCOME_UNKNOWN:
            await self._transition(
                action, attempt, ActionState.RECONCILING, "attempt.reported_late"
            )
        else:
            await self._append(action, attempt, "attempt.reported_late")
        duplicate = await repository.another_attempt_was_applied(self._session, attempt)
        extra = {"possible_duplicate": True} if duplicate else {}
        if applied:
            target = ActionState.SUCCEEDED
        else:
            target = ActionState.MANUAL_REVIEW if duplicate else ActionState.NOT_APPLIED
        await self._transition(action, attempt, target, "reconciliation.resolved", extra)
        # So that repeating the report gets the same answer.
        attempt.status = AttemptStatus.FINISHED
        return True

    async def _record_receipt(self, action: Action, attempt: ActionAttempt) -> None:
        await record_receipt(
            self._session,
            tenant_id=action.tenant_id,
            project_id=action.project_id,
            action_id=action.id,
            source=ReceiptSource.REPORT,
            effect=Effect(attempt.outcome),
            provider_reference=attempt.provider_reference,
            detail=attempt.reason,
            attempt_id=attempt.id,
        )

    async def _keep_as_evidence(self, action: Action, attempt: ActionAttempt) -> None:
        applied = attempt.outcome == Outcome.APPLIED
        duplicate = applied and (
            action.state == ActionState.EXECUTING
            or await repository.another_attempt_was_applied(self._session, attempt)
        )
        extra = {"possible_duplicate": True} if duplicate else {}
        await self._append(action, attempt, "attempt.reported_late", extra)
        if applied and action.state in _RETRY_COULD_START:
            await self._transition(
                action, attempt, ActionState.MANUAL_REVIEW, "action.review_required"
            )

    async def _append(
        self,
        action: Action,
        attempt: ActionAttempt,
        event_type: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        await append_event(
            self._session,
            tenant_id=action.tenant_id,
            project_id=action.project_id,
            action_id=action.id,
            event_type=event_type,
            actor_type="agent",
            actor_id=str(action.agent_id),
            data=self._event_data(attempt) | (extra or {}),
        )

    async def _transition(
        self,
        action: Action,
        attempt: ActionAttempt,
        target: ActionState,
        event_type: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        await transition_action(
            self._session,
            action,
            target,
            event_type=event_type,
            actor_type="agent",
            actor_id=str(action.agent_id),
            data=self._event_data(attempt) | (extra or {}),
        )

    def _event_data(self, attempt: ActionAttempt) -> dict[str, Any]:
        data = {
            "attempt_id": str(attempt.id),
            "attempt_number": attempt.number,
            "api_key_id": str(self._principal.api_key_id),
            "request_id": current_request_id(),
        }
        return data | ({"outcome": attempt.outcome} if attempt.outcome else {})

    async def _lock(self, action_id: uuid.UUID) -> Action:
        action = await lock_action(
            self._session,
            tenant_id=self._principal.tenant_id,
            project_id=self._principal.project_id,
            action_id=action_id,
        )
        if action is None:
            raise ActionNotFoundError
        return action

    async def _attempt(
        self, action_id: uuid.UUID, attempt_id: uuid.UUID, fencing_token: int
    ) -> ActionAttempt:
        attempt = await repository.get_attempt(
            self._session, self._principal, action_id, attempt_id
        )
        if attempt is None:
            raise AttemptNotFoundError
        if attempt.number != fencing_token:
            raise FencingTokenMismatchError
        return attempt
