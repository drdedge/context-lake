"""Layer endpoints: effective directives per organisational layer, the generated CLAUDE.md fragment, and promotions (WP3.4, WP3.8)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from context_core import curation
from context_core.layer_service import decorated, render_for_principal, summary_for_principal
from context_core.exceptions import ValidationError
from context_core.models import Principal
from context_core.policy import validate_no_ssrf
from context_api.deps import current_principal, token_principal

router = APIRouter()


def _ctx(request: Request) -> Any:
    return request.app.state.runtime


async def _sso_principal(request: Request) -> Principal:
    principal = await current_principal(request)
    return decorated(_ctx(request), principal)


async def _token_principal(request: Request) -> Principal:
    return decorated(_ctx(request), await token_principal(request))


def _etag_header(etag: str) -> str:
    return f'"{etag}"'


def _matches(request: Request, etag: str) -> bool:
    raw = request.headers.get("if-none-match")
    if not raw:
        return False
    candidates = {c.strip().removeprefix("W/").strip('"') for c in raw.split(",")}
    return "*" in candidates or etag in candidates


async def _markdown_response(request: Request, principal: Principal) -> Response:
    text, etag = await render_for_principal(_ctx(request), principal)
    headers = {"ETag": _etag_header(etag), "Cache-Control": "private, no-cache"}
    if _matches(request, etag):
        return Response(status_code=304, headers=headers)
    return Response(content=text, media_type="text/markdown", headers=headers)


@router.get("/api/v1/layers/me")
async def layers_me(request: Request, principal: Principal = Depends(_sso_principal)) -> dict[str, Any]:
    return await summary_for_principal(_ctx(request), principal)


@router.get("/api/v1/layers/me/claude.md")
async def layers_me_claude_md(request: Request, principal: Principal = Depends(_sso_principal)) -> Response:
    return await _markdown_response(request, principal)


@router.get("/agent/v1/layers.md")
async def agent_layers_md(request: Request, principal: Principal = Depends(_token_principal)) -> Response:
    return await _markdown_response(request, principal)


class PromotionSource(BaseModel):
    kind: Literal["memory", "claim"]
    id: str = Field(min_length=1)


class PromotionTarget(BaseModel):
    scope_type: Literal["team", "bu", "firm"]
    scope_id: str = Field(min_length=1)


class PromotionBody(BaseModel):
    source: PromotionSource
    target: PromotionTarget
    channel: Literal["fact", "directive"] = "directive"
    predicate: str | None = None
    statement: str | None = None
    rationale: str = Field(min_length=1)
    evidence_uri: str | None = None
    suggestion_id: str | None = None


@router.post("/api/v1/promotions", status_code=202, response_model=None)
async def create_promotion(
    body: PromotionBody, request: Request, principal: Principal = Depends(_sso_principal)
) -> dict[str, Any] | JSONResponse:
    ctx = _ctx(request)
    evidence = body.evidence_uri
    if evidence:
        from context_mcp.security import validate_safe_uri

        evidence = validate_no_ssrf(validate_safe_uri(evidence, field_name="evidence_uri"))
    org = getattr(ctx, "org", None)
    target_id = "firm" if body.target.scope_type == "firm" else body.target.scope_id
    unit = org.units.get(target_id) if org is not None else None
    if org is not None and (unit is None or unit.kind != body.target.scope_type):
        raise ValidationError(f"Unknown {body.target.scope_type} unit '{body.target.scope_id}'")
    out = await curation.promote_item(
        ctx,
        principal,
        source_id=body.source.id,
        source_kind=body.source.kind,
        target_unit=target_id,
        channel=body.channel,
        statement=body.statement,
        rationale=body.rationale,
        suggestion_id=body.suggestion_id,
        source="ui",
        predicate=body.predicate,
        evidence_uri=evidence,
    )
    if out["outcome"] == "rejected":
        message = "Content check failed: " + "; ".join(out.get("reasons") or [])
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_error", "message": message}, **out},
        )
    return out
