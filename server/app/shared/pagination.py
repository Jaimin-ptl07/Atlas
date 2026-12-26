"""Opaque cursors for lists ordered by creation time and ID, newest first."""

import base64
import uuid
from datetime import datetime

from app.shared.errors import ApiError

Position = tuple[datetime, uuid.UUID]


def encode_cursor(position: Position) -> str:
    created_at, row_id = position
    return base64.urlsafe_b64encode(f"{created_at.isoformat()}|{row_id}".encode()).decode()


def decode_cursor(cursor: str | None) -> Position | None:
    if cursor is None:
        return None
    try:
        created_at, _, row_id = base64.urlsafe_b64decode(cursor).decode().partition("|")
        position = datetime.fromisoformat(created_at), uuid.UUID(row_id)
        if position[0].tzinfo is None:
            raise ValueError("cursor time has no zone")
    except ValueError:
        raise ApiError(422, "INVALID_REQUEST", "The cursor is not valid.") from None
    return position
