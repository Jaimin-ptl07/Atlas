from app.legacy.documents.storage.s3 import ObjectStorage
from app.legacy.documents.worker.handlers.ocr import build_ocr_handler
from app.legacy.documents.worker.pipeline import Handler
from app.shared.config import Settings


def default_handlers(storage: ObjectStorage, settings: Settings) -> dict[str, Handler]:
    """The handler registry — job_type → callable. Stage 2 joins here."""
    return {"ocr_document": build_ocr_handler(storage, settings)}
