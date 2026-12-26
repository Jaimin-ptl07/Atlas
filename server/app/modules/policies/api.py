import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.policies.evaluator import Rules
from app.modules.policies.models import Policy, PolicyVersion
from app.modules.policies.service import (
    PolicyExistsError,
    PolicyNotFoundError,
    PolicyService,
    PolicyVersionConflictError,
)
from app.shared.auth import AdministratorDep, PrincipalDep
from app.shared.database.session import get_db
from app.shared.errors import ApiError
from app.shared.validation import Text

router = APIRouter(prefix="/policies", tags=["Policies"])

SessionDep = Annotated[AsyncSession, Depends(get_db)]


class PolicyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_name: Annotated[Text, Field(min_length=1, max_length=200)]
    rules: Rules


class PolicyPublish(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The version the author edited, so that nobody's change is lost.
    base_version: Annotated[int, Field(ge=1)]
    rules: Rules


class PolicySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    action_name: str
    current_version: int
    created_at: datetime


class PolicyVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version: int
    rules: Rules
    created_by: uuid.UUID | None
    created_at: datetime


class PolicyDetail(PolicySummary):
    versions: list[PolicyVersionResponse]


class PolicyList(BaseModel):
    items: list[PolicySummary]


def _detail(policy: Policy, versions: list[PolicyVersion]) -> PolicyDetail:
    summary = PolicySummary.model_validate(policy).model_dump()
    items = [PolicyVersionResponse.model_validate(version) for version in versions]
    return PolicyDetail(**summary, versions=items)


@router.get("")
async def list_policies(principal: PrincipalDep, session: SessionDep) -> PolicyList:
    service = PolicyService(session, principal.tenant_id, principal.project_id)
    return PolicyList(items=[PolicySummary.model_validate(p) for p in await service.list_all()])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_policy(
    body: PolicyCreate, principal: AdministratorDep, session: SessionDep
) -> PolicyDetail:
    service = PolicyService(session, principal.tenant_id, principal.project_id)
    try:
        policy, version = await service.create(
            body.action_name, body.rules, principal.user_id
        )
    except PolicyExistsError:
        raise ApiError(
            409, "POLICY_EXISTS", "This action name has a policy. Publish a new version."
        ) from None
    return _detail(policy, [version])


@router.get("/{policy_id}")
async def get_policy(
    policy_id: uuid.UUID, principal: PrincipalDep, session: SessionDep
) -> PolicyDetail:
    service = PolicyService(session, principal.tenant_id, principal.project_id)
    try:
        policy, versions = await service.get(policy_id)
    except PolicyNotFoundError:
        raise _not_found() from None
    return _detail(policy, list(versions))


@router.post("/{policy_id}/versions", status_code=status.HTTP_201_CREATED)
async def publish_policy_version(
    policy_id: uuid.UUID, body: PolicyPublish, principal: AdministratorDep, session: SessionDep
) -> PolicyDetail:
    """Publish new rules. They apply at once, also to actions already authorized."""
    service = PolicyService(session, principal.tenant_id, principal.project_id)
    try:
        policy, version = await service.publish(
            policy_id,
            body.rules,
            base_version=body.base_version,
            created_by=principal.user_id,
        )
    except PolicyNotFoundError:
        raise _not_found() from None
    except PolicyVersionConflictError as exc:
        raise ApiError(
            409,
            "POLICY_VERSION_CONFLICT",
            "A newer version was published. Review it first.",
            details={"current_version": exc.current_version},
        ) from None
    return _detail(policy, [version])


def _not_found() -> ApiError:
    return ApiError(404, "NOT_FOUND", "No such policy.")
