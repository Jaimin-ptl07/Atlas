from app.legacy.documents.worker.handlers.ocr import classify_azure_status
from app.legacy.documents.worker.pipeline import NonRetryableError


def test_429_is_retryable():
    exc = classify_azure_status(429, "too busy")
    assert not isinstance(exc, NonRetryableError)


def test_5xx_is_retryable():
    assert not isinstance(classify_azure_status(503, "down"), NonRetryableError)


def test_401_is_non_retryable():
    assert isinstance(classify_azure_status(401, "bad key"), NonRetryableError)


def test_400_is_non_retryable():
    assert isinstance(classify_azure_status(400, "corrupt pdf"), NonRetryableError)
