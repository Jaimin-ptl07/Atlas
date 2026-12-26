from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.legacy.documents.queueing.redis_queue import JobQueue, get_job_queue
from app.legacy.documents.schemas.document import DocumentResponse, DocumentUpdate
from app.legacy.documents.services.document import (
    DocumentService,
    FileTooLargeError,
    InvalidFileTypeError,
)
from app.legacy.documents.storage.s3 import ObjectStorage, get_object_storage
from app.shared.config import get_settings
from app.shared.database.session import get_db

router = APIRouter(prefix="/documents", tags=["Documents"])

SessionDep = Annotated[AsyncSession, Depends(get_db)]
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key")]
StorageDep = Annotated[ObjectStorage, Depends(get_object_storage)]
QueueDep = Annotated[JobQueue, Depends(get_job_queue)]


def get_document_service(session: SessionDep) -> DocumentService:
    return DocumentService(session)


ServiceDep = Annotated[DocumentService, Depends(get_document_service)]

_READ_CHUNK = 1024 * 1024


async def read_capped(file: UploadFile, max_bytes: int) -> bytes:
    """Read an upload without ever holding more than the cap in memory.

    The declared size (when the client sends one) is checked BEFORE any
    read; unknown sizes abort mid-stream the moment the cap is crossed.
    """
    if file.size is not None and file.size > max_bytes:
        raise FileTooLargeError(file.size)
    chunks: list[bytes] = []
    total = 0
    while chunk := await file.read(_READ_CHUNK):
        total += len(chunk)
        if total > max_bytes:
            raise FileTooLargeError(total)
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    service: ServiceDep,
    storage: StorageDep,
    queue: QueueDep,
    file: Annotated[UploadFile, File()],
    title: Annotated[str | None, Form(max_length=512)] = None,
    source: Annotated[str | None, Form(max_length=255)] = None,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    """Ingest a PDF: object + Document(processing) + Job(queued), one txn.

    202 on first upload; 200 with the ORIGINAL pair when an
    Idempotency-Key replays (key owns identity).
    """
    try:
        file_bytes = await read_capped(file, get_settings().upload_max_bytes)
        document, job, created = await service.ingest_upload(
            file_bytes=file_bytes,
            file_name=file.filename or "upload.pdf",
            content_type=file.content_type,
            title=title,
            source=source,
            idempotency_key=idempotency_key,
            storage=storage,
            queue=queue,
        )
    except InvalidFileTypeError:
        raise HTTPException(status_code=415, detail="Only PDF uploads are accepted") from None
    except FileTooLargeError:
        raise HTTPException(status_code=413, detail="File exceeds the size limit") from None
    body = {
        "document": DocumentResponse.model_validate(document).model_dump(mode="json"),
        "job_id": str(job.id),
    }
    code = status.HTTP_202_ACCEPTED if created else status.HTTP_200_OK
    return JSONResponse(status_code=code, content=body)


@router.get("", response_model=list[DocumentResponse])
async def list_documents(
    service: ServiceDep,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[DocumentResponse]:
    documents = await service.list_documents(limit=limit, offset=offset)
    return [DocumentResponse.model_validate(doc) for doc in documents]


@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(document_id: int, service: ServiceDep) -> DocumentResponse:
    document = await service.get_document(document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return DocumentResponse.model_validate(document)


@router.put("/{document_id}", response_model=DocumentResponse)
async def update_document(
    document_id: int, payload: DocumentUpdate, service: ServiceDep
) -> DocumentResponse:
    document = await service.update_document(document_id, payload)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return DocumentResponse.model_validate(document)
