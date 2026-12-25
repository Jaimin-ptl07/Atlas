"""Round-trips real SeaweedFS via its S3 gateway (skips if not running)."""

import pytest


@pytest.fixture
async def storage():
    from app.legacy.documents.storage.s3 import ObjectStorage

    s = ObjectStorage(
        endpoint_url="http://localhost:8333",
        access_key="atlas",
        secret_key="atlassecret",
        bucket="atlas",
    )
    try:
        await s.ensure_bucket()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"SeaweedFS not reachable: {exc}")
    yield s


async def test_put_get_roundtrip(storage):
    key = "roundtrip-test.txt"
    await storage.put(key, b"hello atlas", "text/plain")
    assert await storage.get(key) == b"hello atlas"
