"""Logical business operations: identity, input fingerprint, and lifecycle state.
"""

from app.modules.actions.api import router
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
from app.modules.actions.models import Action
from app.modules.actions.service import ActionNotFoundError, ActionService
from app.modules.actions.transitions import lock_action, transition_action

__all__ = [
    "TERMINAL_STATES",
    "Action",
    "ActionNotFoundError",
    "ActionService",
    "ActionState",
    "IllegalTransitionError",
    "InvalidActionInputError",
    "compute_fingerprint",
    "ensure_transition",
    "lock_action",
    "router",
    "transition_action",
]
