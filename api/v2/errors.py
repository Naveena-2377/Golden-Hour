"""Error envelope and exception handlers for /v2. Owner: M2.

Every /v2 error response has the apiError shape from domain.schema.json. Handlers only act on /v2 paths;
v1 keeps FastAPI's default responses. No traceback, stack or internal message reaches the client:
CoreError messages are shown only in demo mode, and unexpected exceptions get a fixed message.
"""
from __future__ import annotations

import logging
import re
import uuid
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.v2.models import ApiError
from core_v2.errors import CoreError

log = logging.getLogger("golden_hour.v2")

STATUS_BY_CODE: dict[str, int] = {
    "INVALID_REQUEST": 422,
    "HOSPITAL_NOT_FOUND": 404,
    "ASSET_NOT_FOUND": 404,
    "DATASET_VERSION_MISMATCH": 409,
    "RULES_VERSION_MISMATCH": 409,
    "ROUTING_UNAVAILABLE": 503,
    "PROVIDER_UNAVAILABLE": 503,
    "REQUEST_TIMEOUT": 504,
    "RATE_LIMITED": 429,
    "INTERNAL_ERROR": 500,
    # Incident workflow codes (WS4, additive to contracts/v2 apiErrorCode).
    "INCIDENT_NOT_FOUND": 404,
    "STALE_REVISION": 409,
    "PRECONDITION_FAILED": 409,
}

# Fixed, non-revealing messages used whenever the real message must not be shown.
SAFE_MESSAGES: dict[str, str] = {
    "INVALID_REQUEST": "The request is not valid. Correct the input and try again.",
    "HOSPITAL_NOT_FOUND": "Hospital not found. Refresh the hospital details.",
    "ASSET_NOT_FOUND": "Asset not found. Keep the last valid pack.",
    "DATASET_VERSION_MISMATCH": "Dataset version mismatch. Reload the matching dataset.",
    "RULES_VERSION_MISMATCH": "Rules version mismatch. Reload the matching rules.",
    "ROUTING_UNAVAILABLE": "Routing is unavailable. Use a cached route or the manual fallback.",
    "PROVIDER_UNAVAILABLE": "A service is unavailable. Retry with backoff.",
    "REQUEST_TIMEOUT": "The request timed out. Retry.",
    "RATE_LIMITED": "Too many requests. Retry later.",
    "INTERNAL_ERROR": "Internal error. Use the manual fallback and retry later.",
    "INCIDENT_NOT_FOUND": "Incident not found. Check the incident ID.",
    "STALE_REVISION": "This change is based on an old revision. Reload the incident and try again.",
    "PRECONDITION_FAILED": "The action is not allowed in the current state. See the reasons.",
}

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_MAX_FIELDS = 50


class ServiceNotConfigured(CoreError):
    """A /v2 dependency is not wired in this build. Maps to 503 with a fixed message."""

    code = "PROVIDER_UNAVAILABLE"
    retryable = False


def is_v2_path(path: str) -> bool:
    return path == "/v2" or path.startswith("/v2/")


def _request_id(request: Request) -> str:
    incoming = request.headers.get("x-request-id", "")
    return incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex


def _expose_core_messages(request: Request) -> bool:
    settings = getattr(request.app.state, "v2_settings", None)
    return bool(settings and settings.demo_mode)


def envelope(request: Request, code: str, *, message: str | None = None, retryable: bool = False,
             details: dict[str, Any] | None = None, status: int | None = None) -> JSONResponse:
    """Build the standard error response. Message is clipped to the schema limit of 300 characters."""
    text = (message or SAFE_MESSAGES[code])[:300] or SAFE_MESSAGES[code]
    body = ApiError.model_validate({
        "error": {
            "code": code,
            "message": text,
            "retryable": retryable,
            "request_id": _request_id(request),
            "details": details or {},
        }
    })
    return JSONResponse(body.model_dump(mode="json"), status_code=status or STATUS_BY_CODE[code])


async def _core_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, CoreError)
    if isinstance(exc, ServiceNotConfigured):
        return envelope(request, exc.code, message=exc.message, retryable=exc.retryable,
                        details={"state": "not_configured", **exc.details})
    expose = _expose_core_messages(request) and exc.code != "INTERNAL_ERROR"
    return envelope(
        request,
        exc.code,
        message=exc.message if expose else None,
        retryable=exc.retryable,
        details=exc.details if expose else {},
    )


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    if not is_v2_path(request.url.path):
        return await request_validation_exception_handler(request, exc)
    # Field paths and error types only. Input values and pydantic messages are not echoed back.
    fields = [
        {"field": ".".join(str(part) for part in err.get("loc", ())), "problem": err.get("type", "invalid")}
        for err in exc.errors()[:_MAX_FIELDS]
    ]
    return envelope(request, "INVALID_REQUEST", details={"fields": fields}, status=422)


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    if not is_v2_path(request.url.path):
        return await http_exception_handler(request, exc)
    try:
        phrase = HTTPStatus(exc.status_code).phrase
    except ValueError:
        phrase = "Request failed"
    code = "INTERNAL_ERROR" if exc.status_code >= 500 else "INVALID_REQUEST"
    return envelope(request, code, message=phrase, status=exc.status_code)


async def _unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    if not is_v2_path(request.url.path):
        return PlainTextResponse("Internal Server Error", status_code=500)
    # The traceback goes to the server log only.
    log.error("unhandled error on %s", request.url.path, exc_info=exc)
    return envelope(request, "INTERNAL_ERROR", retryable=False)


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(CoreError, _core_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(Exception, _unexpected_error)
