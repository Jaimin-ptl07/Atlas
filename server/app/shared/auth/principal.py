import uuid
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Principal:
    """The verified caller. The only source of tenant and project scope."""

    tenant_id: uuid.UUID
    project_id: uuid.UUID
    api_key_id: uuid.UUID
