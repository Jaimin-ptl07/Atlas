import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.actions.domain.fingerprint import InvalidActionInputError
from app.modules.actions.domain.state_machine import ActionState
from app.modules.actions.schemas import (
    ActionCreate,
    ActionDetail,
    ActionEventList,
    ActionEventResponse,
    ActionName,
    ActionPage,
    ActionSummary,
    Actor,
    SearchText,
)
from app.modules.actions.service import (
    ActionNotFoundError,
    ActionService,
    NewAction,
    OperationKeyConflictError,
    UnknownAgentError,
)
from app.shared.auth import ApplicationDep, PrincipalDep
from app.shared.database.session import get_db
from app.shared.errors import ApiError
from app.shared.pagination import decode_cursor, encode_cursor

router = APIRouter(prefix="/actions", tags=["Actions"])


def _service(
    principal: PrincipalDep, session: Annotated[AsyncSession, Depends(get_db)]
) -> ActionService:
    return ActionService(session, principal)


ServiceDep = Annotated[ActionService, Depends(_service)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_200_OK: {"model": ActionSummary, "description": "Identical repeat"}},
)
async def register_action(
    body: ActionCreate, _: ApplicationDep, service: ServiceDep, response: Response
) -> ActionSummary:
    try:
        action, created = await service.register(
            NewAction(
                name=body.name,
                operation_key=body.operation_key,
                agent=body.agent,
                resource_type=body.resource.type,
                resource_id=body.resource.id,
                input=body.input,
                sensitive_fields=body.sensitive_fields,
            )
        )
    except InvalidActionInputError as exc:
        raise ApiError(422, "INVALID_ACTION_INPUT", str(exc)) from None
    except UnknownAgentError:
        raise ApiError(
            422, "UNKNOWN_AGENT", "This project has no agent with that name."
        ) from None
    except OperationKeyConflictError as exc:
        raise ApiError(
            409,
            "OPERATION_KEY_CONFLICT",
            "This operation key belongs to an action with a different name, resource, or input.",
            details={"action_id": str(exc.action_id)},
        ) from None
    if not created:
        response.status_code = status.HTTP_200_OK
    return ActionSummary.of(action)


@router.get("")
async def list_actions(
    service: ServiceDep,
    state: Annotated[
        list[ActionState] | None, Query(description="Repeat to match any")
    ] = None,
    name: Annotated[ActionName | None, Query()] = None,
    search: Annotated[
        SearchText | None, Query(description="Start of an operation key or resource ID")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> ActionPage:
    actions, more = await service.list(
        limit=limit, states=state or (), name=name, search=search, before=decode_cursor(cursor)
    )
    return ActionPage(
        items=[ActionSummary.of(action) for action in actions],
        next_cursor=encode_cursor((actions[-1].created_at, actions[-1].id)) if more else None,
    )


@router.get("/{action_id}")
async def get_action(action_id: uuid.UUID, service: ServiceDep) -> ActionDetail:
    try:
        action = await service.get(action_id)
    except ActionNotFoundError:
        raise _not_found() from None
    return ActionDetail.of(action)


@router.get("/{action_id}/events")
async def list_action_events(action_id: uuid.UUID, service: ServiceDep) -> ActionEventList:
    try:
        events = await service.events(action_id)
    except ActionNotFoundError:
        raise _not_found() from None
    return ActionEventList(
        items=[
            ActionEventResponse(
                sequence=event.sequence,
                type=event.event_type,
                from_state=event.from_state,
                to_state=event.to_state,
                actor=Actor(type=event.actor_type, id=event.actor_id),
                data=event.data,
                created_at=event.created_at,
            )
            for event in events
        ]
    )


def _not_found() -> ApiError:
    return ApiError(404, "NOT_FOUND", "No such action.")
