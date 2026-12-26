"""API key format: ``atlas_<key id>_<secret>``.

The ID finds the row and may be logged; the secret may not. The secret has 256
random bits, so a fast hash is enough: there is nothing to guess.
"""

import hashlib
import hmac
import re
import secrets
import uuid

_KEY = re.compile(r"atlas_([0-9a-f]{32})_([A-Za-z0-9_-]{43})")


def generate_api_key() -> tuple[uuid.UUID, str, str]:
    """Return the key ID, the full key to show once, and the hash to store."""
    key_id = uuid.uuid4()
    secret = secrets.token_urlsafe(32)
    return key_id, f"atlas_{key_id.hex}_{secret}", hash_secret(secret)


def parse_api_key(value: str) -> tuple[uuid.UUID, str] | None:
    match = _KEY.fullmatch(value)
    return (uuid.UUID(match[1]), match[2]) if match else None


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def secret_matches(secret: str, secret_hash: str) -> bool:
    return hmac.compare_digest(hash_secret(secret), secret_hash)
