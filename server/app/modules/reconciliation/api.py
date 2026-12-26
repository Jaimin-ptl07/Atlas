import uuid
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.actions import (
    Action,
    ActionDetail,
    ActionNotFoundError,
    ActionService,
    ActionState,
    ActionSummary,
)
from app.modules.reconciliation import latest_requests, list_receipts
from app.modules.reconciliation.models import (
    Effect,
    LookupResult,
    ReceiptSource,
    ReconciliationRequest,
    RequestStatus,
)
from app.modules.reconciliation.service import (
    Answer,
    LookupNotCurrentError,
    NotUnsettledError,
    claim_lookup,
    list_unsettled,
    record_answer,
    request_lookup,
    resolve_manually,
)
from app.shared.auth import ApplicationDep, OperatorDep, PrincipalDep
from app.shared.config import get_settings
from app.shared.database.clock import database_time
from app.shared.database.session import get_db
from app.shared.errors import ApiError
from app.shared.pagination import decode_cursor, encode_cursor
from app.shared.validation import Text

router = APIRouter(tags=["Reconciliation"])

SessionDep = Annotated[AsyncSession, Depends(get_db)]
Reason = Annotated[Text, Field(min_length=1, max_length=500)]

# A lookup this late means that no application is answering.
_OVERDUE = timedelta(minutes=1)


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReceiptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: ReceiptSource
    effect: Effect
    provider_reference: str | None
    detail: str | None
    attempt_id: uuid.UUID | None
    recorded_by: uuid.UUID | None
    created_at: datetime


class ReceiptList(BaseModel):
    items: list[ReceiptResponse]


class LookupProgress(BaseModel):
    status: RequestStatus
    unknown_since: datetime
    lookups: int
    # Null when no further lookup is planned.
    next_lookup_at: datetime | None
    # True if a lookup is due and no application has asked for it.
    overdue: bool
    last_result: LookupResult | None
    last_reason: str | None


class UnsettledAction(BaseModel):
    action: ActionSummary
    # Null for a contradiction found without any unknown outcome.
    lookup: LookupProgress | None


class UnsettledPage(BaseModel):
    items: list[UnsettledAction]
    next_cursor: str | None


class ManualResolution(_Request):
    outcome: Effect
    reason: Reason
    evidence: Annotated[Reason, Field(description="Where the outcome can be verified")]


class LookupClaim(_Request):
    action_names: Annotated[
        list[Annotated[Text, Field(min_length=1, max_length=200)]],
        Field(min_length=1, max_length=100),
    ]


class LookupTask(BaseModel):
    request_id: uuid.UUID
    lookup_number: int
    lease_seconds: float
    idempotency_key: str
    action: ActionDetail


class LookupClaimResponse(BaseModel):
    lookup: LookupTask | None


LookupNumber = Annotated[int, Field(ge=1, le=2**31 - 1)]


class Found(_Request):
    lookup_number: LookupNumber
    result: Literal["found"]
    provider_reference: Annotated[Text, Field(min_length=1, max_length=255)]


class NotFound(_Request):
    lookup_number: LookupNumber
    result: Literal["not_found"]
    absence_proven_after_seconds: Annotated[
        float | None,
        Field(
            ge=0,
            le=30 * 86_400,
            description="How long after the call a missing operation proves that it never"
            " happened. Null if this provider can never prove it.",
        ),
    ]


class Failed(_Request):
    lookup_number: LookupNumber
    result: Literal["failed"]
    reason: Reason


LookupAnswer = Annotated[Found | NotFound | Failed, Field(discriminator="result")]


class StateResponse(BaseModel):
    state: ActionState
    version: int


def _progress(request: ReconciliationRequest | None, now: datetime) -> LookupProgress | None:
    if request is None:
        return None
    pending = request.status == RequestStatus.PENDING
    return LookupProgress(
        status=request.status,
        unknown_since=request.unknown_since,
        lookups=request.lookups,
        next_lookup_at=request.next_lookup_at if pending else None,
        overdue=pending and request.next_lookup_at + _OVERDUE < now,
        last_result=request.last_result,
        last_reason=request.last_reason,
    )


async def _unsettled(session: AsyncSession, actions: list[Action]) -> list[UnsettledAction]:
    requests = await latest_requests(session, [action.id for action in actions])
    now = await database_time(session)
    return [
        UnsettledAction(
            action=ActionSummary.of(action), lookup=_progress(requests.get(action.id), now)
        )
        for action in actions
    ]


@router.get("/reconciliation")
async def list_unsettled_actions(
    principal: PrincipalDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> UnsettledPage:
    """Actions whose outcome is not known, oldest first."""
    found = await list_unsettled(
        session, principal, after=decode_cursor(cursor), limit=limit + 1
    )
    page = list(found[:limit])
    more = len(found) > limit
    return UnsettledPage(
        items=await _unsettled(session, page),
        next_cursor=encode_cursor((page[-1].created_at, page[-1].id)) if more else None,
    )


@router.get("/actions/{action_id}/receipts")
async def get_receipts(
    action_id: uuid.UUID, principal: PrincipalDep, session: SessionDep
) -> ReceiptList:
    await _action(session, principal, action_id)
    receipts = await list_receipts(
        session,
        tenant_id=principal.tenant_id,
        project_id=principal.project_id,
        action_id=action_id,
    )
    return ReceiptList(items=[ReceiptResponse.model_validate(item) for item in receipts])


@router.get("/actions/{action_id}/reconciliation")
async def get_reconciliation(
    action_id: uuid.UUID, principal: PrincipalDep, session: SessionDep
) -> UnsettledAction:
    [item] = await _unsettled(session, [await _action(session, principal, action_id)])
    return item


@router.post("/actions/{action_id}/reconciliation", status_code=status.HTTP_202_ACCEPTED)
async def look_up_now(
    action_id: uuid.UUID, principal: OperatorDep, session: SessionDep
) -> UnsettledAction:
    """Make the next lookup due at once. The application still has to run it."""
    try:
        action = await request_lookup(session, principal, action_id)
    except ActionNotFoundError:
        raise _not_found("action") from None
    except NotUnsettledError as exc:
        raise _not_unsettled(exc, "No lookup is waiting for this action.") from None
    [item] = await _unsettled(session, [action])
    return item


@router.post("/actions/{action_id}/manual-resolution")
async def resolve(
    action_id: uuid.UUID, body: ManualResolution, principal: OperatorDep, session: SessionDep
) -> ActionSummary:
    try:
        action = await resolve_manually(
            session,
            principal,
            action_id,
            effect=body.outcome,
            reason=body.reason,
            evidence=body.evidence,
        )
    except ActionNotFoundError:
        raise _not_found("action") from None
    except NotUnsettledError as exc:
        raise _not_unsettled(exc, "The outcome of this action is not in question.") from None
    return ActionSummary.of(action)


@router.post("/reconciliation/lookups")
async def claim_next_lookup(
    body: LookupClaim, principal: ApplicationDep, session: SessionDep
) -> LookupClaimResponse:
    """Take the next due lookup, or null if there is none."""
    lease = timedelta(seconds=get_settings().lookup_lease_seconds)
    lookup = await claim_lookup(session, principal, body.action_names, lease)
    if lookup is None:
        return LookupClaimResponse(lookup=None)
    return LookupClaimResponse(
        lookup=LookupTask(
            request_id=lookup.request_id,
            lookup_number=lookup.number,
            lease_seconds=lookup.lease.total_seconds(),
            idempotency_key=lookup.action.idempotency_key,
            action=ActionDetail.of(lookup.action),
        )
    )


@router.post("/reconciliation/lookups/{request_id}/answers")
async def answer_lookup(
    request_id: uuid.UUID, body: LookupAnswer, principal: ApplicationDep, session: SessionDep
) -> StateResponse:
    match body:
        case Found():
            answer = Answer(LookupResult.FOUND, provider_reference=body.provider_reference)
        case NotFound(absence_proven_after_seconds=seconds):
            proven = None if seconds is None else timedelta(seconds=seconds)
            answer = Answer(LookupResult.NOT_FOUND, absence_proven_after=proven)
        case _:
            answer = Answer(LookupResult.FAILED, reason=body.reason)
    try:
        action = await record_answer(
            session,
            principal,
            request_id,
            body.lookup_number,
            answer,
            max_lookups=get_settings().max_lookups,
        )
    except ActionNotFoundError:
        raise _not_found("lookup") from None
    except LookupNotCurrentError:
        raise ApiError(
            409, "LOOKUP_NOT_CURRENT", "The outcome was settled, or another lookup took over."
        ) from None
    return StateResponse(state=action.state, version=action.version)


async def _action(
    session: AsyncSession, principal: PrincipalDep, action_id: uuid.UUID
) -> Action:
    try:
        return await ActionService(session, principal).get(action_id)
    except ActionNotFoundError:
        raise _not_found("action") from None


def _not_found(what: str) -> ApiError:
    return ApiError(404, "NOT_FOUND", f"No such {what}.")


def _not_unsettled(exc: NotUnsettledError, message: str) -> ApiError:
    return ApiError(409, "OUTCOME_NOT_IN_QUESTION", message, details={"state": exc.state})
