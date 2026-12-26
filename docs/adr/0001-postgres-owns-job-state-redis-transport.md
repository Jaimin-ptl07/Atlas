# Postgres owns job state; Redis is transport only

> **Scope:** legacy document pipeline only (ADR-0012). For the action platform, ADR-0006 decides differently.

M4 introduces a queue for async document processing. Frameworks like ARQ or Celery keep job records inside Redis, which would turn our Postgres `jobs` table into a downstream mirror. We decided the `jobs` table stays the single source of truth for status, attempts, leases, and errors; Redis carries only job-id wake-up messages, and a sweeper re-pushes due queued jobs so correctness never depends on Redis being alive.

## Considered Options

- **ARQ** — rejected: Redis would own job state; durability and the M3 idempotency design center on Postgres.
- **Celery** — rejected: sync-first, poor fit for the all-async stack.
- **Postgres-only `SKIP LOCKED`, no Redis** — rejected: we wanted a real broker in the stack for production realism.

## Consequences

- Delivery is at-least-once; handlers must tolerate re-running.
- A small custom worker loop instead of framework-provided retries.
- The transport stays swappable (SQS, Pub/Sub) behind a thin enqueue/consume seam.
