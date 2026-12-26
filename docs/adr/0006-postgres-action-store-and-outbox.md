# PostgreSQL is the action store and the outbox

Action state, its event, and any outbox record must commit atomically, so all three live in one PostgreSQL database. Workers poll the outbox with `FOR UPDATE SKIP LOCKED`.

For the action platform this reverses ADR-0001, which rejected Postgres-only polling in favour of Redis as transport. That choice was made for production realism; here a second system adds an operational dependency for self-hosters without improving correctness.

## Consequences

- The action core does not depend on Redis or SeaweedFS. They stay only for the legacy pipeline.
- Delivery is at-least-once, so consumers must be idempotent.
- Polling adds some latency. A broker needs a demonstrated requirement and a new ADR.
