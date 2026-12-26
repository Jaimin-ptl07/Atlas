"""Append-only action event journal and audit queries.

Writing and querying events arrive in week 3 of the blueprint roadmap.
"""

from app.modules.audit.models import ActionEvent

__all__ = ["ActionEvent"]
