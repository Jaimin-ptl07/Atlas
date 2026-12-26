import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.actions import repository
from app.modules.actions.authorization import refresh_authorization
from app.modules.actions.domain.fingerprint import compute_fingerprint
from app.modules.actions.domain.state_machine import ActionState
from app.modules.actions.domain.stored_input import to_stored_input
from app.modules.actions.models import Action
from app.modules.actions.transitions import lock_action
from app.modules.audit import ActionEvent, append_event, list_events
from app.shared.auth import Principal
from app.shared.observability import current_request_id


class UnknownAgentError(Exception):
    """The project has no agent with this name."""


class ActionNotFoundError(Exception):
    """Unknown, or outside the caller's project."""


class OperationKeyConflictError(Exception):
    """The key already identifies an action with a different fingerprint."""

    def __init__(self, action_id: uuid.UUID) -> None:
        super().__init__("Operation key reused with different content")
        self.action_id = action_id


@dataclass(frozen=True, slots=True)
class NewAction:
    name: str
    operation_key: str
    agent: str
    resource_type: str
    resource_id: str
    input: dict[str, Any]
    sensitive_fields: list[str]


class ActionService:
    def __init__(self, session: AsyncSession, principal: Principal) -> None:
        self._session = session
        self._principal = principal

    async def register(self, new: NewAction) -> tuple[Action, bool]:
        """Return the action for this operation key, and whether it was created.

        Either way, an action that needs a policy decision gets one.
        """
        fingerprint = compute_fingerprint(
            action_name=new.name,
            resource_type=new.resource_type,
            resource_id=new.resource_id,
            action_input=new.input,
        )
        stored_input = to_stored_input(new.input, new.sensitive_fields)
        agent_id = await repository.find_agent_id(self._session, self._principal, new.agent)
        if agent_id is None:
            raise UnknownAgentError

        action = await repository.insert_action(
            self._session,
            self._principal,
            {
                "agent_id": agent_id,
                "name": new.name,
                "operation_key": new.operation_key,
                "resource_type": new.resource_type,
                "resource_id": new.resource_id,
                "input_fingerprint": fingerprint,
                "stored_input": stored_input,
            },
        )
        if action is None:
            return await self._replay(new.operation_key, fingerprint), False

        await append_event(
            self._session,
            tenant_id=self._principal.tenant_id,
            project_id=self._principal.project_id,
            action_id=action.id,
            event_type="action.requested",
            to_state=action.state,
            actor_type="agent",
            actor_id=str(agent_id),
            data={
                "api_key_id": str(self._principal.api_key_id),
                "request_id": current_request_id(),
            },
        )
        await refresh_authorization(self._session, action)
        await self._session.commit()
        return action, True

    async def _replay(self, operation_key: str, fingerprint: str) -> Action:
        action = await repository.get_by_operation_key(
            self._session, self._principal, operation_key
        )
        if action is None:  # actions are never deleted
            raise RuntimeError("Operation key conflicted with an action that does not exist")
        # Only version 1 exists. A second version must compare using the stored one.
        if action.input_fingerprint != fingerprint:
            raise OperationKeyConflictError(action.id)
        locked = await lock_action(
            self._session,
            tenant_id=action.tenant_id,
            project_id=action.project_id,
            action_id=action.id,
        )
        assert locked is not None
        await refresh_authorization(self._session, locked)
        await self._session.commit()
        return locked

    async def get(self, action_id: uuid.UUID) -> Action:
        action = await repository.get_action(self._session, self._principal, action_id)
        if action is None:
            raise ActionNotFoundError
        return action

    async def list(
        self,
        *,
        limit: int,
        states: Collection[ActionState] = (),
        name: str | None = None,
        search: str | None = None,
        before: tuple[datetime, uuid.UUID] | None = None,
    ) -> tuple[Sequence[Action], bool]:
        """Return one page, newest first, and whether more follow."""
        rows = await repository.list_actions(
            self._session,
            self._principal,
            limit=limit + 1,
            states=states,
            name=name,
            search=search,
            before=before,
        )
        return rows[:limit], len(rows) > limit

    async def events(self, action_id: uuid.UUID) -> Sequence[ActionEvent]:
        await self.get(action_id)
        return await list_events(
            self._session,
            tenant_id=self._principal.tenant_id,
            project_id=self._principal.project_id,
            action_id=action_id,
        )
