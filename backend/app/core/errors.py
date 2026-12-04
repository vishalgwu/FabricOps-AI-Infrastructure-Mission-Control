"""Application errors and the consistent JSON error envelope returned by the API.

Every error response has the shape:
    {"error": {"code": "<machine_code>", "message": "<human text>", "details": [...]}}
"""
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class AppError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, details: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or []
        self.headers: dict[str, str] = {}


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class InvalidTransitionError(AppError):
    status_code = 409
    code = "invalid_state_transition"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class TooManyRequestsError(AppError):
    status_code = 429
    code = "rate_limited"

    def __init__(self, message: str, retry_after: int | None = None, code: str | None = None):
        super().__init__(message)
        if code:
            self.code = code
        if retry_after:
            self.headers = {"Retry-After": str(max(1, int(retry_after)))}


class UnauthenticatedError(AppError):
    status_code = 401
    code = "unauthenticated"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"


def _envelope(status: int, code: str, message: str, details: list[dict[str, Any]] | None = None):
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "details": details or []}},
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        response = _envelope(exc.status_code, exc.code, exc.message, exc.details)
        response.headers.update(exc.headers)
        return response

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        details = [
            {"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"]}
            for e in exc.errors()
        ]
        return _envelope(422, "validation_error", "Request validation failed", details)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        codes = {404: "not_found", 405: "method_not_allowed"}
        return _envelope(exc.status_code, codes.get(exc.status_code, "http_error"), str(exc.detail))
