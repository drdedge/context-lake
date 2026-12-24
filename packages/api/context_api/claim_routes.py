"""Claims, and the inbox of unverified observations waiting for a steward."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from context_core.exceptions import NotFoundError
from context_core.models import (
    ClaimCreateInput,
    ClaimUpdateInput,
    Principal,
)
from context_core.policy import validate_no_ssrf
from context_mcp.security import validate_safe_uri

from context_api.auth import parse_if_match_epoch
from context_api.markdown import render_claim_markdown
from context_api.deps import current_principal, effective_recorded, get_ctx, parse_dt, wants_markdown

router = APIRouter()


class InboxActionBody(BaseModel):
    rationale: str | None = None
    expected_data_epoch: int | None = None


@router.get("/api/v1/claims")
async def list_claims(
    request: Request,
    subject_id: str | None = None,
    predicate: str | None = None,
    context_purpose: str | None = None,
    epistemic_status: str | None = None,
    scope_type: str | None = None,
    as_of: str | None = None,
    recorded_as_of: str | None = None,
    recorded_at: str | None = None,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    store = ctx.registry.store
    subj_ids: list[str] | None = None
    if subject_id:
        ent = await store.get_entity(subject_id, principal=principal)
        if ent is None:
            return {"claims": [], "total": 0}
        subj_ids = [ent.entity_id]

    claims = await store.query_claims(
        principal=principal,
        subject_ids=subj_ids,
        predicates=[predicate] if predicate else None,
        context_purpose=context_purpose,
        scope_types=[scope_type] if scope_type else None,
        epistemic_statuses=[epistemic_status] if epistemic_status else None,
        as_of=parse_dt(as_of),
        recorded_as_of=effective_recorded(recorded_as_of, recorded_at),
    )
    return {"claims": [c.model_dump(mode="json") for c in claims], "total": len(claims)}


@router.get("/api/v1/claims/{claim_id}")
async def get_claim(
    claim_id: str,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> Any:
    ctx = get_ctx(request)
    claim = await ctx.registry.store.get_claim(claim_id, principal=principal)
    if claim is None:
        raise NotFoundError("Resource not found")
    if wants_markdown(request):
        return PlainTextResponse(
            content=render_claim_markdown(claim),
            media_type="text/markdown; charset=utf-8",
        )
    return {"claim": claim.model_dump(mode="json")}


@router.post("/api/v1/claims", status_code=201)
async def create_claim(
    payload: ClaimCreateInput,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    # Apply anti-SSRF & query-string secret stripping on evidence_uri
    if payload.provenance and payload.provenance.evidence_uri:
        cleaned = validate_safe_uri(payload.provenance.evidence_uri, field_name="evidence_uri")
        payload.provenance.evidence_uri = validate_no_ssrf(cleaned)
    if payload.expected_data_epoch is None:
        if_match = parse_if_match_epoch(request.headers)
        if if_match is not None:
            payload.expected_data_epoch = if_match

    res = await ctx.registry.store.write_claim(payload, principal=principal)
    ctx.events.publish(
        "claim_written",
        {
            "claim_id": res.claim.claim_id,
            "conflict_detected": res.conflict_detected,
            "data_epoch": res.data_epoch,
        },
    )
    return {
        "claim": res.claim.model_dump(mode="json"),
        "conflict_detected": res.conflict_detected,
        "conflict_set_id": res.conflict_set_id,
        "data_epoch": res.data_epoch,
    }


@router.patch("/api/v1/claims/{claim_id}")
async def patch_claim(
    claim_id: str,
    patch: ClaimUpdateInput,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    if patch.expected_data_epoch is None:
        if_match = parse_if_match_epoch(request.headers)
        if if_match is not None:
            patch.expected_data_epoch = if_match

    res = await ctx.registry.store.update_claim(claim_id, patch, principal=principal)
    ctx.events.publish(
        "claim_written",
        {
            "claim_id": res.claim.claim_id,
            "superseded_claim_id": res.superseded_claim_id,
            "data_epoch": res.data_epoch,
        },
    )
    return {
        "claim": res.claim.model_dump(mode="json"),
        "superseded_claim_id": res.superseded_claim_id,
        "data_epoch": res.data_epoch,
    }


@router.get("/api/v1/inbox")
async def get_inbox(
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    store = ctx.registry.store
    items = await store.query_claims(
        principal=principal,
        epistemic_statuses=["unverified_observation", "candidate_sop"],
    )
    enriched: list[dict[str, Any]] = []
    for c in items:
        dumped = c.model_dump(mode="json")
        subj = await store.get_entity(c.subject_id, principal=principal)
        if subj is not None:
            dumped["subject_canonical_key"] = subj.canonical_key
            dumped["subject_display_name"] = subj.display_name
        enriched.append(dumped)
    return {
        "items": enriched,
        "total": len(enriched),
    }


@router.post("/api/v1/inbox/{claim_id}/approve")
async def approve_inbox_claim(
    claim_id: str,
    request: Request,
    body: InboxActionBody | None = None,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    expected = (body.expected_data_epoch if body else None) or parse_if_match_epoch(request.headers)
    res = await ctx.registry.store.update_claim(
        claim_id,
        ClaimUpdateInput(
            epistemic_status="approved_fact",
            rationale=(body.rationale if body else None) or "Steward inbox approval",
            force_supersede=True,
            expected_data_epoch=expected,
        ),
        principal=principal,
    )
    ctx.events.publish("claim_written", {"claim_id": res.claim.claim_id, "data_epoch": res.data_epoch})
    return {
        "approved": True,
        "claim": res.claim.model_dump(mode="json"),
        "superseded_claim_id": res.superseded_claim_id,
        "data_epoch": res.data_epoch,
    }


@router.post("/api/v1/inbox/{claim_id}/reject")
async def reject_inbox_claim(
    claim_id: str,
    request: Request,
    body: InboxActionBody | None = None,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    expected = (body.expected_data_epoch if body else None) or parse_if_match_epoch(request.headers)
    res = await ctx.registry.store.update_claim(
        claim_id,
        ClaimUpdateInput(
            epistemic_status="revoked",
            rationale=(body.rationale if body else None) or "Steward inbox rejection",
            force_supersede=True,
            expected_data_epoch=expected,
        ),
        principal=principal,
    )
    ctx.events.publish("claim_written", {"claim_id": res.claim.claim_id, "data_epoch": res.data_epoch})
    return {
        "rejected": True,
        "claim": res.claim.model_dump(mode="json"),
        "superseded_claim_id": res.superseded_claim_id,
        "data_epoch": res.data_epoch,
    }
