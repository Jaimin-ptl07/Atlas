import httpx
import pytest

from app.main import app


@pytest.mark.parametrize("sent", [None, "", "has space", "x" * 65, "é"])
async def test_missing_or_malformed_ids_are_replaced(sent):
    headers = {"X-Request-ID": sent.encode()} if sent is not None else {}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        returned = {
            (await client.get("/health", headers=headers)).headers["x-request-id"]
            for _ in range(2)
        }
    assert len(returned) == 2
    assert all(len(value) == 32 for value in returned)
