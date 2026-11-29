"""Endpoint HTTP Slice C: register unit ONT dan pemeriksaan retur (DRAFT, `contract-extension.md`)."""
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.assets import service
from app.core.auth import ROLES_MANAGER, ROLES_WAREHOUSE, Actor, require_scm_roles
from app.core.idempotency import idempotency_key, run_idempotent
from app.database import get_db

router = APIRouter(prefix="/api/v1", tags=["assets"])


class InspectBody(BaseModel):
    result: Literal["GOOD", "FAULTY"]
    notes: str | None = None


class ReasonBody(BaseModel):
    reason: str = Field(min_length=1, max_length=500, pattern=r"\S")


@router.get("/assets/units")
def list_units(
    response: Response,
    status: str | None = None,
    warehouse_code: str | None = None,
    technician_employee_id: str | None = None,
    item_sku: str | None = None,
    serial_number: str | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    _: Actor = Depends(require_scm_roles()),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows, total = service.list_units(
        db,
        status=status,
        warehouse_code=warehouse_code,
        technician_employee_id=technician_employee_id,
        item_sku=item_sku,
        serial_number=serial_number,
        page=page,
        limit=limit,
    )
    response.headers["X-Total-Count"] = str(total)
    return [service.to_summary(row) for row in rows]


@router.get("/assets/units/{serial_number}")
def get_unit(
    serial_number: str,
    _: Actor = Depends(require_scm_roles()),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return service.to_detail(db, service.get_unit(db, serial_number))


@router.post("/assets/units/{serial_number}/inspect")
def inspect_unit(
    serial_number: str,
    body: InspectBody,
    request: Request,
    key: str | None = Depends(idempotency_key),
    actor: Actor = Depends(require_scm_roles(*ROLES_WAREHOUSE)),
    db: Session = Depends(get_db),
) -> JSONResponse:
    correlation_id = request.headers.get("x-correlation-id")
    status, payload = run_idempotent(
        db,
        key,
        f"POST /api/v1/assets/units/{serial_number}/inspect",
        lambda: (200, service.inspect_unit(db, serial_number, body.result, body.notes, actor, correlation_id)),
    )
    return JSONResponse(content=payload, status_code=status)


@router.post("/assets/units/{serial_number}/mark-lost")
def mark_lost(
    serial_number: str,
    body: ReasonBody,
    request: Request,
    key: str | None = Depends(idempotency_key),
    actor: Actor = Depends(require_scm_roles(*ROLES_WAREHOUSE)),
    db: Session = Depends(get_db),
) -> JSONResponse:
    correlation_id = request.headers.get("x-correlation-id")
    status, payload = run_idempotent(
        db,
        key,
        f"POST /api/v1/assets/units/{serial_number}/mark-lost",
        lambda: (200, service.mark_lost(db, serial_number, body.reason, actor, correlation_id)),
    )
    return JSONResponse(content=payload, status_code=status)


@router.post("/assets/units/{serial_number}/write-off")
def write_off(
    serial_number: str,
    body: ReasonBody,
    request: Request,
    key: str | None = Depends(idempotency_key),
    actor: Actor = Depends(require_scm_roles(*ROLES_MANAGER)),
    db: Session = Depends(get_db),
) -> JSONResponse:
    correlation_id = request.headers.get("x-correlation-id")
    status, payload = run_idempotent(
        db,
        key,
        f"POST /api/v1/assets/units/{serial_number}/write-off",
        lambda: (200, service.write_off(db, serial_number, body.reason, actor, correlation_id)),
    )
    return JSONResponse(content=payload, status_code=status)


@router.get("/assets/technicians/{employee_id}")
def technician_holdings(
    employee_id: str,
    _: Actor = Depends(require_scm_roles()),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return service.technician_holdings(db, employee_id)
