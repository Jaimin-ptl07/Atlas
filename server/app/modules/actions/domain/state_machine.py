"""Which action state changes are legal (docs/architecture/action-lifecycle.md).

This answers "may this state follow that one?". The conditions attached to a
transition, such as fresh policy, evidence, or operator permission, belong to
the service that performs it.
"""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType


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


_S = ActionState

ALLOWED_TRANSITIONS: Mapping[ActionState, frozenset[ActionState]] = MappingProxyType(
    {
        _S.REQUESTED: frozenset({_S.DENIED, _S.AWAITING_APPROVAL, _S.AUTHORIZED}),
        _S.AWAITING_APPROVAL: frozenset(
            {_S.REJECTED, _S.DENIED, _S.AUTHORIZED, _S.MANUAL_REVIEW}
        ),
        _S.AUTHORIZED: frozenset(
            {_S.EXECUTING, _S.DENIED, _S.AWAITING_APPROVAL, _S.MANUAL_REVIEW}
        ),
        _S.EXECUTING: frozenset(
            {_S.SUCCEEDED, _S.FAILED, _S.NOT_APPLIED, _S.OUTCOME_UNKNOWN}
        ),
        # Never straight back to AUTHORIZED: reconcile before any retry.
        _S.OUTCOME_UNKNOWN: frozenset({_S.RECONCILING}),
        _S.RECONCILING: frozenset(
            {_S.SUCCEEDED, _S.NOT_APPLIED, _S.OUTCOME_UNKNOWN, _S.MANUAL_REVIEW}
        ),
        # MANUAL_REVIEW when late evidence says an earlier attempt was applied.
        _S.NOT_APPLIED: frozenset(
            {_S.AUTHORIZED, _S.AWAITING_APPROVAL, _S.DENIED, _S.MANUAL_REVIEW}
        ),
        _S.MANUAL_REVIEW: frozenset({_S.SUCCEEDED, _S.NOT_APPLIED}),
        _S.SUCCEEDED: frozenset(),
        _S.FAILED: frozenset(),
        _S.DENIED: frozenset(),
        _S.REJECTED: frozenset(),
    }
)

TERMINAL_STATES = frozenset(
    state for state, targets in ALLOWED_TRANSITIONS.items() if not targets
)


class IllegalTransitionError(Exception):
    def __init__(self, current: ActionState, target: ActionState) -> None:
        super().__init__(f"Action cannot move from {current} to {target}")
        self.current = current
        self.target = target


def ensure_transition(current: ActionState, target: ActionState) -> None:
    """Raise IllegalTransitionError unless ``current -> target`` is allowed."""
    if target not in ALLOWED_TRANSITIONS[current]:
        raise IllegalTransitionError(current, target)
