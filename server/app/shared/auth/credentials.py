"""API keys (``atlas_<id>_<secret>``) and sessions (``atlas_session_<id>_<secret>``).

The ID finds the row and may be logged; the secret may not. The secret has 256
random bits, so a fast hash is enough: there is nothing to guess. Passwords are
different, see passwords.py.
"""

import hashlib
import hmac
import re
import secrets
import uuid

_KEY = re.compile(r"atlas_([0-9a-f]{32})_([A-Za-z0-9_-]{43})")
_SESSION = re.compile(r"atlas_session_([0-9a-f]{32})_([A-Za-z0-9_-]{43})")


def generate_api_key() -> tuple[uuid.UUID, str, str]:
    """Return the key ID, the full key to show once, and the hash to store."""
    return _generate("atlas")


def generate_session_token() -> tuple[uuid.UUID, str, str]:
    return _generate("atlas_session")


def parse_api_key(value: str) -> tuple[uuid.UUID, str] | None:
    return _parse(_KEY, value)


def parse_session_token(value: str) -> tuple[uuid.UUID, str] | None:
    return _parse(_SESSION, value)


def secret_matches(secret: str, secret_hash: str) -> bool:
    return hmac.compare_digest(_hash(secret), secret_hash)


def _generate(prefix: str) -> tuple[uuid.UUID, str, str]:
    row_id, secret = uuid.uuid4(), secrets.token_urlsafe(32)
    return row_id, f"{prefix}_{row_id.hex}_{secret}", _hash(secret)


def _parse(pattern: re.Pattern[str], value: str) -> tuple[uuid.UUID, str] | None:
    match = pattern.fullmatch(value)
    return (uuid.UUID(match[1]), match[2]) if match else None


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()
