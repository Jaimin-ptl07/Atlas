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


async def test_read_capped_rejects_oversize_before_reading():
    """The size cap must fire without absorbing the body."""
    import io

    import pytest
    from starlette.datastructures import UploadFile

    from app.legacy.documents.routes.documents import read_capped
    from app.legacy.documents.services.document import FileTooLargeError

    big = UploadFile(file=io.BytesIO(b"x" * 64), size=64, filename="big.pdf")
    with pytest.raises(FileTooLargeError):
        await read_capped(big, 16)


async def test_read_capped_aborts_mid_stream_when_size_unknown():
    import io

    import pytest
    from starlette.datastructures import UploadFile

    from app.legacy.documents.routes.documents import read_capped
    from app.legacy.documents.services.document import FileTooLargeError

    unknown_size = UploadFile(file=io.BytesIO(b"x" * 64), size=None, filename="big.pdf")
    with pytest.raises(FileTooLargeError):
        await read_capped(unknown_size, 16)
