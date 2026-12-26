"""Password hashing with scrypt, at the cost OWASP recommends for 32 MiB."""

import base64
import hashlib
import hmac
import os
import secrets

_N, _R, _P = 2**15, 8, 3


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * r * (n + p + 2), dklen=32
    )


def hash_password(password: str) -> str:
    """Return a self-describing hash, so that the cost can be raised later."""
    salt = os.urandom(16)
    digest = _derive(password, salt, _N, _R, _P)
    encoded = [base64.b64encode(part).decode() for part in (salt, digest)]
    return f"scrypt${_N}${_R}${_P}${encoded[0]}${encoded[1]}"


def password_matches(password: str, stored: str) -> bool:
    _, n, r, p, salt, digest = stored.split("$")
    derived = _derive(password, base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(derived, base64.b64decode(digest))


# Compared against when the email is unknown, so both cases take equally long.
UNKNOWN_USER_HASH = hash_password(secrets.token_urlsafe(16))
