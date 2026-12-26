"""Input fingerprint, version 1 (docs/architecture/input-fingerprint.md).

A published contract: changing any rule here changes stored fingerprints, so
a change needs a new version, not an edit.
"""

import hashlib
import json
from typing import Any

FINGERPRINT_VERSION = 1
MAX_SAFE_INTEGER = 2**53 - 1
MAX_DEPTH = 32


class InvalidActionInputError(ValueError):
    """The input has no canonical form. Messages name the location, never the value."""


def _check(value: Any, path: str, depth: int) -> None:
    if depth > MAX_DEPTH:
        raise InvalidActionInputError(f"nesting is deeper than {MAX_DEPTH} levels")
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, str):
        _check_text(value, path)
    elif isinstance(value, int):
        if abs(value) > MAX_SAFE_INTEGER:
            raise InvalidActionInputError(
                f"{path}: integer is outside +/-(2^53 - 1); use a string"
            )
    elif isinstance(value, float):
        raise InvalidActionInputError(
            f"{path}: fractional numbers are not allowed; use a string or integer minor units"
        )
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _check(item, f"{path}[{index}]", depth + 1)
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise InvalidActionInputError(f"{path}: object keys must be strings")
            _check_text(key, f"{path} (key)")
            _check(item, f"{path}.{key}", depth + 1)
    else:
        raise InvalidActionInputError(
            f"{path}: {type(value).__name__} is not a JSON type"
        )


def _check_text(value: str, path: str) -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise InvalidActionInputError(f"{path}: text is not valid Unicode") from None


def canonicalize(value: Any) -> bytes:
    """Return the one byte sequence that represents this JSON value."""
    _check(value, "$", 0)
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def compute_fingerprint(
    *,
    action_name: str,
    resource_type: str,
    resource_id: str,
    action_input: dict[str, Any],
) -> str:
    """Hash everything that defines what the caller intends to do."""
    intent = {
        "action": action_name,
        "input": action_input,
        "resource": {"id": resource_id, "type": resource_type},
        "v": FINGERPRINT_VERSION,
    }
    return f"v{FINGERPRINT_VERSION}:{hashlib.sha256(canonicalize(intent)).hexdigest()}"
