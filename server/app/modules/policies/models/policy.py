import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import Base


class Policy(Base):
    """The rules for one action name in one project."""

    __tablename__ = "policies"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    project_id: Mapped[uuid.UUID]
    action_name: Mapped[str] = mapped_column(String(200))
    current_version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["projects.tenant_id", "projects.id"],
            name="fk_policies_project",
        ),
        UniqueConstraint(
            "tenant_id", "project_id", "action_name", name="uq_policies_action_name"
        ),
        UniqueConstraint("tenant_id", "project_id", "id", name="uq_policies_scope"),
        CheckConstraint("current_version >= 1", name="ck_policies_current_version"),
    )


class PolicyVersion(Base):
    """One published set of rules. Insert only: never update or delete."""

    __tablename__ = "policy_versions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    project_id: Mapped[uuid.UUID]
    policy_id: Mapped[uuid.UUID]
    version: Mapped[int] = mapped_column(Integer)
    rules: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # Null when published with the admin command.
    created_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "policy_id"],
            ["policies.tenant_id", "policies.project_id", "policies.id"],
            name="fk_policy_versions_policy",
        ),
        ForeignKeyConstraint(["created_by"], ["users.id"], name="fk_policy_versions_user"),
        UniqueConstraint("policy_id", "version", name="uq_policy_versions_version"),
        UniqueConstraint("tenant_id", "project_id", "id", name="uq_policy_versions_scope"),
        CheckConstraint("version >= 1", name="ck_policy_versions_version"),
    )
