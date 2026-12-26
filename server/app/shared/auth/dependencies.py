from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.auth.api_keys import parse_api_key, secret_matches
from app.shared.auth.models import ApiKey
from app.shared.auth.principal import Principal
from app.shared.database.session import get_db
from app.shared.errors import ApiError

_bearer = HTTPBearer(auto_error=False, description="Atlas API key")


async def authenticate(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Principal:
    parsed = parse_api_key(credentials.credentials) if credentials else None
    if parsed:
        key_id, secret = parsed
        key = await session.get(ApiKey, key_id)
        if key and key.revoked_at is None and secret_matches(secret, key.secret_hash):
            return Principal(key.tenant_id, key.project_id, key.id)
    # One answer for every cause, so a caller cannot learn which keys exist.
    raise ApiError(
        401,
        "UNAUTHENTICATED",
        "A valid API key is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


PrincipalDep = Annotated[Principal, Depends(authenticate)]
