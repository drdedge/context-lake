"""Records: systems, data sources, procedures and profiles. They say where data lives and how it is used."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from context_core import record_service
from context_core.layer_service import decorated
from context_core.models import Principal

from context_api.deps import current_principal, get_ctx

router = APIRouter()

Kind = Literal["system", "data_source", "sop", "profile"]


class RecordBody(BaseModel):
    kind: Kind
    layer: str = Field(default="me", max_length=128, description='"me", or the id of a team, business unit or "firm"')
    record: dict[str, Any] | None = Field(default=None, description="The fields. Leave out to share based_on as it is")
    id: str | None = Field(default=None, max_length=300, description="The note or page to update")
    based_on: str | None = Field(default=None, max_length=300, description="The procedure being shared one layer up")
    reason: str = Field(default="", max_length=2000)


async def _caller(request: Request, principal: Principal = Depends(current_principal)) -> Principal:
    return decorated(get_ctx(request), principal)


@router.get("/api/v1/records")
async def list_records(
    request: Request,
    kind: Kind | None = None,
    layer: str | None = None,
    q: str | None = Query(default=None, max_length=300),
    principal: Principal = Depends(_caller),
) -> dict[str, Any]:
    return {"items": await record_service.list_records(get_ctx(request), principal, kind=kind, layer=layer, query=q)}


@router.get("/api/v1/find-data")
async def find_data(
    request: Request, what: str = Query(min_length=1, max_length=300), principal: Principal = Depends(_caller)
) -> dict[str, Any]:
    return await record_service.find_data(get_ctx(request), principal, what)


@router.get("/api/v1/records/{record_id:path}")
async def get_record(record_id: str, request: Request, principal: Principal = Depends(_caller)) -> dict[str, Any]:
    return await record_service.get_record(get_ctx(request), principal, record_id)


@router.post("/api/v1/records", status_code=201, response_model=None)
async def save_record(
    body: RecordBody, request: Request, principal: Principal = Depends(_caller)
) -> JSONResponse:
    ctx = get_ctx(request)
    out = await record_service.save_record(
        ctx, principal, kind=body.kind, fields=body.record, layer=body.layer, id=body.id, based_on=body.based_on, reason=body.reason,
    )
    if out["outcome"] == "saved":
        epochs = await ctx.registry.store.get_epochs()
        ctx.events.publish("epoch_updated", {"reason": "record_saved", "data_epoch": epochs.data_epoch})
    return JSONResponse(status_code=202 if out["outcome"] == "awaiting" else 201, content=out)
