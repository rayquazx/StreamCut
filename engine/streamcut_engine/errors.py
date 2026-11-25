"""Domain errors with stable codes the UI can translate (i18n key = errors.<code>)."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse

from .schemas import ErrorResponse


class EngineError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        params: dict[str, str | int | float] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.params = params or {}


async def engine_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, EngineError)
    body = ErrorResponse(code=exc.code, message=exc.message, params=exc.params)
    return JSONResponse(status_code=exc.status_code, content=body.model_dump())
