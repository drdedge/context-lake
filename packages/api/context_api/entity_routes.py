"""Pages of the wiki: the home stream, entities and search. Counts are taken after access checks."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse

from context_core.exceptions import NotFoundError
from context_core.filing import split_topics
from context_core.models import (
    Principal,
    SearchFilter,
)
from context_core.receipts import build_receipt
from context_core.records import LINKED_TYPES, Directory

from context_api.markdown import render_entity_detail_markdown
from context_api.deps import current_principal, effective_recorded, get_ctx, parse_dt, wants_markdown

router = APIRouter()


@router.get("/api/v1/stream")
async def get_stream(
    request: Request,
    topic: str | None = None,
    entity_type: str | None = None,
    conflicts_only: bool = False,
    as_of: str | None = None,
    recorded_as_of: str | None = None,
    recorded_at: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    store = ctx.registry.store
    eff_as_of = parse_dt(as_of)
    eff_rec = effective_recorded(recorded_as_of, recorded_at)

    entities = await store.list_entities(
        principal=principal,
        entity_types=[entity_type] if entity_type else None,
        topic_slug=topic,
        limit=None,
        offset=0,
    )
    claims = await store.query_claims(
        principal=principal,
        as_of=eff_as_of,
        recorded_as_of=eff_rec,
    )
    open_conflicts = await store.list_conflicts(principal=principal, status="open")
    attachments = await store.list_topic_attachments(principal=principal)
    topics_by_id = {t.topic_id: t.slug for t in await store.list_topics(principal=principal)}
    bindings = await store.list_skill_bindings()
    positions = await store.list_positions(principal=principal)
    coverages = await store.list_coverages(principal=principal)

    auth_eids = {e.entity_id for e in entities}
    edge_counts: dict[str, int] = {e.entity_id: 0 for e in entities}
    for c in claims:
        if c.subject_id in auth_eids:
            edge_counts[c.subject_id] += 1
        if c.object_entity_id and c.object_entity_id in auth_eids:
            edge_counts[c.object_entity_id] += 1
    for p in positions:
        for eid in (p.vehicle_entity_id, p.instrument_entity_id, p.issuer_entity_id):
            if eid in auth_eids:
                edge_counts[eid] += 1
    for cov in coverages:
        if cov.issuer_entity_id in auth_eids:
            edge_counts[cov.issuer_entity_id] += 1

    skill_counts: dict[str, int] = {e.entity_id: 0 for e in entities}
    for sb in bindings:
        if sb.active and sb.skill_entity_id in auth_eids and sb.target_entity_id in auth_eids:
            skill_counts[sb.target_entity_id] += 1
            edge_counts[sb.target_entity_id] += 1
            edge_counts[sb.skill_entity_id] += 1

    conflict_counts: dict[str, int] = {e.entity_id: 0 for e in entities}
    for cf in open_conflicts:
        if cf.subject_id in auth_eids:
            conflict_counts[cf.subject_id] += 1

    topics_for_ent: dict[str, list[str]] = {}
    for att in attachments:
        slug = topics_by_id.get(att.topic_id)
        if slug and att.target_id in auth_eids:
            topics_for_ent.setdefault(att.target_id, []).append(slug)

    obs_by_ent: dict[str, int] = {e.entity_id: 0 for e in entities}
    domain_by_ent: dict[str, str] = {}
    cov_by_ent: dict[str, str] = {cov.issuer_entity_id: cov.coverage_status for cov in coverages}
    total_obs = 0
    for c in claims:
        if c.subject_id in auth_eids:
            if c.facets.domain_nature == "financial" or c.subject_id not in domain_by_ent:
                domain_by_ent[c.subject_id] = c.facets.domain_nature
        if c.epistemic_status in ("unverified_observation", "candidate_sop"):
            total_obs += 1
            if c.subject_id in auth_eids:
                obs_by_ent[c.subject_id] += 1

    stream_items: list[dict[str, Any]] = []
    for e in entities:
        if e.status == "archived":
            continue
        oc = conflict_counts.get(e.entity_id, 0)
        if conflicts_only and oc == 0:
            continue
        status_badge = (
            "disputed"
            if oc > 0
            else ("unverified_observation" if obs_by_ent.get(e.entity_id, 0) > 0 else "approved_fact")
        )
        stream_items.append(
            {
                "id": e.entity_id,
                "entity_id": e.entity_id,
                "canonical_key": e.canonical_key,
                "display_name": e.display_name,
                "entity_type": e.entity_type,
                "description": e.description,
                "wall_side": e.wall_side.value,
                "edge_count": edge_counts.get(e.entity_id, 0),
                "skill_count": skill_counts.get(e.entity_id, 0),
                "open_conflict_count": oc,
                "has_conflict": oc > 0,
                "observation_count": obs_by_ent.get(e.entity_id, 0),
                "epistemic_status": status_badge,
                "epistemic_badge": status_badge,
                "domain_nature": domain_by_ent.get(e.entity_id, "non_financial"),
                "coverage_status": cov_by_ent.get(e.entity_id),
                "topics": sorted(set(topics_for_ent.get(e.entity_id, []))),
                "updated_at": e.updated_at.isoformat().replace("+00:00", "Z"),
            }
        )

    # Sort conflicts first, then higher degree, then canonical_key for calm scannability
    stream_items.sort(
        key=lambda item: (-item["open_conflict_count"], -item["edge_count"], item["canonical_key"])
    )
    paged = stream_items[offset : offset + limit]
    epochs = await store.get_epochs()
    return {
        "items": paged,
        "counts": {
            "entities": len(stream_items),
            "open_conflicts": len(open_conflicts),
            "observations": total_obs,
        },
        "data_epoch": epochs.data_epoch,
        "policy_epoch": epochs.policy_epoch,
    }


@router.get("/api/v1/entities")
async def list_entities(
    request: Request,
    entity_type: str | None = None,
    topic: str | None = None,
    domain_nature: Literal["financial", "non_financial"] | None = None,
    modality: Literal["quantitative", "qualitative"] | None = None,
    epistemic_temporal: Literal["actual", "estimate", "forecast", "guidance", "pro_forma"] | None = None,
    actual_stage: Literal["prelim", "unaudited", "audited", "restated"] | None = None,
    ingestion_channel: Literal["automated_feed", "manual_upload", "human_authored", "agent_extracted"] | None = None,
    coverage_status: str | None = None,
    conflicts_only: bool = False,
    q: str | None = None,
    as_of: str | None = None,
    recorded_as_of: str | None = None,
    recorded_at: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    store = ctx.registry.store
    eff_as_of = parse_dt(as_of)
    eff_rec = effective_recorded(recorded_as_of, recorded_at)

    entities = await store.list_entities(
        principal=principal,
        entity_types=[entity_type] if entity_type else None,
        topic_slug=topic,
        limit=None,
        offset=0,
        shared=True,
    )
    claims = await store.visible_claims(
        principal=principal,
        as_of=eff_as_of,
        recorded_as_of=eff_rec,
    )
    open_conflicts = await store.list_conflicts(principal=principal, status="open")
    coverages = await store.list_coverages(principal=principal)
    attachments = await store.list_topic_attachments(principal=principal)
    topics_by_id = {t.topic_id: t.slug for t in await store.list_topics(principal=principal)}

    claims_by_subj: dict[str, list[Any]] = {}
    for c in claims:
        claims_by_subj.setdefault(c.subject_id, []).append(c)

    conflicts_by_subj: dict[str, int] = {}
    for cf in open_conflicts:
        conflicts_by_subj[cf.subject_id] = conflicts_by_subj.get(cf.subject_id, 0) + 1

    cov_by_issuer: dict[str, str] = {}
    for cov in coverages:
        cov_by_issuer[cov.issuer_entity_id] = cov.coverage_status

    topics_by_ent: dict[str, list[str]] = {}
    for att in attachments:
        slug = topics_by_id.get(att.topic_id)
        if slug:
            topics_by_ent.setdefault(att.target_id, []).append(slug)

    # Compute strictly post-ACL facet counts over authorized claims/entities BEFORE facet narrowing
    facet_counts: dict[str, dict[str, int]] = {
        "domain_nature": {},
        "modality": {},
        "epistemic_temporal": {},
        "ingestion_channel": {},
        "entity_type": {},
        "coverage_status": {},
    }
    auth_eids = {e.entity_id for e in entities}
    for e in entities:
        et = e.entity_type
        facet_counts["entity_type"][et] = facet_counts["entity_type"].get(et, 0) + 1
        cs = cov_by_issuer.get(e.entity_id)
        if cs:
            facet_counts["coverage_status"][cs] = facet_counts["coverage_status"].get(cs, 0) + 1
    for c in claims:
        if c.subject_id not in auth_eids:
            continue
        facet_counts["domain_nature"][c.facets.domain_nature] = (
            facet_counts["domain_nature"].get(c.facets.domain_nature, 0) + 1
        )
        facet_counts["modality"][c.facets.modality] = (
            facet_counts["modality"].get(c.facets.modality, 0) + 1
        )
        facet_counts["epistemic_temporal"][c.facets.epistemic_temporal] = (
            facet_counts["epistemic_temporal"].get(c.facets.epistemic_temporal, 0) + 1
        )
        facet_counts["ingestion_channel"][c.facets.ingestion_channel] = (
            facet_counts["ingestion_channel"].get(c.facets.ingestion_channel, 0) + 1
        )

    def _claim_matches_facets(c: Any) -> bool:
        if domain_nature and c.facets.domain_nature != domain_nature:
            return False
        if modality and c.facets.modality != modality:
            return False
        if epistemic_temporal and c.facets.epistemic_temporal != epistemic_temporal:
            return False
        if actual_stage and c.facets.actual_stage != actual_stage:
            return False
        if ingestion_channel and c.facets.ingestion_channel != ingestion_channel:
            return False
        return True

    has_claim_facet = any(
        x is not None for x in (domain_nature, modality, epistemic_temporal, actual_stage, ingestion_channel)
    )
    q_low = (q or "").strip().lower()

    filtered: list[dict[str, Any]] = []
    for e in entities:
        if e.status == "archived":
            continue
        ent_claims = claims_by_subj.get(e.entity_id, [])
        if has_claim_facet and not any(_claim_matches_facets(c) for c in ent_claims):
            continue
        if coverage_status and cov_by_issuer.get(e.entity_id) != coverage_status:
            continue
        oc = conflicts_by_subj.get(e.entity_id, 0)
        if conflicts_only and oc == 0:
            continue
        if q_low:
            hay = " ".join([e.display_name, e.canonical_key, e.description, *e.aliases]).lower()
            if q_low not in hay and not any(q_low in c.object_value.lower() or q_low in c.predicate.lower() for c in ent_claims):
                continue

        dom_nat = (
            "financial"
            if any(c.facets.domain_nature == "financial" for c in ent_claims)
            else ("non_financial" if ent_claims else None)
        )
        mod = ent_claims[0].facets.modality if ent_claims else None
        ep_temp = ent_claims[0].facets.epistemic_temporal if ent_claims else None
        ing_ch = ent_claims[0].facets.ingestion_channel if ent_claims else None
        filtered.append(
            {
                "entity_id": e.entity_id,
                "canonical_key": e.canonical_key,
                "display_name": e.display_name,
                "entity_type": e.entity_type,
                "description": e.description,
                "aliases": e.aliases,
                "wall_side": e.wall_side.value,
                "status": e.status,
                "owner_group": e.owner_group,
                "topics": sorted(set(topics_by_ent.get(e.entity_id, []))),
                "claim_count": len(ent_claims),
                "edge_count": len(ent_claims),
                "open_conflict_count": oc,
                "has_conflict": oc > 0,
                "epistemic_badge": "disputed" if oc > 0 else "approved_fact",
                "coverage_status": cov_by_issuer.get(e.entity_id),
                "domain_nature": dom_nat,
                "modality": mod,
                "epistemic_temporal": ep_temp,
                "ingestion_channel": ing_ch,
                "updated_at": e.updated_at.isoformat().replace("+00:00", "Z"),
            }
        )

    total = len(filtered)
    paged = filtered[offset : offset + limit]
    epochs = await store.get_epochs()
    return {
        "items": paged,
        "total": total,
        "facet_counts": facet_counts,
        "data_epoch": epochs.data_epoch,
        "policy_epoch": epochs.policy_epoch,
    }


@router.get("/api/v1/entities/{id_or_key:path}")
async def get_entity_detail(
    id_or_key: str,
    request: Request,
    as_of: str | None = None,
    recorded_as_of: str | None = None,
    recorded_at: str | None = None,
    principal: Principal = Depends(current_principal),
) -> Any:
    ctx = get_ctx(request)
    store = ctx.registry.store
    eff_as_of = parse_dt(as_of)
    eff_rec = effective_recorded(recorded_as_of, recorded_at)

    entity = await store.get_entity(id_or_key, principal=principal)
    if entity is None:
        raise NotFoundError("Resource not found")

    claims = await store.query_claims(
        principal=principal,
        subject_ids=[entity.entity_id],
        as_of=eff_as_of,
        recorded_as_of=eff_rec,
    )
    incoming_claims = await store.query_claims(
        principal=principal,
        object_entity_ids=[entity.entity_id],
        as_of=eff_as_of,
        recorded_as_of=eff_rec,
    )
    identifiers = await store.list_identifiers(
        entity.entity_id, as_of=eff_as_of, recorded_as_of=eff_rec
    )
    lineage = await store.list_lineage_events(entity.entity_id, principal=principal)
    conflicts = await store.list_conflicts(
        principal=principal, status="open", subject_id=entity.entity_id
    )
    positions = await store.list_positions(
        principal=principal,
        vehicle_id=entity.entity_id if entity.entity_type == "legal_vehicle" else None,
        issuer_id=entity.entity_id if entity.entity_type == "issuer" else None,
    )
    if entity.entity_type not in ("legal_vehicle", "issuer"):
        positions = []
    coverages = (
        await store.list_coverages(principal=principal, issuer_id=entity.entity_id)
        if entity.entity_type == "issuer"
        else []
    )
    all_bindings = await store.list_skill_bindings()
    skill_bindings_dtos: list[dict[str, Any]] = []
    for sb in all_bindings:
        if sb.target_entity_id == entity.entity_id or sb.skill_entity_id == entity.entity_id:
            sk_ent = await store.get_entity(sb.skill_entity_id, principal=principal)
            item = sb.model_dump(mode="json")
            if sk_ent is not None:
                item["skill_name"] = sk_ent.display_name
                item["skill_canonical_key"] = sk_ent.canonical_key
            skill_bindings_dtos.append(item)
    attachments = await store.list_topic_attachments(principal=principal, target_id=entity.entity_id)
    all_topics = {t.topic_id: t for t in await store.list_topics(principal=principal)}
    topics = [all_topics[a.topic_id].model_dump(mode="json") for a in attachments if a.topic_id in all_topics]

    backlinks: list[dict[str, Any]] = []
    for inc in incoming_claims:
        subj = await store.get_entity(inc.subject_id, principal=principal)
        if subj is None:
            continue
        backlinks.append(
            {
                "claim_id": inc.claim_id,
                "entity_id": subj.entity_id,
                "canonical_key": subj.canonical_key,
                "display_name": subj.display_name,
                "entity_type": subj.entity_type,
                "source_entity_id": subj.entity_id,
                "source_canonical_key": subj.canonical_key,
                "source_display_name": subj.display_name,
                "source_entity_type": subj.entity_type,
                "predicate": inc.predicate,
                "direction": "in",
                "context_purpose": inc.context_purpose,
                "epistemic_status": inc.epistemic_status,
            }
        )

    named = {b["entity_id"] for b in backlinks}
    linkable = (
        await store.list_entities(principal=principal, entity_types=sorted(LINKED_TYPES), limit=None)
        if entity.entity_type in LINKED_TYPES
        else []
    )
    for source, means, target in Directory(linkable).record_links():
        if target.entity_id != entity.entity_id or source.entity_id in named:
            continue
        backlinks.append(
            {
                "claim_id": f"record:{source.entity_id}:{means}",
                "entity_id": source.entity_id,
                "canonical_key": source.canonical_key,
                "display_name": source.display_name,
                "entity_type": source.entity_type,
                "source_entity_id": source.entity_id,
                "source_canonical_key": source.canonical_key,
                "source_display_name": source.display_name,
                "source_entity_type": source.entity_type,
                "predicate": means.replace(" ", "_"),
                "direction": "in",
                "context_purpose": "record",
                "epistemic_status": "approved_fact",
            }
        )

    epochs = await store.get_epochs()
    receipt = build_receipt(
        principal=principal,
        epochs=epochs,
        as_of=eff_as_of,
        recorded_as_of=eff_rec,
        claims=claims,
        conflicts=conflicts,
        tool_or_endpoint="api.get_entity",
    )
    await store.record_receipt(receipt)

    detail = {
        "entity": entity.model_dump(mode="json"),
        "identifiers": [i.model_dump(mode="json") for i in identifiers],
        "lineage": [ev.model_dump(mode="json") for ev in lineage],
        "facts": [c.model_dump(mode="json") for c in claims if c.channel == "fact"],
        "directives": [c.model_dump(mode="json") for c in claims if c.channel == "directive"],
        "conflicts": [cf.model_dump(mode="json") for cf in conflicts],
        "positions": [p.model_dump(mode="json") for p in positions],
        "coverages": [cv.model_dump(mode="json") for cv in coverages],
        "skill_bindings": skill_bindings_dtos,
        "topics": topics,
        "backlinks": backlinks,
        "receipt_id": receipt.receipt_id,
    }
    if wants_markdown(request):
        return PlainTextResponse(
            content=render_entity_detail_markdown(detail),
            media_type="text/markdown; charset=utf-8",
        )
    return detail


#: How usage counts name results that are not pages. A topic's key already starts with "topic:".
_USAGE_KEY = {"knowledge_item": "guide:"}


@router.get("/api/v1/search")
async def search_lake(
    request: Request,
    q: str = "",
    entity_type: str | None = None,
    topic: str | None = None,
    topics: str | None = Query(default=None, description="Topic ids, comma-separated: any within one hierarchy, all across hierarchies"),
    domain_nature: Literal["financial", "non_financial"] | None = None,
    modality: Literal["quantitative", "qualitative"] | None = None,
    epistemic_temporal: Literal["actual", "estimate", "forecast", "guidance", "pro_forma"] | None = None,
    ingestion_channel: Literal["automated_feed", "manual_upload", "human_authored", "agent_extracted"] | None = None,
    as_of: str | None = None,
    recorded_as_of: str | None = None,
    recorded_at: str | None = None,
    limit: int = Query(default=25, ge=1, le=100),
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    eff_as_of = parse_dt(as_of)
    eff_rec = effective_recorded(recorded_as_of, recorded_at)
    flt = SearchFilter(
        entity_types=[entity_type] if entity_type else None,
        topic_slug=topic,
        topics=split_topics(topics) or None,
        domain_nature=domain_nature,
        modality=modality,
        epistemic_temporal=epistemic_temporal,
        ingestion_channel=ingestion_channel,
        as_of=eff_as_of,
        recorded_as_of=eff_rec,
        limit=limit,
    )
    hits = await ctx.registry.retrieval.search(q, flt=flt, principal=principal, limit=limit)
    ctx.registry.usage.searched(
        principal, q, ((_USAGE_KEY.get(h.hit_type, "") + h.canonical_key, not h.matched) for h in hits if h.hit_type != "memory"), "people")
    epochs = await ctx.registry.store.get_epochs()
    receipt = build_receipt(
        principal=principal,
        epochs=epochs,
        as_of=eff_as_of,
        recorded_as_of=eff_rec,
        claim_ids=[h.id for h in hits if h.hit_type == "claim"],
        redacted_evidence_claim_ids=[h.id for h in hits if h.hit_type == "claim" and h.evidence_redacted],
        memory_ids=[h.id for h in hits if h.hit_type == "memory"],
        tool_or_endpoint="api.search",
    )
    await ctx.registry.store.record_receipt(receipt)
    hits_out: list[dict[str, Any]] = []
    for h in hits:
        dumped = h.model_dump(mode="json")
        dumped["kind"] = h.hit_type
        dumped["title"] = h.display_name
        dumped["subtitle"] = h.summary or h.snippet or ""
        hits_out.append(dumped)
    return {
        "hits": hits_out,
        "total": len(hits_out),
        "receipt_id": receipt.receipt_id,
    }
