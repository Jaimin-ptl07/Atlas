import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.auth import Role, SignedInDep
from app.shared.auth.sessions import list_memberships, sign_in, sign_out
from app.shared.database.session import get_db
from app.shared.errors import ApiError
from app.shared.validation import Text

router = APIRouter(tags=["Sessions"])

SessionDep = Annotated[AsyncSession, Depends(get_db)]


class SignInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Annotated[Text, Field(min_length=1, max_length=320)]
    password: Annotated[str, Field(min_length=1, max_length=200)]


class SessionResponse(BaseModel):
    token: str
    expires_at: datetime


class Membership(BaseModel):
    project_id: uuid.UUID
    project_name: str
    role: Role


class Me(BaseModel):
    user_id: uuid.UUID
    email: str
    projects: list[Membership]


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def create_session(body: SignInRequest, session: SessionDep) -> SessionResponse:
    result = await sign_in(session, body.email, body.password)
    if result is None:
        raise ApiError(401, "INVALID_CREDENTIALS", "The email or password is wrong.")
    token, expires_at = result
    return SessionResponse(token=token, expires_at=expires_at)


@router.delete("/sessions/current", status_code=status.HTTP_204_NO_CONTENT)
async def end_session(signed_in: SignedInDep, session: SessionDep) -> None:
    await sign_out(session, signed_in.session)


@router.get("/me")
async def get_me(signed_in: SignedInDep, session: SessionDep) -> Me:
    memberships = await list_memberships(session, signed_in.user.id)
    return Me(
        user_id=signed_in.user.id,
        email=signed_in.user.email,
        projects=[
            Membership(project_id=project.id, project_name=project.name, role=member.role)
            for member, project in memberships
        ],
    )
