"""Registers the central exception handlers that return the error envelope."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from loom_common.errors import LoomError, ValidationFailed, error_envelope, exception_to_response

logger = logging.getLogger(__name__)

_LOCATION_ROOTS = frozenset({"body", "query", "path", "header", "cookie"})
_HTTP_CODES = {401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed"}


def _respond(exc: BaseException) -> JSONResponse:
    status, body = exception_to_response(exc)
    return JSONResponse(body, status_code=status)


async def _loom_error(_: Request, exc: LoomError) -> JSONResponse:
    return _respond(exc)


async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    first = exc.errors()[0] if exc.errors() else {}
    location = [str(part) for part in first.get("loc", ()) if part not in _LOCATION_ROOTS]
    field = ".".join(location) or None
    return _respond(ValidationFailed(str(first.get("msg", "Invalid request")), field=field))


async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = _HTTP_CODES.get(exc.status_code, "http_error")
    body = error_envelope(code, str(exc.detail), retryable=exc.status_code >= 500)
    return JSONResponse(body, status_code=exc.status_code)


async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    logger.error("Unhandled exception", exc_info=exc, extra={"request_id": request_id})
    response = _respond(exc)
    if request_id:
        response.headers["x-request-id"] = request_id
    return response


def register_error_handlers(app: FastAPI) -> None:
    """Route every exception through the one mapping in loom-common."""
    app.add_exception_handler(LoomError, _loom_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(Exception, _unhandled)
