"""Curation endpoints (SSO surface): the inbox, suggestion actions, a steward re-run, and corrections.

Change-set approve, reject and revert reuse the versioning routes (/api/v1/change-sets/{id}/...).
Promotions stay at POST /api/v1/promotions (layers_routes), which accepts a suggestion_id and
returns an outcome.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from context_api.layers_routes import _ctx, _sso_principal
from context_core import curation
from context_core.exceptions import AuthorizationError
from context_core.models import Principal

router = APIRouter()


@router.get("/api/v1/curation/inbox")
async def curation_inbox(
    request: Request,
    role: Literal["mine", "steward"] = Query("mine"),
    limit: int = Query(20, ge=1, le=200),
    principal: Principal = Depends(_sso_principal),
) -> dict[str, Any]:
    return await curation.list_inbox(_ctx(request), principal, role=role, limit=limit)


class SnoozeBody(BaseModel):
    days: int = Field(default=curation.SNOOZE_DAYS, ge=1, le=90)


@router.post("/api/v1/curation/suggestions/{suggestion_id}/{action}", response_model=None)
async def act_on_suggestion(
    suggestion_id: str,
    action: Literal["accept", "dismiss", "snooze"],
    request: Request,
    body: SnoozeBody | None = None,
    principal: Principal = Depends(_sso_principal),
) -> dict[str, Any]:
    ctx = _ctx(request)
    out = await curation.act_on_suggestion(
        ctx, principal, suggestion_id, action, snooze_days=(body.days if body else curation.SNOOZE_DAYS), source="ui"
    )
    return out


@router.post("/api/v1/curation/run")
async def run_curation(request: Request, principal: Principal = Depends(_sso_principal)) -> dict[str, Any]:
    if not principal.steward_unit_ids and "fund-stewards" not in principal.own_groups:
        raise AuthorizationError("Only stewards can re-run curation")
    return await curation.generate_suggestions(_ctx(request), principal)


class CorrectionBody(BaseModel):
    claim_id: str = Field(min_length=1)
    action: Literal["correct", "retire", "demote", "personalise"]
    new_statement: str | None = None
    target_unit: str | None = None
    rationale: str = Field(min_length=1)
    suggestion_id: str | None = None


@router.post("/api/v1/corrections", status_code=202, response_model=None)
async def create_correction(
    body: CorrectionBody, request: Request, principal: Principal = Depends(_sso_principal)
) -> dict[str, Any] | JSONResponse:
    ctx = _ctx(request)
    out = await curation.correct_item(
        ctx,
        principal,
        claim_id=body.claim_id,
        action=body.action,
        new_statement=body.new_statement,
        target_unit=body.target_unit,
        rationale=body.rationale,
        suggestion_id=body.suggestion_id,
        source="ui",
    )
    if out["outcome"] == "rejected":
        message = "Content check failed: " + "; ".join(out.get("reasons") or [])
        return JSONResponse(status_code=422, content={"error": {"code": "validation_error", "message": message}, **out})
    return out
