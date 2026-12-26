# Input fingerprint, version 1

The fingerprint detects a changed intent under a reused operation key. The server
computes it; `server/app/modules/actions/domain/fingerprint.py` is the reference.

## What it covers

```json
{"action": "<name>", "input": {}, "resource": {"id": "<id>", "type": "<type>"}, "v": 1}
```

The agent, policy, timestamps, and trace IDs are not part of it. Callers must keep
volatile values out of `input`, or a repeat becomes a conflict.

## Canonical form

UTF-8 JSON with no whitespace, and:

- Object keys sorted by Unicode code point.
- Array order kept.
- Only `"`, `\`, and control characters escaped, using `\b \t \n \f \r` or `\u00xx`.
- Text not normalized: composed and decomposed `é` differ.
- `null` differs from a missing key.

Rejected, because implementations would disagree on them:

- Any fractional number, including `2000.0`. Send `"20.50"` or integer minor units.
- Integers outside ±(2^53 − 1). Send a string.
- Invalid Unicode, and more than 32 levels of nesting.

The fingerprint is `v1:` followed by the lowercase hex SHA-256 of those bytes.

## Test vector

```text
{"action":"payments.refund","input":{"amount":2000,"currency":"EUR"},"resource":{"id":"INV-104","type":"invoice"},"v":1}
v1:93d66907f818654d6bcb86fe777feced042719c0027638ffe053c9f22d9e7099
```

## Changing it

Rules are never edited in place. A new version gets a new prefix, and a repeated
request is compared using the version stored on the existing action.

A fingerprint does not hide its input: small inputs, such as an amount, can be
guessed and checked. Treat it as sensitive as the input itself.
