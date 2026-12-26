import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import Base


class Webhook(Base):
    """Where a project's events go. Created next to the database, never through the API:
    a URL chosen by a tenant would let them reach the network Atlas runs in.
    """

    __tablename__ = "webhooks"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    project_id: Mapped[uuid.UUID]
    url: Mapped[str] = mapped_column(String(2000))
    # Not a hash: signing needs the secret itself.
    signing_secret: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["projects.tenant_id", "projects.id"],
            name="fk_webhooks_project",
        ),
        UniqueConstraint("tenant_id", "project_id", "id", name="uq_webhooks_scope"),
        CheckConstraint("url ~ '^https?://'", name="ck_webhooks_url"),
        Index("ix_webhooks_project", "project_id"),
    )
