"""Job contract validation — no database required."""

from app.legacy.documents.services.job import KNOWN_JOB_TYPES, UnknownJobTypeError


def test_known_job_types_contains_ocr():
    assert "ocr_document" in KNOWN_JOB_TYPES


def test_unknown_type_message():
    assert "make_coffee" in str(UnknownJobTypeError("make_coffee"))


async def test_get_rejects_malformed_uuid(api_client):
    response = await api_client.get("/jobs/not-a-uuid")

    assert response.status_code == 422
