"""The /api/v1 error envelope (docs/api/action-api.md)."""

from app.shared.errors.api_error import ApiError
from app.shared.errors.handlers import install_error_handlers

__all__ = ["ApiError", "install_error_handlers"]
