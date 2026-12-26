"""Refunds while API processes, workers, agents, and the database keep failing.

The provider has no idempotency of its own here, so only Atlas prevents a second payment.
"""

import random
import threading
import time
import uuid
from collections import Counter

import httpx

from tests.support.stack import Api, Stack, eventually, refund

SECONDS_OF_CHAOS = 20
# Longer than an agent with a valid lease can take to reach the provider.
ABSENCE_PROVEN_AFTER = 4


class AgentDied(Exception):
    pass


class World:
    def __init__(self, stack, apis):
        self.stack, self.apis = stack, apis
        self.paid = Counter()
        self.actions = set()
        self.calm = threading.Event()
        self.done = threading.Event()
        self.failures = []

    def call(self, http, path, body):
        """What the SDK does: repeat the same request until Atlas answers."""
        while not self.done.is_set():
            api = random.choice(self.apis)
            try:
                reply = http.post(f"{api.url}{path}", json=body)
            except httpx.TransportError:
                time.sleep(0.05)
                continue
            if reply.status_code != 503:
                assert reply.status_code < 500, reply.text
                return reply
            time.sleep(0.05)
        raise AgentDied

    def work(self, seed):
        dice = random.Random(seed)
        with httpx.Client(headers=self.stack.agent, timeout=5) as http:
            while not self.calm.is_set():
                body = refund()
                for _ in range(100):  # the agent keeps asking until it is done
                    try:
                        if self.try_refund(http, body, dice):
                            break
                    except AgentDied:
                        pass  # another agent takes over the same case
                    if self.done.wait(0.3):
                        return

    def try_refund(self, http, body, dice):
        action = self.call(http, "/actions", body).json()
        self.actions.add(action["id"])
        if action["state"] != "AUTHORIZED":
            return action["state"] == "SUCCEEDED"
        asked_at = time.monotonic()
        path = f"/actions/{action['id']}"
        claim = self.call(http, f"{path}/claims", {"claim_request_id": str(uuid.uuid4())})
        if claim.status_code >= 400:
            return False
        claim = claim.json()
        if time.monotonic() > asked_at + claim["lease_seconds"]:
            return False
        fate = dice.random()
        if fate < 0.1:
            raise AgentDied  # before the call
        lost = fate < 0.2
        if not lost:
            self.paid[action["id"]] += 1
        if fate > 0.9:
            raise AgentDied  # after the call
        outcome = (
            {"outcome": "unknown", "reason": "timeout"}
            if lost or fate > 0.8
            else {"outcome": "applied", "receipt": {"provider_reference": "re_1"}}
        )
        self.call(
            http,
            f"{path}/attempts/{claim['attempt_id']}/outcomes",
            outcome | {"fencing_token": claim["fencing_token"]},
        )
        return False  # ask Atlas what became of it

    def look_up(self):
        names = {"action_names": ["payments.refund"]}
        with httpx.Client(headers=self.stack.agent, timeout=5) as http:
            while not self.done.wait(0.02):
                try:
                    task = self.call(http, "/reconciliation/lookups", names).json()["lookup"]
                    if task is None:
                        continue
                    answer = (
                        {"result": "found", "provider_reference": "re_1"}
                        if self.paid[task["action"]["id"]]
                        else {
                            "result": "not_found",
                            "absence_proven_after_seconds": ABSENCE_PROVEN_AFTER,
                        }
                    )
                    self.call(
                        http,
                        f"/reconciliation/lookups/{task['request_id']}/answers",
                        answer | {"lookup_number": task["lookup_number"]},
                    )
                except AgentDied:
                    return

    def guard(self, function, *arguments):
        try:
            function(*arguments)
        except Exception as error:  # noqa: BLE001 - shown by the test
            self.failures.append(repr(error))


def test_no_refund_is_paid_twice_or_forgotten():
    seed = random.randrange(10**6)
    print(f"seed {seed}")  # shown when the test fails
    dice = random.Random(seed)
    with Stack(attempt_lease_seconds=2, lookup_lease_seconds=2) as stack:
        world = World(stack, [Api(stack) for _ in range(3)])
        for api in world.apis:
            api.wait_ready()
        workers = [stack.start_worker(), stack.start_worker()]
        threads = [
            threading.Thread(target=world.guard, args=(world.work, seed + n)) for n in range(24)
        ] + [threading.Thread(target=world.guard, args=(world.look_up,)) for _ in range(2)]
        for thread in threads:
            thread.start()

        kills = Counter()
        end = time.monotonic() + SECONDS_OF_CHAOS
        while time.monotonic() < end:
            time.sleep(dice.uniform(0.3, 1.2))
            victim = dice.choice(["api", "api", "worker", "database"])
            kills[victim] += 1
            if victim == "api":
                api = dice.choice(world.apis)
                api.process.kill()
                api.process.wait()
                api.start()
            elif victim == "worker":
                workers[0].kill()
                workers = [workers[1], stack.start_worker()]
            else:
                stack.cable.pull()
                time.sleep(dice.uniform(0.05, 0.6))
                stack.cable.plug_in()
        world.calm.set()

        unfinished = "SELECT count(*) FROM actions WHERE state <> 'SUCCEEDED'"
        waiting = "SELECT count(*) FROM outbox_events WHERE status <> 'DELIVERED'"
        try:
            eventually(lambda: stack.sql(unfinished) == [(0,)] or world.failures, 90)
        finally:
            world.done.set()
        for thread in threads:
            thread.join()
        assert world.failures == []

        print(f"{len(world.actions)} refunds, failures: {dict(kills)}")
        assert len(world.actions) >= 20
        assert world.paid == Counter(world.actions)  # each exactly once
        [[saved]] = stack.sql("SELECT count(*) FROM actions")
        assert saved == len(world.actions)
        stack.check_invariants()

        stack.sql("UPDATE outbox_events SET next_try_at = now() WHERE status = 'PENDING'")
        eventually(lambda: stack.sql(waiting) == [(0,)])
        sent = {str(event) for (event,) in stack.sql("SELECT id FROM action_events")}
        assert {event["id"] for event in stack.receiver.events} == sent
