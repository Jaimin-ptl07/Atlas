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

Measured on 27 December 2026 on a GitHub Actions runner, a small shared virtual machine:

Linux x86_64, 4 logical processors, Python 3.13.7, PostgreSQL 17.12. 2 API processes, 1 worker, and the callers share this machine.

Each caller sends its next request as soon as the last one is answered.

| Milliseconds | Samples | p50 | p95 | p99 | p95 target |
|---|---|---|---|---|---|
| All SDK calls for one action, 1 caller | 112 | 33.2 | 99.3 | 260.7 | 100 |
| One database commit, for comparison | 50 | 0.2 | 0.3 | 59.7 |  |
| Notice an expired lease (sweep every 1 s) | 5 | 987.0 | 988.5 | 988.5 |  |
| 4 callers: register, including policy | 541 | 20.9 | 59.5 | 153.2 | 150 |
| 4 callers: claim | 541 | 19.1 | 67.0 | 132.5 | 150 |
| 4 callers: report | 541 | 18.1 | 47.5 | 137.2 | 150 |
| 4 callers: wait for a pooled connection | 1623 | 0.0 | 0.0 | 0.0 |  |
| 4 callers: 162 requests per second | | | | | |
| 16 callers: register, including policy | 408 | 109.6 | 325.0 | 387.4 | 150 |
| 16 callers: claim | 408 | 109.8 | 301.7 | 404.9 | 150 |
| 16 callers: report | 408 | 99.6 | 230.6 | 342.2 | 150 |
| 16 callers: wait for a pooled connection | 1224 | 0.0 | 30.1 | 39.1 |  |
| 16 callers: 122 requests per second | | | | | |

- Policy: 6 microseconds to evaluate (p95).
- Outbox: 426 events per second to a local receiver, including the worker's start.
- Database: at most 17 connections; 0 of 381 samples saw a session waiting for a lock.
- Duplicate actions: 0. Every invariant held.

What this says:

- With 4 callers, every operation is well under its target of 150 ms, and the calls that the
  SDK makes for one action just meet theirs of 100 ms.
- Sixteen callers use all processors of this machine, so requests queue and miss the target.
  Add API processes on more processors to go further; the database was not the limit.
- The disk matters more than Atlas. On a laptop whose Docker disk needs 44 ms for a flush, and
  sometimes over 500 ms, no target was met. Check yours with `pg_test_fsync`.

These numbers are for comparison between versions. They do not predict your hardware.
