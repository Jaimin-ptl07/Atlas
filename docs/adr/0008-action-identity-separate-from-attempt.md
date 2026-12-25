# Action identity is separate from attempt identity

`action_id` names one logical operation and survives retries; `attempt_id` names one execution. Callers supply an operation key, unique in the database per tenant and project. Reusing a key with a different input fingerprint is a conflict, never a silent replay.

## Consequences

- The provider idempotency key derives from the action, not the attempt.
- Input canonicalization is a versioned contract, because changing it changes fingerprints.
- The legacy `Job` model combines both identities and must not be reused as `Action`.
