"""Run with scripts/with-atlas.sh scripts/example-test.sh from the repository root."""

import asyncio
import os
import sqlite3
import sys
import uuid

import httpx
import pytest
from correction import Correction, Fields, ValueChangedError, correct

import atlas
from atlas import Atlas

ENDPOINT = os.environ.get("ATLAS_TEST_ENDPOINT", "")
pytestmark = pytest.mark.skipif(not ENDPOINT, reason="ATLAS_TEST_ENDPOINT is not set")


def connect():
    return Atlas(ENDPOINT, api_key=os.environ["ATLAS_TEST_API_KEY"])


@pytest.fixture
async def client():
    async with connect() as client:
        yield client


@pytest.fixture
def path(tmp_path):
    path = str(tmp_path / "fields.db")
    Fields(path)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO financial_fields VALUES ('revenue-2025', '1240')")
    db.close()
    return path


def correction(number=None):
    return Correction(
        id=number or uuid.uuid4().hex,
        field="revenue-2025",
        old_value="1240",
        new_value="1420",
        document="annual-report-2025.pdf",
        page=87,
        quote="Revenue from operations 1,420",
    )


def value(path):
    db = sqlite3.connect(path)
    [[value]] = db.execute("SELECT value FROM financial_fields")
    db.close()
    return value


async def propose_and_approve(client, path, wanted):
    with pytest.raises(atlas.ApprovalPendingError) as pending:
        await correct(client, Fields(path), wanted)
    action = pending.value.action
    async with httpx.AsyncClient(base_url=f"{ENDPOINT}/api/v1", timeout=30) as http:
        person = {
            "email": os.environ["ATLAS_TEST_OPERATOR_EMAIL"],
            "password": os.environ["ATLAS_TEST_OPERATOR_PASSWORD"],
        }
        token = (await http.post("/sessions", json=person)).json()["token"]
        http.headers["Authorization"] = f"Bearer {token}"
        found = await http.get("/approvals", params={"action_id": str(action.id)})
        [approval] = found.json()["items"]
        decision = {"decision": "approve", "reason": "Matches page 87."}
        decided = await http.post(f"/approvals/{approval['id']}/decision", json=decision)
        decided.raise_for_status()
    return action.id


async def test_approved_correction_happens_once(client, path):
    wanted = correction()
    action_id = await propose_and_approve(client, path, wanted)
    assert value(path) == "1240"  # nothing before the approval
    await correct(client, Fields(path), wanted)
    assert value(path) == "1420"
    assert (await client.get_action(action_id)).state == "SUCCEEDED"
    with pytest.raises(atlas.ActionAlreadySucceededError):
        await correct(client, Fields(path), wanted)


async def test_approval_is_for_exactly_these_values(client, path):
    wanted = correction()
    await propose_and_approve(client, path, wanted)
    changed = Correction(**(vars(wanted) | {"new_value": "9999"}))
    with pytest.raises(atlas.OperationKeyConflictError):
        await correct(client, Fields(path), changed)
    assert value(path) == "1240"


async def test_value_that_changed_meanwhile_is_left_alone(client, path):
    wanted = correction()
    action_id = await propose_and_approve(client, path, wanted)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE financial_fields SET value = '1300'")
    db.close()
    with pytest.raises(ValueChangedError):
        await correct(client, Fields(path), wanted)
    assert value(path) == "1300"
    assert (await client.get_action(action_id)).state == "FAILED"


DIES_AFTER_COMMIT = """
import asyncio, os, sys
from correction import Fields, correct
from test_correction import connect, correction

class Doomed(Fields):
    def apply(self, *arguments):
        super().apply(*arguments)
        os._exit(1)  # before anything reaches Atlas

async def main():
    async with connect() as client:
        await correct(client, Doomed(sys.argv[1]), correction(sys.argv[2]))

asyncio.run(main())
"""


async def test_crash_between_the_commit_and_the_report(client, path):
    """The required failure test in section 33 of the blueprint."""
    wanted = correction()
    action_id = await propose_and_approve(client, path, wanted)
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", DIES_AFTER_COMMIT, path, wanted.id
    )
    assert await process.wait() == 1
    assert value(path) == "1420"
    assert (await client.get_action(action_id)).state == "EXECUTING"

    async with asyncio.timeout(40):
        while (await client.get_action(action_id)).state != "SUCCEEDED":
            await client.look_up_next({"financial_field.update": Fields(path)})
            await asyncio.sleep(0.25)
    with pytest.raises(atlas.ActionAlreadySucceededError):
        await correct(client, Fields(path), wanted)
