"""Document API against real Postgres — upload is now the only create path."""

PDF = (b"%PDF-1.4\n%% Atlas test\n", "application/pdf")


def _upload(**fields):
    return {
        "files": {"file": (fields.pop("file_name", "doc.pdf"), PDF[0], PDF[1])},
        "data": {k: str(v) for k, v in fields.items()} if fields else None,
    }


async def test_upload_returns_202_with_document_and_job(client):
    resp = await client.post("/documents", **_upload(title="Invoice 1", source="acme"))
    assert resp.status_code == 202
    body = resp.json()
    assert body["document"]["status"] == "processing"
    assert body["document"]["title"] == "Invoice 1"
    assert body["document"]["content"] == ""
    assert isinstance(body["job_id"], str)


async def test_list_and_get_reflect_upload(client):
    uploaded = (await client.post("/documents", **_upload())).json()["document"]
    listed = (await client.get("/documents")).json()
    assert [d["id"] for d in listed] == [uploaded["id"]]
    got = (await client.get(f"/documents/{uploaded['id']}")).json()
    assert got["status"] == "processing"
    assert got["storage_path"].endswith(".pdf")


async def test_put_still_updates_fields(client):
    uploaded = (await client.post("/documents", **_upload(title="Old"))).json()["document"]
    resp = await client.put(f"/documents/{uploaded['id']}", json={"title": "New"})
    assert resp.status_code == 200
    assert resp.json()["title"] == "New"


async def test_get_missing_404(client):
    assert (await client.get("/documents/99999")).status_code == 404
