# Ambiguity never returns to execution directly

The state machine lets an action execute again only after `NOT_APPLIED`, and only through a fresh policy decision. When a lease expires, the Atlas worker records `OUTCOME_UNKNOWN`. It does not hand the action to another worker, which is what lease-based job queues, including our legacy pipeline, normally do: a dead worker may already have called the provider.

Reports from superseded attempts are stored as evidence, but only reconciliation may use them to change state.

## Consequences

- A crash before the provider call also needs reconciliation, because Atlas cannot tell it from a crash after.
- `FAILED` is terminal. A known non-application worth retrying is `NOT_APPLIED`.
- Terminal actions keep their operation key, so a corrected request needs a new one.
- The full table is in `docs/architecture/action-lifecycle.md`.
