import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException

from app.shared.errors.api_error import ApiError

logger = logging.getLogger(__name__)


def _is_versioned(request: Request) -> bool:
    # Legacy routes keep FastAPI's default error bodies (ADR-0012).
    return request.url.path.startswith("/api/")


def _printable(text: object) -> str:
    # A field name from the request may not be valid Unicode.
    return str(text).encode("utf-8", "backslashreplace").decode("utf-8")


async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
        headers=exc.headers,
    )


async def _validation_error(request: Request, exc: RequestValidationError) -> Response:
    if not _is_versioned(request):
        return await request_validation_exception_handler(request, exc)
    # Location and reason only: FastAPI's default body echoes the rejected input.
    errors = [
        {"field": ".".join(_printable(part) for part in error["loc"]), "message": error["msg"]}
        for error in exc.errors()
    ]
    return await _api_error(
        request,
        ApiError(422, "INVALID_REQUEST", "The request is not valid.", details={"errors": errors}),
    )


async def _http_error(request: Request, exc: HTTPException) -> Response:
    if not _is_versioned(request):
        return await http_exception_handler(request, exc)
    status = HTTPStatus(exc.status_code)
    code = "INVALID_REQUEST" if status == HTTPStatus.BAD_REQUEST else status.name
    return await _api_error(
        request, ApiError(status, code, str(exc.detail), headers=exc.headers)
    )


async def _database_error(request: Request, exc: Exception) -> Response:
    """The caller cannot tell whether a commit went through, but repeating is safe."""
    if isinstance(exc, DBAPIError) and not (
        exc.connection_invalidated or isinstance(exc, (OperationalError, InterfaceError))
    ):
        raise exc  # a mistake of ours, not an outage
    # Type only: driver messages can contain host and user names.
    logger.error("Database unavailable: %s", type(exc).__name__)
    if not _is_versioned(request):
        return JSONResponse(status_code=503, content={"detail": "Service Unavailable"})
    message = "Atlas cannot reach its database. Repeat the request."
    return await _api_error(
        request, ApiError(503, "UNAVAILABLE", message, headers={"Retry-After": "1"})
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DBAPIError, _database_error)
    app.add_exception_handler(PoolTimeoutError, _database_error)
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(HTTPException, _http_error)
