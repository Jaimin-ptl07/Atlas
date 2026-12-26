"""JSON Pointer (RFC 6901), for naming fields of an action's input."""

import re
from typing import Any

_POINTER = re.compile(r"(/([^~/]|~[01])*)*")
_INDEX = re.compile(r"0|[1-9][0-9]{0,8}")


def split_pointer(pointer: str) -> list[str] | None:
    """Return the unescaped tokens, or None if the pointer is malformed."""
    if not _POINTER.fullmatch(pointer):
        return None
    return [token.replace("~1", "/").replace("~0", "~") for token in pointer.split("/")[1:]]


def child(value: Any, token: str) -> tuple[str | int, Any] | None:
    """Follow one token. Returns the key and the value there, or None if absent."""
    if isinstance(value, dict) and token in value:
        return token, value[token]
    if isinstance(value, list) and _INDEX.fullmatch(token) and int(token) < len(value):
        return int(token), value[int(token)]
    return None
