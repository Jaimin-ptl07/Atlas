import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import Base


class ReceiptSource(StrEnum):
    # The process that ran the attempt.
    REPORT = "report"
    # A lookup at the provider, run by the application.
    LOOKUP = "lookup"
    OPERATOR = "operator"


class Effect(StrEnum):
    APPLIED = "applied"
    NOT_APPLIED = "not_applied"


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(
        kind,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=16,
        values_callable=lambda enum: [member.value for member in enum],
    )


class Receipt(Base):
    """Evidence of whether the effect happened. Insert only."""

    __tablename__ = "receipts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    project_id: Mapped[uuid.UUID]
    action_id: Mapped[uuid.UUID]
    source: Mapped[ReceiptSource] = mapped_column(_enum(ReceiptSource, "ck_receipts_source"))
    effect: Mapped[Effect] = mapped_column(_enum(Effect, "ck_receipts_effect"))
    # The provider's own ID for what it did.
    provider_reference: Mapped[str | None] = mapped_column(String(255))
    # In a person's words, or how absence was established.
    detail: Mapped[str | None] = mapped_column(String(500))
    attempt_id: Mapped[uuid.UUID | None]
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", name="fk_receipts_user")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "action_id"],
            ["actions.tenant_id", "actions.project_id", "actions.id"],
            name="fk_receipts_action",
        ),
        CheckConstraint(
            "(source = 'operator') = (recorded_by IS NOT NULL)", name="ck_receipts_recorded_by"
        ),
        CheckConstraint(
            "provider_reference IS NOT NULL OR detail IS NOT NULL", name="ck_receipts_evidence"
        ),
        Index("ix_receipts_action", "action_id", "created_at"),
        Index("uq_receipts_attempt", "attempt_id", unique=True),
    )
