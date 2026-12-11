"""Galat HRM dalam format baku (contracts/variable_standards.md).

Selain `error`, badan galat tetap membawa `detail` berisi pesan yang sama karena halaman login
semua web (crm-web, scm-web, finance-web, hrm-web) menampilkan `data.detail` dari HRM.
"""
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

_STATUS_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
}


class HrmError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}


def _body(code: str, message: str, details: dict[str, Any] | None, request: Request) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "correlation_id": request.headers.get("x-correlation-id"),
        },
        "detail": message,
    }


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HrmError)
    async def _hrm_error(request: Request, exc: HrmError) -> JSONResponse:
        return JSONResponse(_body(exc.code, exc.message, exc.details, request), status_code=exc.status)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict):  # shared.transitions mengirim {code, message, details}
            body = _body(detail.get("code", "CONFLICT"), detail.get("message", ""), detail.get("details"), request)
        else:
            body = _body(_STATUS_CODES.get(exc.status_code, "ERROR"), str(detail), None, request)
        return JSONResponse(jsonable_encoder(body), status_code=exc.status_code, headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        fields = {".".join(str(p) for p in e["loc"][1:]): e["msg"] for e in exc.errors()}
        return JSONResponse(jsonable_encoder(_body("VALIDATION_ERROR", "Data permintaan tidak valid", fields, request)),
                            status_code=422)
