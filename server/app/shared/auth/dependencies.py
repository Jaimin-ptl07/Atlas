import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.auth.credentials import parse_api_key, secret_matches
from app.shared.auth.models import ApiKey, User, UserSession
from app.shared.auth.principal import Principal, Role
from app.shared.auth.sessions import find_session, list_memberships
from app.shared.database.session import get_db
from app.shared.errors import ApiError

_bearer = HTTPBearer(auto_error=False, description="Atlas API key or session token")

CredentialsDep = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
SessionDep = Annotated[AsyncSession, Depends(get_db)]


@dataclass(frozen=True, slots=True)
class SignedIn:
    user: User
    session: UserSession


def _unauthenticated() -> ApiError:
    # One answer for every cause, so a caller cannot learn which credentials exist.
    return ApiError(
        401,
        "UNAUTHENTICATED",
        "A valid API key or session is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def forbidden(message: str) -> ApiError:
    return ApiError(403, "FORBIDDEN", message)


async def signed_in_user(credentials: CredentialsDep, session: SessionDep) -> SignedIn:
    found = await find_session(session, credentials.credentials) if credentials else None
    if found is None:
        raise _unauthenticated()
    return SignedIn(user=found[1], session=found[0])


async def authenticate(
    credentials: CredentialsDep,
    session: SessionDep,
    project_id: Annotated[
        uuid.UUID | None,
        Header(alias="X-Atlas-Project", description="For people with several projects"),
    ] = None,
) -> Principal:
    parsed = parse_api_key(credentials.credentials) if credentials else None
    if parsed is None:
        signed_in = await signed_in_user(credentials, session)
        return await _person(session, signed_in.user, project_id)
    key_id, secret = parsed
    key = await session.get(ApiKey, key_id)
    if key is None or key.revoked_at is not None or not secret_matches(secret, key.secret_hash):
        raise _unauthenticated()
    return Principal(key.tenant_id, key.project_id, api_key_id=key.id)


async def _person(session: AsyncSession, user: User, project_id: uuid.UUID | None) -> Principal:
    memberships = [member for member, _ in await list_memberships(session, user.id)]
    if project_id is not None:
        memberships = [m for m in memberships if m.project_id == project_id]
    if not memberships:
        raise forbidden("You have no access to this project.")
    if len(memberships) > 1:
        raise ApiError(400, "PROJECT_REQUIRED", "Choose a project with X-Atlas-Project.")
    [member] = memberships
    return Principal(
        member.tenant_id, member.project_id, user_id=user.id, role=Role(member.role)
    )


PrincipalDep = Annotated[Principal, Depends(authenticate)]


async def _application(principal: PrincipalDep) -> Principal:
    if principal.api_key_id is None:
        raise forbidden("Only an application with an API key can do this.")
    return principal


def _person_with(role: Role):
    async def check(principal: PrincipalDep) -> Principal:
        if principal.role is None or not principal.role.includes(role):
            raise forbidden(f"Only a person with the role {role} can do this.")
        return principal

    return check


ApplicationDep = Annotated[Principal, Depends(_application)]
OperatorDep = Annotated[Principal, Depends(_person_with(Role.OPERATOR))]
AdministratorDep = Annotated[Principal, Depends(_person_with(Role.ADMINISTRATOR))]
SignedInDep = Annotated[SignedIn, Depends(signed_in_user)]
