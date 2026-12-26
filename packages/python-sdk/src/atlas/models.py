"""Read-only views of what Atlas returned. Unknown response fields are ignored."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from atlas import errors


class ActionState(StrEnum):
    REQUESTED = "REQUESTED"
    DENIED = "DENIED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    REJECTED = "REJECTED"
    AUTHORIZED = "AUTHORIZED"
    EXECUTING = "EXECUTING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"
    RECONCILING = "RECONCILING"
    NOT_APPLIED = "NOT_APPLIED"
    MANUAL_REVIEW = "MANUAL_REVIEW"


_NOT_RUNNABLE: dict[str, type[errors.ActionNotRunnableError]] = {
    ActionState.REQUESTED: errors.ActionNotAuthorizedError,
    ActionState.NOT_APPLIED: errors.ActionNotAuthorizedError,
    ActionState.DENIED: errors.ActionDeniedError,
    ActionState.AWAITING_APPROVAL: errors.ApprovalPendingError,
    ActionState.REJECTED: errors.ActionRejectedError,
    ActionState.EXECUTING: errors.ActionInProgressError,
    ActionState.SUCCEEDED: errors.ActionAlreadySucceededError,
    ActionState.FAILED: errors.ActionFailedError,
    ActionState.OUTCOME_UNKNOWN: errors.OutcomeUnresolvedError,
    ActionState.RECONCILING: errors.OutcomeUnresolvedError,
    ActionState.MANUAL_REVIEW: errors.OutcomeUnresolvedError,
}


@dataclass(frozen=True, slots=True)
class Resource:
    type: str
    id: str


@dataclass(frozen=True, slots=True)
class Action:
    id: uuid.UUID
    name: str
    operation_key: str
    agent_id: uuid.UUID
    resource: Resource
    input_fingerprint: str
    # An ActionState, or plain text for a state this SDK version does not know.
    state: str
    # Why, in words a policy author or reviewer wrote. None if there is nothing to add.
    state_reason: str | None
    version: int
    created_at: datetime
    updated_at: datetime
    # As stored by Atlas, and only from get_action. Kept out of repr and so of logs.
    input: dict[str, Any] | None = field(default=None, repr=False)

    def ensure_authorized(self) -> None:
        """Raise the matching ActionNotRunnableError unless the state is AUTHORIZED.

        Passing is necessary, not sufficient: only a claim gives one caller the
        exclusive right to perform the action.
        """
        if self.state != ActionState.AUTHORIZED:
            raise _NOT_RUNNABLE.get(self.state, errors.ActionNotRunnableError)(self)


@dataclass(frozen=True, slots=True)
class ActionPage:
    items: list[Action]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class ActionEvent:
    sequence: int
    type: str
    from_state: str | None
    to_state: str | None
    actor_type: str
    actor_id: str
    data: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Agent:
    id: uuid.UUID
    name: str
    created_at: datetime


def parse_action(body: dict[str, Any]) -> Action:
    return Action(
        id=uuid.UUID(body["id"]),
        name=body["name"],
        operation_key=body["operation_key"],
        agent_id=uuid.UUID(body["agent_id"]),
        resource=Resource(type=body["resource"]["type"], id=body["resource"]["id"]),
        input_fingerprint=body["input_fingerprint"],
        state=_state(body["state"]),
        state_reason=body.get("state_reason"),
        version=body["version"],
        created_at=datetime.fromisoformat(body["created_at"]),
        updated_at=datetime.fromisoformat(body["updated_at"]),
        input=body.get("input"),
    )


def parse_action_page(body: dict[str, Any]) -> ActionPage:
    return ActionPage([parse_action(item) for item in body["items"]], body["next_cursor"])


def parse_events(body: dict[str, Any]) -> list[ActionEvent]:
    return [
        ActionEvent(
            sequence=item["sequence"],
            type=item["type"],
            from_state=_state(item["from_state"]),
            to_state=_state(item["to_state"]),
            actor_type=item["actor"]["type"],
            actor_id=item["actor"]["id"],
            data=item["data"],
            created_at=datetime.fromisoformat(item["created_at"]),
        )
        for item in body["items"]
    ]


def parse_agents(body: dict[str, Any]) -> list[Agent]:
    return [
        Agent(
            id=uuid.UUID(item["id"]),
            name=item["name"],
            created_at=datetime.fromisoformat(item["created_at"]),
        )
        for item in body["items"]
    ]


def _state(value: str | None) -> Any:
    try:
        return ActionState(value) if value is not None else None
    except ValueError:
        return value
