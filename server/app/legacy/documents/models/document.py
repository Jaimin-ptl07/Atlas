from datetime import datetime
from enum import Enum

from sqlalchemy import BigInteger, DateTime, String, Text, func
from sqlalchemy import Enum as SaEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import Base


class DocumentStatus(str, Enum):
    """Document lifecycle — mirrors the outcome of its current stage."""

    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class Document(Base):
    """A single ingested document — the atom of Atlas' knowledge store."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Born processing on upload; the worker flips it with the Job's
    # terminal state. Migration backfills existing rows to 'ready'
    # (their content was supplied synchronously).
    status: Mapped[DocumentStatus] = mapped_column(
        SaEnum(
            DocumentStatus,
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda e: [member.value for member in e],
        ),
        default=DocumentStatus.PROCESSING,
        nullable=False,
    )
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    storage_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    # timestamptz (server-side UTC): the database, not Python, owns time truth
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
