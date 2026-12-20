"""Contract error envelope for /v1 routes: {"error": {"code", "message", "details"}}.

Installed on top of the v2 handlers. For /v2 paths the previously registered v2 handler is used unchanged.
"""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.v2.errors import is_v2_path

CODE_BY_STATUS = {
    400: "VALIDATION_ERROR",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "NOT_FOUND",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    503: "SERVICE_UNAVAILABLE",
}


def envelope(status: int, code: str, message: str, details: dict | None = None, headers: dict | None = None) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "details": details or {}}}
    return JSONResponse(status_code=status, content=body, headers=headers)


def install_v1_errors(app: FastAPI) -> None:
    prev_http = app.exception_handlers.get(StarletteHTTPException)
    prev_validation = app.exception_handlers.get(RequestValidationError)

    async def http_error(request: Request, exc: StarletteHTTPException):
        if is_v2_path(request.url.path) and prev_http is not None:
            return await prev_http(request, exc)
        status = exc.status_code
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return envelope(status, CODE_BY_STATUS.get(status, "INTERNAL_ERROR"), message, headers=getattr(exc, "headers", None))

    async def validation_error(request: Request, exc: RequestValidationError):
        if is_v2_path(request.url.path) and prev_validation is not None:
            return await prev_validation(request, exc)
        fields = {
            ".".join(str(p) for p in err.get("loc", ()) if p not in ("query", "path", "body")) or "request": err.get("msg", "invalid")
            for err in exc.errors()
        }
        return envelope(422, "VALIDATION_ERROR", "Invalid request parameters.", {"fields": fields})

    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
