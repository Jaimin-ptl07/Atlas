"""Deterministic policy rules (docs/architecture/policies.md).

Anything the rules cannot decide is a denial: no policy, no matching rule, or a
condition on a field that is missing, hidden, or of another type.
"""

import operator
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from app.shared.json_pointer import child, split_pointer
from app.shared.redaction import REDACTED
from app.shared.validation import Text

MAX_SAFE_INTEGER = 2**53 - 1


class Decision(StrEnum):
    ALLOW = "allow"
    REQUIRE_APPROVAL = "require_approval"
    DENY = "deny"


Integer = Annotated[StrictInt, Field(ge=-MAX_SAFE_INTEGER, le=MAX_SAFE_INTEGER)]
ShortText = Annotated[StrictStr, Field(max_length=500)]
Scalar = StrictBool | Integer | ShortText
Operator = Literal["eq", "ne", "lt", "lte", "gt", "gte", "in", "exists"]

_COMPARE = {
    "eq": operator.eq,
    "ne": operator.ne,
    "lt": operator.lt,
    "lte": operator.le,
    "gt": operator.gt,
    "gte": operator.ge,
}
_ORDERED = ("lt", "lte", "gt", "gte")


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    field: Annotated[Text, Field(max_length=500)]
    op: Operator
    value: Scalar | Annotated[list[Scalar], Field(min_length=1, max_length=100)]

    @field_validator("field")
    @classmethod
    def _known_field(cls, field: str) -> str:
        tokens = split_pointer(field)
        if tokens and (
            tokens in (["agent"], ["resource", "type"], ["resource", "id"])
            or (tokens[0] == "input" and len(tokens) > 1)
        ):
            return field
        raise ValueError("must be /agent, /resource/type, /resource/id, or /input/...")

    @model_validator(mode="after")
    def _value_fits_operator(self) -> Self:
        if (self.op == "in") != isinstance(self.value, list):
            raise ValueError("a list value goes with the operator 'in', and only with it")
        if self.op in _ORDERED and type(self.value) is not int:
            raise ValueError(f"'{self.op}' compares integers only")
        if self.op == "exists" and type(self.value) is not bool:
            raise ValueError("'exists' needs true or false")
        return self


class Rule(BaseModel):
    """Applies when every condition holds. No conditions means always."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    when: Annotated[list[Condition], Field(max_length=20)] = []
    decision: Decision
    reason: Annotated[Text, Field(min_length=1, max_length=200)]
    approval_ttl_seconds: Annotated[int, Field(ge=60, le=30 * 86400)] = 86400


Rules = Annotated[list[Rule], Field(max_length=100)]


@dataclass(frozen=True, slots=True)
class Facts:
    agent: str
    resource_type: str
    resource_id: str
    stored_input: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Verdict:
    decision: Decision
    reason: str
    approval_ttl_seconds: int = 0


class _Undecidable(Exception):
    pass


def evaluate(rules: list[Rule], facts: Facts) -> Verdict:
    """Return the decision of the first rule that applies."""
    document = {
        "agent": facts.agent,
        "resource": {"type": facts.resource_type, "id": facts.resource_id},
        "input": facts.stored_input,
    }
    try:
        for rule in rules:
            if all(_holds(condition, document) for condition in rule.when):
                return Verdict(rule.decision, rule.reason, rule.approval_ttl_seconds)
    except _Undecidable as exc:
        return Verdict(Decision.DENY, str(exc))
    return Verdict(Decision.DENY, "No rule of the policy applies to this action.")


def _holds(condition: Condition, document: dict[str, Any]) -> bool:
    found, actual = _look_up(condition.field, document)
    if condition.op == "exists":
        return found == condition.value
    if not found:
        raise _Undecidable(f"The policy needs {condition.field}, which is missing.")
    if actual == REDACTED:
        raise _Undecidable(f"The policy needs {condition.field}, which is hidden.")
    wanted = condition.value if isinstance(condition.value, list) else [condition.value]
    same_type = [value for value in wanted if type(value) is type(actual)]
    if not same_type:
        raise _Undecidable(f"The policy needs {condition.field}, which has another type.")
    if condition.op == "in":
        return actual in same_type
    return _COMPARE[condition.op](actual, same_type[0])


def _look_up(pointer: str, document: dict[str, Any]) -> tuple[bool, Any]:
    value: Any = document
    for token in split_pointer(pointer) or []:
        if value == REDACTED:
            raise _Undecidable(f"The policy needs {pointer}, which is hidden.")
        found = child(value, token)
        if found is None:
            return False, None
        value = found[1]
    return True, value
