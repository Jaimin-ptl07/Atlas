import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKeyConstraint,
    Index,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import Base


class ApprovalStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    # Used by a claim. An approval permits one attempt.
    CONSUMED = "CONSUMED"
    # Replaced or withdrawn: expired, policy changed, or the action was stopped.
    SUPERSEDED = "SUPERSEDED"


class Approval(Base):
    """One request for a person's decision, bound to exactly what they saw."""

    __tablename__ = "approvals"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    project_id: Mapped[uuid.UUID]
    action_id: Mapped[uuid.UUID]
    policy_version_id: Mapped[uuid.UUID]
    input_fingerprint: Mapped[str] = mapped_column(String(80))
    status: Mapped[ApprovalStatus] = mapped_column(
        Enum(
            ApprovalStatus,
            name="ck_approvals_status",
            native_enum=False,
            create_constraint=True,
            length=16,
        )
    )
    policy_reason: Mapped[str] = mapped_column(String(500))
    # PostgreSQL clock. Expiry is a comparison with it, not a status.
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[uuid.UUID | None]
    decision_reason: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "action_id"],
            ["actions.tenant_id", "actions.project_id", "actions.id"],
            name="fk_approvals_action",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "policy_version_id"],
            [
                "policy_versions.tenant_id",
                "policy_versions.project_id",
                "policy_versions.id",
            ],
            name="fk_approvals_policy_version",
        ),
        ForeignKeyConstraint(["decided_by"], ["users.id"], name="fk_approvals_user"),
        CheckConstraint(
            "(decided_at IS NULL) = (decided_by IS NULL)"
            " AND (status <> 'PENDING' OR decided_at IS NULL)"
            " AND (status NOT IN ('APPROVED', 'REJECTED', 'CONSUMED') OR decided_at IS NOT NULL)",
            name="ck_approvals_decision",
        ),
        Index(
            "uq_approvals_open",
            "action_id",
            unique=True,
            postgresql_where=text("status IN ('PENDING', 'APPROVED')"),
        ),
        Index("ix_approvals_requested", "tenant_id", "project_id", "requested_at", "id"),
    )
