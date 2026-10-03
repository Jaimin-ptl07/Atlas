from app.core.config import Settings
from app.storage.s3 import ObjectStorage
from app.worker.handlers.ocr import build_ocr_handler
from app.worker.pipeline import Handler


def default_handlers(storage: ObjectStorage, settings: Settings) -> dict[str, Handler]:
    """The handler registry — job_type → callable. Stage 2 joins here."""
    return {"ocr_document": build_ocr_handler(storage, settings)}
