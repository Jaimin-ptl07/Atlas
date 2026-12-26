"""OCR stage: PDF bytes → Azure prebuilt-layout → text + raw JSON artifact."""

import asyncio
import json
import logging

from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
from azure.core.credentials import AzureKeyCredential

from app.legacy.documents.worker.pipeline import HandlerResult, NonRetryableError

logger = logging.getLogger(__name__)


def classify_azure_status(status_code: int, message: str) -> Exception:
    """4xx (except 429) will never succeed on retry — go terminal."""
    if status_code == 429 or status_code >= 500:
        return RuntimeError(f"azure {status_code}: {message}")
    return NonRetryableError(f"azure {status_code}: {message}")


def build_ocr_handler(storage, settings):
    client = DocumentIntelligenceClient(
        settings.azure_document_intelligence_endpoint,
        AzureKeyCredential(settings.azure_document_intelligence_key),
    )

    async def handle_ocr(job) -> HandlerResult:
        key = job.payload["storage_path"]
        pdf_bytes = await storage.get(key)
        try:
            # Sync SDK — both the submit and the LRO polling run in threads.
            poller = await asyncio.to_thread(
                client.begin_analyze_document,
                "prebuilt-layout",
                AnalyzeDocumentRequest(bytes_source=pdf_bytes),
                content_type="application/json",
            )
            analyzed = await asyncio.to_thread(poller.result, 600)
        except Exception as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code is not None:
                raise classify_azure_status(status_code, str(exc)) from exc
            raise  # network/timeout — retryable

        content = analyzed.content or ""
        pages = len(analyzed.pages) if analyzed.pages else 0
        stem = key.rsplit(".", 1)[0]
        ocr_key = f"{stem}.ocr.json"
        await storage.put(ocr_key, json.dumps(analyzed.as_dict()).encode(), "application/json")
        logger.info("ocr done: job=%s pages=%s chars=%s", job.id, pages, len(content))
        return HandlerResult(
            result={"pages": pages, "ocr_object_key": ocr_key},
            document_content=content,
        )

    return handle_ocr
