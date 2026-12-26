# Fingerprint input must be strict JSON without fractional numbers

The fingerprint covers the action name, resource, and input, in a versioned canonical JSON form. It rejects fractional numbers, large integers, and invalid Unicode instead of normalizing them.

We considered RFC 8785 (JCS), which accepts floats by fixing how they print. It is a standard, but it makes `2000` and `2000.0` equal, relies on binary floats for money, and needs a careful number formatter in every SDK. Rejecting them costs callers a string conversion and removes a class of false conflicts and silent matches.

## Consequences

- Amounts are strings or integer minor units.
- Loosening the rules later requires fingerprint version 2.
- A changed action name or resource under the same key is a conflict, not only changed input.
