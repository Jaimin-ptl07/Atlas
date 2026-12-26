"""Check that a webhook request came from Atlas."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from typing import Any

from atlas import errors


def verify_webhook(
    body: bytes, signature: str, *, secret: str, tolerance_seconds: float = 300
) -> dict[str, Any]:
    """Return the event, or raise InvalidSignatureError.

    `body` is the request body exactly as received, and `signature` is the
    Atlas-Signature header. The same event can arrive more than once and out of
    order: ignore an `id` you have already handled.
    """
    match = re.fullmatch(r"t=(\d{1,12}),v1=([0-9a-f]{64})", signature)
    if match is None:
        raise errors.InvalidSignatureError("The signature is malformed")
    timestamp = match[1]
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    if not hmac.compare_digest(expected.hexdigest(), match[2]):
        raise errors.InvalidSignatureError("The signature does not match")
    if abs(time.time() - int(timestamp)) > tolerance_seconds:
        raise errors.InvalidSignatureError("The signature is too old")
    return json.loads(body)
