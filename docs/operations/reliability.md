# Reliability and performance

What is tested when things go wrong, and how fast Atlas is.

## Run it

From `server/`, with PostgreSQL running. Each run makes and removes its own database.

```bash
uv run pytest tests/concurrency
uv run pytest tests/fault_injection
uv run --with-editable ../packages/python-sdk python -m tests.performance.benchmark
```

The first two start real API and worker processes and really kill them. CI runs all three; the
benchmark's report is on the summary page of each run.

## Failures

After every test, queries check that each action matches its events, that no event is missing
or unqueued, and that nothing is stuck without someone responsible for it
(`INVARIANTS` in `tests/support/stack.py`).

| Failure | What must hold | Test |
|---|---|---|
| API dies just before or after any commit | All of the change is saved or none, and repeating the request is safe | `fault_injection/test_crashes.py` |
| API dies after handing out a lookup | The lookup is taken back | same |
| Atlas is down when the outcome is reported | The report settles it afterwards | same |
| Database goes away before a claim | 503, nothing claimed, recovery without a restart | same |
| Worker dies while sending an event | The event is sent again with the same ID | same |
| Agent dies after the provider paid | Never paid again | `examples/customer-support-agent/tests` |
| The provider's answer is lost | Unknown, then settled by a lookup | same |
| A stale agent reports after a new claim | Its report cannot replace the new attempt's | `integration/test_attempts_api.py` |
| Approval expires, or the policy changes, before the claim | No claim | `integration/test_authorization_api.py` |
| All of the above at random for 20 seconds | Each refund is paid exactly once, and each event arrives | `fault_injection/test_chaos.py` |

In the last test the provider has no duplicate protection of its own. It depends on two
promises that applications make: they do not start after their lease has ended, and
`absence_proven_after` is long enough.

## Simultaneous callers

`tests/concurrency` uses two API processes and three workers: up to 100 identical
registrations, 100 claims for one action, 20 opposing decisions, leases that expire while
outcomes are reported, and workers competing for events. Each has exactly one winner.

## Performance

Every change waits until PostgreSQL has written it to disk, so the disk usually decides the
latency. The report includes the time of one commit for that reason.

Measured on 27 December 2026 on a developer's laptop that was also in use, in Docker, with the
database **in memory**. This shows the cost of Atlas itself:

Linux x86_64, 8 logical processors, Python 3.13.18, PostgreSQL 17.11. 2 API processes, 1 worker, and the callers share this machine.

Each caller sends its next request as soon as the last one is answered.

| Milliseconds | Samples | p50 | p95 | p99 | p95 target |
|---|---|---|---|---|---|
| All SDK calls for one action, 1 caller | 75 | 64.6 | 124.2 | 148.7 | 100 |
| One database commit, for comparison | 50 | 0.1 | 0.2 | 0.2 |  |
| Notice an expired lease (sweep every 1 s) | 5 | 974.1 | 1013.7 | 1013.7 |  |
| 4 callers: register, including policy | 311 | 45.3 | 65.9 | 108.9 | 150 |
| 4 callers: claim | 311 | 41.5 | 60.0 | 97.6 | 150 |
| 4 callers: report | 311 | 37.6 | 56.1 | 75.3 | 150 |
| 4 callers: wait for a pooled connection | 933 | 0.0 | 0.0 | 0.0 |  |
| 4 callers: 93 requests per second | | | | | |
| 16 callers: register, including policy | 270 | 205.0 | 434.8 | 498.4 | 150 |
| 16 callers: claim | 270 | 197.3 | 265.3 | 323.6 | 150 |
| 16 callers: report | 270 | 187.4 | 242.3 | 344.7 | 150 |
| 16 callers: wait for a pooled connection | 810 | 0.0 | 0.0 | 62.6 |  |
| 16 callers: 81 requests per second | | | | | |

- Policy: 13 microseconds to evaluate (p95).
- Outbox: 203 events per second to a local receiver, including the worker's start.
- Database: at most 17 connections; 0 of 378 samples saw a session waiting for a lock.
- Duplicate actions: 0. Every invariant held.

What this says:

- With 4 callers, every operation is well under the target of 150 ms. Sixteen callers use all
  of this machine's processors, so requests queue and miss it. Add API processes on more
  processors to go further; the database was not the limit.
- The SDK target of 100 ms is borderline here: another run had a p95 of 77 ms.
- With the database on this laptop's Docker disk, where one flush takes 44 ms and sometimes
  over 500 ms, no target is met. Use a disk with fast flushes, and check yours with
  `pg_test_fsync`.

These numbers are for comparison between versions. They do not predict your hardware.
