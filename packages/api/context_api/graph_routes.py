"""The graph view and what depends on a record."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request

from context_core.exceptions import NotFoundError
from context_core.models import (
    GraphLens,
    Principal,
    SearchFilter,
)
from context_core.receipts import build_receipt

from context_api.deps import current_principal, effective_recorded, get_ctx, parse_dt

router = APIRouter()


def _normalize_lens(lens: str) -> GraphLens:
    low = (lens or "topic").strip().lower()
    valid = {
        "topic",
        "app",
        "skill",
        "project",
        "issuer",
        "fund_hierarchy",
        "entity",
        "app_skill",
        "personal",
    }
    if low not in valid:
        return "topic"
    return low  # type: ignore[return-value]


def _normalize_direction(direction: str) -> str:
    d = (direction or "both").strip().lower()
    if d == "forward":
        return "out"
    if d == "reverse":
        return "in"
    if d not in ("both", "in", "out"):
        return "both"
    return d


@router.get("/api/v1/graph")
async def get_graph(
    request: Request,
    lens: str = "topic",
    focus_id: str | None = None,
    hops: int = Query(default=2, ge=1, le=3),
    direction: str = "both",
    q: str | None = None,
    topic: str | None = None,
    domain_nature: Literal["financial", "non_financial"] | None = None,
    modality: Literal["quantitative", "qualitative"] | None = None,
    epistemic_temporal: Literal["actual", "estimate", "forecast", "guidance", "pro_forma"] | None = None,
    ingestion_channel: Literal["automated_feed", "manual_upload", "human_authored", "agent_extracted"] | None = None,
    coverage_status: str | None = None,
    conflicts_only: bool = False,
    as_of: str | None = None,
    recorded_as_of: str | None = None,
    recorded_at: str | None = None,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    eff_as_of = parse_dt(as_of)
    eff_rec = effective_recorded(recorded_as_of, recorded_at)
    norm_lens = _normalize_lens(lens)
    norm_dir = _normalize_direction(direction)

    # Zero-leakage guard when caller passes an unauthorized focus_id
    resolved_focus: str | None = focus_id
    if focus_id:
        ent = await ctx.registry.store.get_entity(focus_id, principal=principal)
        if ent is None:
            raise NotFoundError("Resource not found")
        resolved_focus = ent.entity_id

    flt = SearchFilter(
        topic_slug=topic,
        domain_nature=domain_nature,
        modality=modality,
        epistemic_temporal=epistemic_temporal,
        ingestion_channel=ingestion_channel,
        coverage_statuses=[coverage_status] if coverage_status else None,
        conflicts_only=conflicts_only,
        as_of=eff_as_of,
        recorded_as_of=eff_rec,
    )
    payload = await ctx.registry.graph.project_graph(
        principal=principal,
        lens=norm_lens,
        focus_id=resolved_focus,
        hops=max(1, min(int(hops), 3)),
        search_query=q,
        filters=flt,
        as_of=eff_as_of,
        recorded_as_of=eff_rec,
    )

    # Apply directional focus filter when caller requests upstream (in/reverse) or downstream (out/forward)
    if resolved_focus and norm_dir in ("in", "out"):
        if norm_dir == "in":
            kept_edges = [e for e in payload.edges if e.target == resolved_focus or e.direction_role == "upstream"]
        else:
            kept_edges = [e for e in payload.edges if e.source == resolved_focus or e.direction_role == "downstream"]
        kept_node_ids = {resolved_focus}
        for e in kept_edges:
            kept_node_ids.add(e.source)
            kept_node_ids.add(e.target)
        payload.edges = kept_edges
        payload.nodes = [n for n in payload.nodes if n.id in kept_node_ids]
        payload.stats.node_count = len(payload.nodes)
        payload.stats.edge_count = len(payload.edges)
        payload.stats.orphan_count = sum(1 for n in payload.nodes if n.is_orphan)

    epochs = await ctx.registry.store.get_epochs()
    receipt = build_receipt(
        principal=principal,
        epochs=epochs,
        as_of=eff_as_of,
        recorded_as_of=eff_rec,
        tool_or_endpoint="api.graph",
    )
    await ctx.registry.store.record_receipt(receipt)
    data = payload.model_dump(mode="json")
    data["receipt_id"] = receipt.receipt_id
    return data


@router.get("/api/v1/map/impact/{node_id:path}")
async def get_impact(
    node_id: str,
    request: Request,
    max_depth: int = Query(default=5, ge=1, le=8),
    as_of: str | None = None,
    recorded_as_of: str | None = None,
    recorded_at: str | None = None,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    eff_as_of = parse_dt(as_of)
    eff_rec = effective_recorded(recorded_as_of, recorded_at)
    impact = await ctx.registry.graph.impact_traversal(
        node_id,
        principal=principal,
        max_depth=max_depth,
        as_of=eff_as_of,
        recorded_as_of=eff_rec,
    )
    epochs = await ctx.registry.store.get_epochs()
    receipt = build_receipt(
        principal=principal,
        epochs=epochs,
        as_of=eff_as_of,
        recorded_as_of=eff_rec,
        tool_or_endpoint="api.map.impact",
    )
    await ctx.registry.store.record_receipt(receipt)
    data = impact.model_dump(mode="json")
    data["receipt_id"] = receipt.receipt_id
    return data
