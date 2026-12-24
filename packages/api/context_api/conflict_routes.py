"""Conflicting claims: list, preview the effect, resolve."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from context_core.compression import ensure_utc
from context_core.exceptions import NotFoundError
from context_core.models import (
    ConflictResolutionInput,
    Principal,
)

from context_api.auth import parse_if_match_epoch
from context_api.deps import current_principal, get_ctx

router = APIRouter()


class ConflictResolveBody(BaseModel):
    winning_claim_id: str | None = None
    replacement_object_value: str | None = None
    valid_from: datetime | None = None
    close_prior_valid_to: datetime | None = None
    rationale: str = "Steward resolution"
    expected_data_epoch: int | None = None


@router.get("/api/v1/conflicts")
async def list_conflicts(
    request: Request,
    status: Literal["open", "resolved", "all"] = "open",
    subject_id: str | None = None,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    store = ctx.registry.store
    resolved_subj = subject_id
    if subject_id:
        ent = await store.get_entity(subject_id, principal=principal)
        if ent is None:
            return {"conflicts": []}
        resolved_subj = ent.entity_id
    conflicts = await store.list_conflicts(principal=principal, status=status, subject_id=resolved_subj)
    return {"conflicts": [cf.model_dump(mode="json") for cf in conflicts]}


@router.get("/api/v1/conflicts/{conflict_set_id}/blast-radius")
async def conflict_blast_radius(
    conflict_set_id: str,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    store = ctx.registry.store
    all_conflicts = await store.list_conflicts(principal=principal, status="all")
    conflict = next((c for c in all_conflicts if c.conflict_set_id == conflict_set_id), None)
    if conflict is None:
        raise NotFoundError("Conflict set not found")

    impact = await ctx.registry.graph.impact_traversal(
        conflict.subject_id, principal=principal, max_depth=5
    )
    bindings = await store.list_skill_bindings(target_entity_id=conflict.subject_id)
    affected_skills: list[dict[str, Any]] = []
    for sb in bindings:
        sk = await store.get_entity(sb.skill_entity_id, principal=principal)
        if sk is not None:
            affected_skills.append(
                {
                    "skill_entity_id": sk.entity_id,
                    "canonical_key": sk.canonical_key,
                    "display_name": sk.display_name,
                    "mapping_purpose": sb.mapping_purpose,
                    "read_mode": sb.read_mode,
                    "required_predicates": sb.required_predicates,
                }
            )
    imp_dumped = impact.model_dump(mode="json")
    return {
        **imp_dumped,
        "conflict_set_id": conflict.conflict_set_id,
        "subject_id": conflict.subject_id,
        "predicate": conflict.predicate,
        "affected_skills": affected_skills,
        "impact": imp_dumped,
    }


@router.post("/api/v1/conflicts/{conflict_set_id}/resolve")
async def resolve_conflict(
    conflict_set_id: str,
    body: ConflictResolveBody,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    store = ctx.registry.store
    expected = body.expected_data_epoch
    if expected is None:
        expected = parse_if_match_epoch(request.headers)

    versions = getattr(ctx.registry, "versions", None)
    visible = await store.list_conflicts(principal=principal, status="all")
    conflict = next((c for c in visible if c.conflict_set_id == conflict_set_id), None)
    if conflict is None:
        raise NotFoundError("Conflict set not found")
    if versions is not None:
        await versions.authorize_conflict(principal, conflict.claim_ids)

    resolved = await store.resolve_conflict(
        ConflictResolutionInput(
            conflict_set_id=conflict_set_id,
            winning_claim_id=body.winning_claim_id,
            replacement_object_value=body.replacement_object_value,
            valid_from=ensure_utc(body.valid_from),
            close_prior_valid_to=ensure_utc(body.close_prior_valid_to),
            rationale=body.rationale,
            expected_data_epoch=expected,
        ),
        principal=principal,
    )
    epochs = await store.get_epochs()

    approved_claim = None
    if resolved.winning_claim_id:
        approved_claim = await store.get_claim(resolved.winning_claim_id, principal=principal)

    bindings = await store.list_skill_bindings(target_entity_id=resolved.subject_id)
    affected_skills = [sb.skill_entity_id for sb in bindings if sb.active]

    ctx.events.publish(
        "conflict_resolved",
        {
            "conflict_set_id": resolved.conflict_set_id,
            "winning_claim_id": resolved.winning_claim_id,
            "data_epoch": epochs.data_epoch,
        },
    )
    return {
        "conflict": resolved.model_dump(mode="json"),
        "approved_claim": approved_claim.model_dump(mode="json") if approved_claim else None,
        "affected_skills": affected_skills,
        "data_epoch": epochs.data_epoch,
    }
