"""What Atlas keeps of an action's input (ADR-0015)."""

import re
from typing import Any

from app.modules.actions.domain.fingerprint import InvalidActionInputError

REDACTED = {"$atlas": "redacted"}

_POINTER = re.compile(r"(/([^~/]|~[01])*)*")
_INDEX = re.compile(r"0|[1-9][0-9]{0,8}")


def to_stored_input(action_input: dict[str, Any], sensitive_fields: list[str]) -> dict[str, Any]:
    """Copy the input, with each field named by a JSON Pointer replaced.

    A pointer that matches nothing is an error: ignoring a typo would store the
    value the caller meant to hide.
    """
    hidden = set()
    for position, pointer in enumerate(sensitive_fields):
        path = _resolve(action_input, pointer)
        if path is None:
            raise InvalidActionInputError(
                f"sensitive_fields[{position}] does not match a field of the input"
            )
        hidden.add(path)
    return _copy(action_input, (), hidden)


def _resolve(value: Any, pointer: str) -> tuple[str | int, ...] | None:
    if not _POINTER.fullmatch(pointer):
        return None
    path: list[str | int] = []
    for token in pointer.split("/")[1:]:
        key: str | int = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and _INDEX.fullmatch(token) and int(token) < len(value):
            key = int(token)
            value = value[key]
        else:
            return None
        path.append(key)
    return tuple(path)


def _copy(value: Any, path: tuple[str | int, ...], hidden: set[tuple[str | int, ...]]) -> Any:
    if path in hidden:
        return dict(REDACTED)
    if isinstance(value, dict):
        for key in value:
            _check_storable(key)
        return {key: _copy(item, (*path, key), hidden) for key, item in value.items()}
    if isinstance(value, list):
        return [_copy(item, (*path, index), hidden) for index, item in enumerate(value)]
    if isinstance(value, str):
        _check_storable(value)
    return value


def _check_storable(text: str) -> None:
    if "\x00" in text:  # PostgreSQL cannot store it
        raise InvalidActionInputError("the input contains a NUL character")
