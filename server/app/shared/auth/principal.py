import uuid
from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    """What a person may do in a project. Each role includes the ones before it."""

    DEVELOPER = "developer"  # read
    OPERATOR = "operator"  # decide approvals, resolve outcomes
    ADMINISTRATOR = "administrator"  # publish policies

    def includes(self, other: "Role") -> bool:
        order = list(Role)
        return order.index(self) >= order.index(other)


@dataclass(frozen=True, slots=True)
class Principal:
    """The verified caller. The only source of tenant and project scope.

    Either an application (`api_key_id`) or a person (`user_id` and `role`).
    """

    tenant_id: uuid.UUID
    project_id: uuid.UUID
    api_key_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    role: Role | None = None
