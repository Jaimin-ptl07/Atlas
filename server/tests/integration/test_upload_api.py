"""Upload API edge contract: replay, magic bytes, size cap, defaults."""

PDF = b"%PDF-1.4\n%% Atlas test\n"


def _upload(key=None, data=PDF, name="inv.pdf", title=None):
    kwargs = {"files": {"file": (name, data, "application/pdf")}}
    form = {}
    if title:
        form["title"] = title
    if form:
        kwargs["data"] = form
    if key:
        kwargs["headers"] = {"Idempotency-Key": key}
    return kwargs


async def test_replay_returns_200_with_original(client):
    first = await client.post("/documents", **_upload(key="api-1"))
    assert first.status_code == 202
    second = await client.post("/documents", **_upload(key="api-1", data=b"%PDF-1.4 twin"))
    assert second.status_code == 200
    assert second.json()["document"]["id"] == first.json()["document"]["id"]
    assert second.json()["job_id"] == first.json()["job_id"]


async def test_non_pdf_rejected_415(client, fake_storage):
    resp = await client.post("/documents", **_upload(data=b"not magic", name="evil.pdf"))
    assert resp.status_code == 415
    assert fake_storage.objects == {}  # nothing written


async def test_oversize_rejected_413(client, fake_storage, monkeypatch):
    from app.shared.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("ATLAS_UPLOAD_MAX_BYTES", "16")
    try:
        resp = await client.post("/documents", **_upload(data=PDF + b"x" * 32))
        assert resp.status_code == 413
        assert fake_storage.objects == {}
    finally:
        get_settings.cache_clear()


async def test_title_defaults_to_filename(client):
    resp = await client.post("/documents", **_upload(name="quarterly.pdf"))
    assert resp.status_code == 202
    assert resp.json()["document"]["title"] == "quarterly"
