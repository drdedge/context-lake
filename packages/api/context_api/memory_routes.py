"""The personal layer: notes, comparison with shared knowledge, and the watchlist."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from context_core.compression import ensure_utc
from context_core.exceptions import (
    NotFoundError,
    SurfacePolicyError,
)
from context_core.models import (
    MemoryUpsertInput,
    Principal,
    WatchlistUpdateInput,
)
from context_core.receipts import build_receipt

from context_api.deps import current_principal, get_ctx

router = APIRouter()


class MemoryCompareBody(BaseModel):
    as_of: datetime | None = None


class MemoryUpdateBody(BaseModel):
    scope_type: Literal["user", "user_x_skill", "run"] | None = None
    skill_id: str | None = None
    key: str | None = None
    content: str | None = None
    tags: list[str] | None = None
    linked_entity_ids: list[str] | None = None
    linked_topic_ids: list[str] | None = None


def _memory_disabled_reason(principal: Principal) -> str:
    if principal.channel_mode == "shared":
        return "Personal context disabled in shared channel"
    if principal.actor_mode == "service":
        return "Personal context disabled for service identity"
    return "Personal context unavailable"


@router.get("/api/v1/memory/me")
async def get_memory_me(
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    if not ctx.registry.policy.is_memory_allowed(principal):
        return {
            "memory_enabled": False,
            "disabled_reason": _memory_disabled_reason(principal),
            "notes": [],
            "items": [],
            "watchlist": None,
            "alerts": [],
        }
    notes = await ctx.registry.store.list_memories(principal=principal)
    wl = await ctx.registry.store.get_watchlist(principal=principal)
    dumped = [n.model_dump(mode="json") for n in notes]
    return {
        "memory_enabled": True,
        "disabled_reason": None,
        "notes": dumped,
        "items": dumped,
        "watchlist": wl.model_dump(mode="json"),
        "alerts": [a.model_dump(mode="json") for a in wl.alerts],
    }


@router.get("/api/v1/memory/notes")
async def list_memory_notes(
    request: Request,
    skill_id: str | None = None,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    if not ctx.registry.policy.is_memory_allowed(principal):
        return {
            "memory_enabled": False,
            "disabled_reason": _memory_disabled_reason(principal),
            "items": [],
        }
    notes = await ctx.registry.store.list_memories(principal=principal, skill_id=skill_id)
    return {
        "memory_enabled": True,
        "disabled_reason": None,
        "items": [n.model_dump(mode="json") for n in notes],
    }


@router.post("/api/v1/memory/notes", status_code=201)
async def create_memory_note(
    body: MemoryUpsertInput,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    if not ctx.registry.policy.is_memory_allowed(principal):
        raise SurfacePolicyError(_memory_disabled_reason(principal))
    saved = await ctx.registry.store.upsert_memory(body, principal=principal)
    return {"memory": saved.model_dump(mode="json")}


@router.put("/api/v1/memory/notes/{memory_id}")
async def update_memory_note(
    memory_id: str,
    body: MemoryUpdateBody,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    if not ctx.registry.policy.is_memory_allowed(principal):
        raise SurfacePolicyError(_memory_disabled_reason(principal))
    existing = await ctx.registry.store.get_memory(memory_id, principal=principal)
    if existing is None:
        raise NotFoundError("Memory note not found")
    payload = MemoryUpsertInput(
        memory_id=memory_id,
        scope_type=body.scope_type or existing.scope_type,
        skill_id=body.skill_id if body.skill_id is not None else existing.skill_id,
        key=body.key if body.key is not None else existing.key,
        content=body.content if body.content is not None else existing.content,
        tags=body.tags if body.tags is not None else existing.tags,
        linked_entity_ids=(
            body.linked_entity_ids if body.linked_entity_ids is not None else existing.linked_entity_ids
        ),
        linked_topic_ids=(
            body.linked_topic_ids if body.linked_topic_ids is not None else existing.linked_topic_ids
        ),
    )
    saved = await ctx.registry.store.upsert_memory(payload, principal=principal)
    return {"memory": saved.model_dump(mode="json")}


@router.delete("/api/v1/memory/notes/{memory_id}")
async def delete_memory_note(
    memory_id: str,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    if not ctx.registry.policy.is_memory_allowed(principal):
        raise SurfacePolicyError(_memory_disabled_reason(principal))
    deleted = await ctx.registry.store.delete_memory(memory_id, principal=principal)
    if not deleted:
        raise NotFoundError("Memory note not found")
    return {"deleted": True}


@router.post("/api/v1/memory/notes/{memory_id}/compare")
async def compare_memory_note(
    memory_id: str,
    request: Request,
    body: MemoryCompareBody | None = None,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    if not ctx.registry.policy.is_memory_allowed(principal):
        raise SurfacePolicyError(_memory_disabled_reason(principal))
    store = ctx.registry.store
    note = await store.get_memory(memory_id, principal=principal)
    if note is None:
        raise NotFoundError("Memory note not found")

    eff_as_of = ensure_utc(body.as_of) if body and body.as_of else None
    matching_claims: list[Any] = []
    if note.linked_entity_ids:
        matching_claims = await store.query_claims(
            principal=principal,
            subject_ids=note.linked_entity_ids,
            as_of=eff_as_of,
        )
    if not matching_claims:
        hits = await ctx.registry.retrieval.search(note.key.replace("-", " "), principal=principal, limit=5)
        eids = [h.id for h in hits if h.hit_type == "entity" and not h.matched]
        if eids:
            matching_claims = await store.query_claims(
                principal=principal, subject_ids=eids, as_of=eff_as_of
            )

    firm_claims = [c for c in matching_claims if c.scope_type in ("firm", "project", "skill")][:10]
    disputed_count = sum(1 for c in firm_claims if c.epistemic_status == "disputed")
    if not firm_claims:
        summary = "No matching firm claims found for the linked entities."
    elif disputed_count > 0:
        summary = (
            f"Found {len(firm_claims)} matching firm claim(s) including {disputed_count} disputed claim(s)."
        )
    else:
        summary = (
            f"Found {len(firm_claims)} firm claim(s) for comparison. Your note stays private unless you promote it."
        )

    epochs = await store.get_epochs()
    receipt = build_receipt(
        principal=principal,
        epochs=epochs,
        as_of=eff_as_of,
        claims=firm_claims,
        memories=[note],
        tool_or_endpoint="api.memory.compare",
    )
    await store.record_receipt(receipt)
    return {
        "note": note.model_dump(mode="json"),
        "matching_firm_claims": [c.model_dump(mode="json") for c in firm_claims],
        "divergence_summary": summary,
        "can_promote": True,
        "receipt_id": receipt.receipt_id,
    }


@router.get("/api/v1/memory/watchlist")
async def get_watchlist(
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    if not ctx.registry.policy.is_memory_allowed(principal):
        return {
            "memory_enabled": False,
            "disabled_reason": _memory_disabled_reason(principal),
            "entity_ids": [],
            "topic_ids": [],
            "source_ids": [],
            "alerts": [],
        }
    wl = await ctx.registry.store.get_watchlist(principal=principal)
    return {
        "memory_enabled": True,
        "entity_ids": wl.entity_ids,
        "topic_ids": wl.topic_ids,
        "source_ids": wl.source_ids,
        "alerts": [a.model_dump(mode="json") for a in wl.alerts],
    }


@router.put("/api/v1/memory/watchlist")
async def put_watchlist(
    body: WatchlistUpdateInput,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    if not ctx.registry.policy.is_memory_allowed(principal):
        raise SurfacePolicyError(_memory_disabled_reason(principal))
    wl = await ctx.registry.store.put_watchlist(body, principal=principal)
    return {
        "memory_enabled": True,
        "entity_ids": wl.entity_ids,
        "topic_ids": wl.topic_ids,
        "source_ids": wl.source_ids,
        "alerts": [a.model_dump(mode="json") for a in wl.alerts],
    }
