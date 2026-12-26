import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.actions import ActionNotFoundError
from app.modules.attempts.schemas import (
    AppliedReport,
    AttemptList,
    AttemptResponse,
    ClaimCreate,
    ClaimResponse,
    Heartbeat,
    HeartbeatResponse,
    NotAppliedReport,
    OutcomeReport,
    OutcomeResponse,
)
from app.modules.attempts.service import (
    ActionNotClaimableError,
    AttemptNotFoundError,
    AttemptService,
    FencingTokenMismatchError,
    LeaseExpiredError,
    Outcome,
    OutcomeConflictError,
    Report,
)
from app.shared.auth import ApplicationDep, PrincipalDep
from app.shared.config import get_settings
from app.shared.database.session import get_db
from app.shared.errors import ApiError

router = APIRouter(prefix="/actions/{action_id}", tags=["Attempts"])


def _service(
    principal: PrincipalDep, session: Annotated[AsyncSession, Depends(get_db)]
) -> AttemptService:
    lease = timedelta(seconds=get_settings().attempt_lease_seconds)
    return AttemptService(session, principal, lease)


ServiceDep = Annotated[AttemptService, Depends(_service)]


@contextmanager
def _api_errors() -> Generator[None]:
    try:
        yield
    except ActionNotFoundError:
        raise ApiError(404, "NOT_FOUND", "No such action.") from None
    except AttemptNotFoundError:
        raise ApiError(404, "NOT_FOUND", "No such attempt.") from None
    except ActionNotClaimableError as exc:
        raise ApiError(
            409,
            "ACTION_NOT_CLAIMABLE",
            "Only an authorized action can be claimed.",
            details={"state": exc.state},
        ) from None
    except LeaseExpiredError:
        raise ApiError(409, "LEASE_EXPIRED", "This attempt no longer holds a lease.") from None
    except FencingTokenMismatchError:
        raise ApiError(
            409, "FENCING_TOKEN_MISMATCH", "The fencing token does not belong to this attempt."
        ) from None
    except OutcomeConflictError:
        raise ApiError(
            409, "OUTCOME_CONFLICT", "This attempt already reported a different outcome."
        ) from None


@router.post(
    "/claims",
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_200_OK: {"model": ClaimResponse, "description": "Repeated claim"}},
)
async def claim_action(
    action_id: uuid.UUID, body: ClaimCreate, _: ApplicationDep, service: ServiceDep, response: Response
) -> ClaimResponse:
    with _api_errors():
        claim, created = await service.claim(action_id, body.claim_request_id)
    if not created:
        response.status_code = status.HTTP_200_OK
    return ClaimResponse(
        attempt_id=claim.attempt.id,
        fencing_token=claim.attempt.number,
        lease_expires_at=claim.attempt.lease_expires_at,
        lease_seconds=claim.lease_seconds,
        # From the action, not the attempt: every retry must send the same one.
        idempotency_key=f"atlas-{action_id}",
    )


@router.get("/attempts")
async def list_attempts(action_id: uuid.UUID, service: ServiceDep) -> AttemptList:
    with _api_errors():
        attempts = await service.list(action_id)
    return AttemptList(items=[AttemptResponse.model_validate(attempt) for attempt in attempts])


@router.post("/attempts/{attempt_id}/heartbeat")
async def heartbeat(
    action_id: uuid.UUID, attempt_id: uuid.UUID, body: Heartbeat, _: ApplicationDep, service: ServiceDep
) -> HeartbeatResponse:
    with _api_errors():
        claim = await service.heartbeat(action_id, attempt_id, body.fencing_token)
    return HeartbeatResponse(
        lease_expires_at=claim.attempt.lease_expires_at, lease_seconds=claim.lease_seconds
    )


@router.post(
    "/attempts/{attempt_id}/outcomes",
    responses={
        status.HTTP_202_ACCEPTED: {
            "model": OutcomeResponse,
            "description": "The attempt had expired: kept as evidence, state not decided",
        }
    },
)
async def report_outcome(
    action_id: uuid.UUID,
    attempt_id: uuid.UUID,
    body: OutcomeReport,
    _: ApplicationDep,
    service: ServiceDep,
    response: Response,
) -> OutcomeResponse:
    match body:
        case AppliedReport():
            report = Report(
                Outcome.APPLIED, provider_reference=body.receipt.provider_reference
            )
        case NotAppliedReport():
            report = Report(Outcome.NOT_APPLIED, retriable=body.retriable, reason=body.reason)
        case _:
            report = Report(Outcome.UNKNOWN, reason=body.reason)
    with _api_errors():
        action, decided = await service.report(
            action_id, attempt_id, body.fencing_token, report
        )
    if not decided:
        response.status_code = status.HTTP_202_ACCEPTED
    return OutcomeResponse(state=action.state, version=action.version)
