"""Importing this package registers all ORM models on Base.metadata."""

from app.legacy.documents.models.document import Document
from app.legacy.documents.models.job import Job

__all__ = ["Document", "Job"]
