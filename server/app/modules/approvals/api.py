import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.actions import (
    Action,
    ActionDetail,
    ApprovalClosedError,
    ApprovalNotFoundError,
    ApprovalSupersededError,
    decide_approval,
    get_actions,
)
from app.modules.approvals import Approval, ApprovalStatus, get_approval, list_approvals
from app.shared.auth import OperatorDep, PrincipalDep
from app.shared.database.clock import database_time
from app.shared.database.session import get_db
from app.shared.errors import ApiError
from app.shared.pagination import decode_cursor, encode_cursor
from app.shared.validation import Text

router = APIRouter(prefix="/approvals", tags=["Approvals"])

SessionDep = Annotated[AsyncSession, Depends(get_db)]


class ApprovalResponse(BaseModel):
    id: uuid.UUID
    # EXPIRED is computed: an open approval whose time ran out.
    status: ApprovalStatus | Literal["EXPIRED"]
    policy_version_id: uuid.UUID
    policy_reason: str
    requested_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    decided_by: uuid.UUID | None
    decision_reason: str | None
    action: ActionDetail


class ApprovalPage(BaseModel):
    items: list[ApprovalResponse]
    next_cursor: str | None


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    reason: Annotated[Text, Field(min_length=1, max_length=500)]


def _response(approval: Approval, action: Action, now: datetime) -> ApprovalResponse:
    is_open = approval.status in (ApprovalStatus.PENDING, ApprovalStatus.APPROVED)
    return ApprovalResponse(
        id=approval.id,
        status="EXPIRED" if is_open and approval.expires_at <= now else approval.status,
        policy_version_id=approval.policy_version_id,
        policy_reason=approval.policy_reason,
        requested_at=approval.requested_at,
        expires_at=approval.expires_at,
        decided_at=approval.decided_at,
        decided_by=approval.decided_by,
        decision_reason=approval.decision_reason,
        action=ActionDetail.of(action),
    )


@router.get("")
async def list_all(
    principal: PrincipalDep,
    session: SessionDep,
    status: Literal["PENDING"] | None = None,
    action_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> ApprovalPage:
    found = await list_approvals(
        session,
        principal.tenant_id,
        principal.project_id,
        pending_only=status is not None,
        action_id=action_id,
        before=decode_cursor(cursor),
        limit=limit + 1,
    )
    page = found[:limit]
    actions = await get_actions(session, principal, {item.action_id for item in page})
    now = await database_time(session)
    more = len(found) > limit
    return ApprovalPage(
        items=[_response(item, actions[item.action_id], now) for item in page],
        next_cursor=encode_cursor((page[-1].requested_at, page[-1].id)) if more else None,
    )


@router.get("/{approval_id}")
async def get_one(
    approval_id: uuid.UUID, principal: PrincipalDep, session: SessionDep
) -> ApprovalResponse:
    approval = await get_approval(
        session, principal.tenant_id, principal.project_id, approval_id
    )
    if approval is None:
        raise _not_found()
    actions = await get_actions(session, principal, {approval.action_id})
    return _response(approval, actions[approval.action_id], await database_time(session))


@router.post("/{approval_id}/decision")
async def decide(
    approval_id: uuid.UUID,
    body: DecisionRequest,
    principal: OperatorDep,
    session: SessionDep,
) -> ApprovalResponse:
    try:
        approval, action = await decide_approval(
            session,
            principal,
            approval_id,
            approve=body.decision == "approve",
            reason=body.reason,
        )
    except ApprovalNotFoundError:
        raise _not_found() from None
    except ApprovalSupersededError as exc:
        raise ApiError(
            409,
            "APPROVAL_SUPERSEDED",
            "The policy changed. Review the new request.",
            details={"approval_id": str(exc.approval_id)},
        ) from None
    except ApprovalClosedError:
        raise ApiError(
            409, "APPROVAL_CLOSED", "This request was decided, expired, or withdrawn."
        ) from None
    return _response(approval, action, await database_time(session))


def _not_found() -> ApiError:
    return ApiError(404, "NOT_FOUND", "No such approval.")
