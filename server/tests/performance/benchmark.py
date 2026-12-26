"""Measure Atlas with real processes and print a Markdown report. Takes under a minute.

From server/: uv run --with-editable ../packages/python-sdk python -m tests.performance.benchmark
"""

import argparse
import asyncio
import os
import platform
import sys
import threading
import time
import uuid

import httpx
from atlas import Atlas, Resource
from pydantic import TypeAdapter
from sqlalchemy import text

from app.modules.policies.evaluator import Facts, Rules, evaluate
from tests.support.stack import POLICY, Api, Stack, eventually, refund

APPLIED = {"outcome": "applied", "receipt": {"provider_reference": "re_1"}}
API_PROCESSES = 2
APPLICATION = "tests.performance.measured_api:app"


def percentile(values, percent):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, len(ordered) * percent // 100)]


def row(name, seconds, target=""):
    cells = [f"{percentile(seconds, p) * 1000:.1f}" for p in (50, 95, 99)]
    return f"| {name} | {len(seconds)} | {' | '.join(cells)} | {target} |"


async def callers(stack, apis, count, seconds):
    """`count` agents, each running one action after another."""
    times = {"register": [], "claim": [], "report": []}
    end = time.perf_counter() + seconds

    async def agent(number):
        base = apis[number % len(apis)].url
        async with httpx.AsyncClient(base_url=base, headers=stack.agent, timeout=30) as http:
            async def call(kind, path, body):
                started = time.perf_counter()
                reply = await http.post(path, json=body)
                times[kind].append(time.perf_counter() - started)
                reply.raise_for_status()
                return reply.json()

            while time.perf_counter() < end:
                action = await call("register", "/actions", refund())
                path = f"/actions/{action['id']}"
                claim = await call(
                    "claim", f"{path}/claims", {"claim_request_id": str(uuid.uuid4())}
                )
                await call(
                    "report",
                    f"{path}/attempts/{claim['attempt_id']}/outcomes",
                    APPLIED | {"fencing_token": claim["fencing_token"]},
                )

    await asyncio.gather(*(agent(number) for number in range(count)))
    return times


async def sdk_overhead(stack, api, seconds):
    """A whole protected action whose handler does nothing."""
    times = []
    end = time.perf_counter() + seconds
    key = stack.agent["Authorization"].removeprefix("Bearer ")
    async with Atlas(api.url.removesuffix("/api/v1"), api_key=key) as atlas:
        while time.perf_counter() < end:
            started = time.perf_counter()
            async with atlas.action(
                name="payments.refund",
                operation_key=uuid.uuid4().hex,
                agent="refund-bot",
                resource=Resource("invoice", "INV-104"),
                input={"amount": 1000},
            ) as attempt:
                attempt.mark_applied(provider_reference="re_1")
            times.append(time.perf_counter() - started)
    return times


class DatabaseWatch:
    """Samples connections, and sessions that wait for a lock."""

    QUERY = """
        SELECT count(*), count(*) FILTER (WHERE wait_event_type = 'Lock')
        FROM pg_stat_activity
        WHERE datname = current_database() AND pid <> pg_backend_pid()"""

    def __init__(self, stack):
        self.samples, self._stack, self._stop = [], stack, threading.Event()
        self._thread = threading.Thread(target=self._run)

    def _run(self):
        while not self._stop.wait(0.05):
            self.samples += self._stack.sql(self.QUERY)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        self._thread.join()


def policy_times():
    rules = TypeAdapter(Rules).validate_python(POLICY)
    facts = Facts("refund-bot", "invoice", "INV-104", {"amount": 5000})
    times = []
    for _ in range(5000):
        started = time.perf_counter()
        evaluate(rules, facts)
        times.append(time.perf_counter() - started)
    return times


def commit_times(stack):
    """What the disk costs. Every Atlas request that changes something waits for it."""
    stack.sql("CREATE TABLE probe (n int)")
    times = []
    for number in range(50):
        with stack.engine.connect() as connection:
            connection.execute(text("INSERT INTO probe VALUES (:n)"), {"n": number})
            started = time.perf_counter()
            connection.commit()
            times.append(time.perf_counter() - started)
    return times


def recovery(stack, http):
    """From the end of a dead agent's lease until everyone can see it."""
    times = []
    for _ in range(5):
        action = http.post("/actions", json=refund()).json()["id"]
        http.post(f"/actions/{action}/claims", json={"claim_request_id": str(uuid.uuid4())})
        stack.sql(
            "UPDATE action_attempts SET lease_expires_at = now() WHERE action_id = :id", id=action
        )
        started = time.perf_counter()
        eventually(lambda path=f"/actions/{action}": http.get(path).json()["state"] == "OUTCOME_UNKNOWN")
        times.append(time.perf_counter() - started)
    return times


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--callers", type=int, nargs="+", default=[4, 16])
    parser.add_argument("--seconds", type=float, default=10)
    options = parser.parse_args()

    # As in production, except for the lease sweep: 5 seconds there.
    with Stack(use_cable=False, durable=True, lease_sweep_seconds=1, outbox_poll_seconds=1) as stack:
        apis = [Api(stack, APPLICATION) for _ in range(API_PROCESSES)]
        for api in apis:
            api.wait_ready()
        asyncio.run(callers(stack, apis, 4, 2))  # warm up

        def pool_waits():
            return [
                wait for api in apis
                for wait in httpx.get(f"{api.url.removesuffix('/api/v1')}/pool-waits").json()
            ]

        one = asyncio.run(sdk_overhead(stack, apis[0], options.seconds / 2))
        pool_waits()
        loads = []
        with DatabaseWatch(stack) as watch:
            for count in options.callers:
                times = asyncio.run(callers(stack, apis, count, options.seconds))
                requests = sum(len(kind) for kind in times.values())
                loads.append(f"""\
{row(f"{count} callers: register, including policy", times["register"], "150")}
{row(f"{count} callers: claim", times["claim"], "150")}
{row(f"{count} callers: report", times["report"], "150")}
{row(f"{count} callers: wait for a pooled connection", pool_waits())}
| {count} callers: {requests / options.seconds:.0f} requests per second | | | | | |""")

        waiting = "SELECT count(*) FROM outbox_events WHERE status = 'PENDING'"
        [[queued]] = stack.sql(waiting)
        started = time.perf_counter()
        stack.start_worker()
        eventually(lambda: stack.sql(waiting) == [(0,)], 120)
        delivery = queued / (time.perf_counter() - started)
        with httpx.Client(base_url=apis[0].url, headers=stack.agent, timeout=30) as http:
            recovered = recovery(stack, http)

        commits = commit_times(stack)
        [[version]] = stack.sql("SHOW server_version")
        [[duplicates]] = stack.sql(
            "SELECT count(*) - count(DISTINCT (project_id, operation_key)) FROM actions"
        )
        stack.check_invariants()

    locked = [locks for _, locks in watch.samples]
    print(f"""\
{platform.system()} {platform.machine()}, {os.cpu_count()} logical processors, \
Python {sys.version.split()[0]}, PostgreSQL {version}. {API_PROCESSES} API processes, \
1 worker, and the callers share this machine.

Each caller sends its next request as soon as the last one is answered.

| Milliseconds | Samples | p50 | p95 | p99 | p95 target |
|---|---|---|---|---|---|
{row("All SDK calls for one action, 1 caller", one, "100")}
{row("One database commit, for comparison", commits)}
{row("Notice an expired lease (sweep every 1 s)", recovered)}
{chr(10).join(loads)}

- Policy: {1e6 * percentile(policy_times(), 95):.0f} microseconds to evaluate (p95).
- Outbox: {delivery:.0f} events per second to a local receiver, including the worker's start.
- Database: at most {max(count for count, _ in watch.samples)} connections; \
{sum(map(bool, locked))} of {len(locked)} samples saw a session waiting for a lock.
- Duplicate actions: {duplicates}. Every invariant held.""")


if __name__ == "__main__":
    main()
