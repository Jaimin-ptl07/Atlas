import pytest

import atlas
from atlas import ActionState
from atlas.models import parse_action
from tests.test_client import ACTION

EXPECTED = {
    "REQUESTED": atlas.ActionNotAuthorizedError,
    "NOT_APPLIED": atlas.ActionNotAuthorizedError,
    "DENIED": atlas.ActionDeniedError,
    "AWAITING_APPROVAL": atlas.ApprovalPendingError,
    "REJECTED": atlas.ActionRejectedError,
    "EXECUTING": atlas.ActionInProgressError,
    "SUCCEEDED": atlas.ActionAlreadySucceededError,
    "FAILED": atlas.ActionFailedError,
    "OUTCOME_UNKNOWN": atlas.OutcomeUnresolvedError,
    "RECONCILING": atlas.OutcomeUnresolvedError,
    "MANUAL_REVIEW": atlas.OutcomeUnresolvedError,
    "A_FUTURE_STATE": atlas.ActionNotRunnableError,
}


def test_only_authorized_passes():
    assert set(ActionState) - EXPECTED.keys() == {"AUTHORIZED"}
    parse_action(ACTION | {"state": "AUTHORIZED"}).ensure_authorized()


@pytest.mark.parametrize(("state", "error"), EXPECTED.items())
def test_every_other_state_raises(state, error):
    action = parse_action(ACTION | {"state": state, "state_reason": "Because."})
    with pytest.raises(atlas.ActionNotRunnableError) as caught:
        action.ensure_authorized()
    assert type(caught.value) is error
    assert caught.value.action is action
    assert f"{state} (Because.)" in str(caught.value)
