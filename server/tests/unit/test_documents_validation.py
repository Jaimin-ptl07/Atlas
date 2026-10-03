"""API contract validation for /documents — no database required."""


async def test_upload_requires_file(api_client):
    response = await api_client.post("/documents")

    assert response.status_code == 422


async def test_upload_rejects_overlong_title(api_client):
    response = await api_client.post(
        "/documents",
        files={"file": ("a.pdf", b"%PDF-1.4 x", "application/pdf")},
        data={"title": "x" * 513},
    )

    assert response.status_code == 422


async def test_list_rejects_invalid_pagination(api_client):
    response = await api_client.get("/documents", params={"limit": 0})

    assert response.status_code == 422
