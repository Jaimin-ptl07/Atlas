"""Logical business operations: identity, input fingerprint, and lifecycle state.
"""

from app.modules.actions.api import router
from app.modules.actions.authorization import (
    ApprovalClosedError,
    ApprovalNotFoundError,
    ApprovalSupersededError,
    authorize_claim,
    decide_approval,
    refresh_authorization,
)
from app.modules.actions.domain.fingerprint import (
    InvalidActionInputError,
    compute_fingerprint,
)
from app.modules.actions.domain.state_machine import (
    TERMINAL_STATES,
    ActionState,
    IllegalTransitionError,
    ensure_transition,
)
from app.modules.actions.models import Action, provider_idempotency_key
from app.modules.actions.repository import count_actions, get_actions
from app.modules.actions.schemas import ActionDetail, ActionSummary
from app.modules.actions.service import ActionNotFoundError, ActionService
from app.modules.actions.transitions import lock_action, transition_action

__all__ = [
    "TERMINAL_STATES",
    "Action",
    "ActionDetail",
    "ActionNotFoundError",
    "ActionService",
    "ActionState",
    "ActionSummary",
    "ApprovalClosedError",
    "ApprovalNotFoundError",
    "ApprovalSupersededError",
    "IllegalTransitionError",
    "InvalidActionInputError",
    "authorize_claim",
    "compute_fingerprint",
    "count_actions",
    "decide_approval",
    "ensure_transition",
    "get_actions",
    "lock_action",
    "provider_idempotency_key",
    "refresh_authorization",
    "router",
    "transition_action",
]
