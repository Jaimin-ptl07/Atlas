"""The permitted transitions, written out separately from the implementation."""

import itertools

import pytest

from app.modules.actions import (
    TERMINAL_STATES,
    ActionState,
    IllegalTransitionError,
    ensure_transition,
)

PERMITTED = {
    tuple(line.split(" -> "))
    for line in """\
REQUESTED -> DENIED
REQUESTED -> AWAITING_APPROVAL
REQUESTED -> AUTHORIZED
AWAITING_APPROVAL -> REJECTED
AWAITING_APPROVAL -> DENIED
AWAITING_APPROVAL -> AUTHORIZED
AWAITING_APPROVAL -> MANUAL_REVIEW
AUTHORIZED -> EXECUTING
AUTHORIZED -> DENIED
AUTHORIZED -> AWAITING_APPROVAL
AUTHORIZED -> MANUAL_REVIEW
EXECUTING -> SUCCEEDED
EXECUTING -> FAILED
EXECUTING -> NOT_APPLIED
EXECUTING -> OUTCOME_UNKNOWN
OUTCOME_UNKNOWN -> RECONCILING
RECONCILING -> SUCCEEDED
RECONCILING -> NOT_APPLIED
RECONCILING -> OUTCOME_UNKNOWN
RECONCILING -> MANUAL_REVIEW
NOT_APPLIED -> AUTHORIZED
NOT_APPLIED -> AWAITING_APPROVAL
NOT_APPLIED -> DENIED
NOT_APPLIED -> MANUAL_REVIEW
MANUAL_REVIEW -> SUCCEEDED
MANUAL_REVIEW -> NOT_APPLIED""".splitlines()
}


@pytest.mark.parametrize(
    ("current", "target"), list(itertools.product(ActionState, repeat=2))
)
def test_every_pair_of_states(current, target):
    if (current.value, target.value) in PERMITTED:
        ensure_transition(current, target)
    else:
        with pytest.raises(IllegalTransitionError) as caught:
            ensure_transition(current, target)
        assert (caught.value.current, caught.value.target) == (current, target)


def test_terminal_states():
    assert TERMINAL_STATES == {
        ActionState.SUCCEEDED,
        ActionState.FAILED,
        ActionState.DENIED,
        ActionState.REJECTED,
    }


def test_unknown_outcome_cannot_execute_again_without_non_application():
    """Every route from OUTCOME_UNKNOWN back to EXECUTING passes NOT_APPLIED."""
    reachable, pending = set(), [ActionState.OUTCOME_UNKNOWN]
    while pending:
        state = pending.pop()
        if state in reachable or state is ActionState.NOT_APPLIED:
            continue
        reachable.add(state)
        pending += [t for t in ActionState if (state.value, t.value) in PERMITTED]
    assert ActionState.EXECUTING not in reachable
