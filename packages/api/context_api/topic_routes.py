"""Topics and what is filed under them."""

from __future__ import annotations

import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from context_core.change_service import MAX_TOPICS_PER_PAGE
from context_core.contents import current, is_guide
from context_core.exceptions import (
    NotFoundError,
    ValidationError,
)
from context_core.filing import hierarchy_trees, split_topics
from context_core.models import (
    Principal,
    Topic,
    TopicPatchInput,
)
from context_core.versioning import ChangeItemInput

from context_api.deps import current_principal, effective_recorded, get_ctx, parse_dt

router = APIRouter()

_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9-]+")


class TopicCreateBody(BaseModel):
    slug: str
    pref_label: str
    alt_labels: list[str] = Field(default_factory=list)
    broader_topic_id: str | None = None
    related_topic_ids: list[str] = Field(default_factory=list)
    topic_kind: Literal["curated_core", "emergent_candidate", "merged_alias"] = "emergent_candidate"
    owner_group: str = "fund-stewards"


@router.get("/api/v1/topics")
async def list_topics(
    request: Request,
    include_archived: bool = False,
    as_of: str | None = None,
    recorded_as_of: str | None = None,
    recorded_at: str | None = None,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    store = ctx.registry.store
    eff_as_of = parse_dt(as_of)
    eff_rec = effective_recorded(recorded_as_of, recorded_at)

    topics = await store.list_topics(principal=principal, include_archived=include_archived)
    attachments = await store.list_topic_attachments(principal=principal)
    auth_eids = {e.entity_id for e in await store.list_entities(principal=principal, limit=None, shared=True)}
    auth_cids: set[str] = set()
    if any(att.target_type == "claim" for att in attachments):
        auth_cids = {c.claim_id for c in await store.visible_claims(principal=principal, as_of=eff_as_of, recorded_as_of=eff_rec)}
    auth_kids = {k.item_id for k in await store.list_knowledge_items(principal=principal)}

    counts_map: dict[str, dict[str, int]] = {
        t.topic_id: {"entity_count": 0, "claim_count": 0, "artifact_count": 0, "authorized_item_count": 0}
        for t in topics
    }
    for att in attachments:
        if att.topic_id not in counts_map:
            continue
        if att.target_type == "claim":
            if att.target_id not in auth_cids:
                continue
            counts_map[att.topic_id]["claim_count"] += 1
            counts_map[att.topic_id]["authorized_item_count"] += 1
        elif att.target_type == "artifact":
            if att.target_id not in auth_kids:
                continue
            counts_map[att.topic_id]["artifact_count"] += 1
            counts_map[att.topic_id]["authorized_item_count"] += 1
        else:
            if att.target_id not in auth_eids:
                continue
            counts_map[att.topic_id]["entity_count"] += 1
            counts_map[att.topic_id]["authorized_item_count"] += 1

    topic_dtos: list[dict[str, Any]] = []
    dto_by_id: dict[str, dict[str, Any]] = {}
    for t in topics:
        c = counts_map[t.topic_id]
        item = {
            **t.model_dump(mode="json"),
            "topic": t.model_dump(mode="json"),
            "item_count": c["authorized_item_count"],
            **c,
        }
        topic_dtos.append(item)
        dto_by_id[t.topic_id] = item

    # Build hierarchical tree rooted at top-level topics (broader_topic_id is None)
    children_map: dict[str, list[str]] = {}
    roots: list[str] = []
    for t in topics:
        if t.broader_topic_id and t.broader_topic_id in dto_by_id:
            children_map.setdefault(t.broader_topic_id, []).append(t.topic_id)
        else:
            roots.append(t.topic_id)

    def _build_node(tid: str, seen: set[str]) -> dict[str, Any]:
        seen.add(tid)
        base = dto_by_id[tid]
        kids = [
            _build_node(cid, seen)
            for cid in children_map.get(tid, [])
            if cid not in seen
        ]
        subtree_total = base["authorized_item_count"] + sum(k["subtree_item_count"] for k in kids)
        return {
            **base,
            "subtree_item_count": subtree_total,
            "children": kids,
        }

    tree = [_build_node(rid, set()) for rid in roots]
    return {"topics": topic_dtos, "tree": tree}


@router.get("/api/v1/hierarchies")
async def list_hierarchies(request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """The firm's hierarchies as trees, with how many pages the caller can read under each topic (ADR-018)."""
    ctx = get_ctx(request)
    return await hierarchy_trees(ctx.registry.store, principal, ctx.org.hierarchies if ctx.org else None)


class FilingBody(BaseModel):
    topics: list[str] = Field(max_length=MAX_TOPICS_PER_PAGE, description="Every topic id the page should be filed under")
    reason: str = Field(default="", max_length=2000)


@router.get("/api/v1/guides/{item_id:path}")
async def get_guide(item_id: str, request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """One guide to read. A guide the caller may not read looks the same as one that does not exist."""
    guides = await get_ctx(request).registry.store.list_knowledge_items(principal=principal)
    guide = next((g for g in guides if g.item_id == item_id and is_guide(g)), None)
    if guide is None:
        raise NotFoundError("Resource not found")
    get_ctx(request).registry.usage.opened(principal, f"guide:{guide.item_id}")
    return {"guide": {"id": guide.item_id, "title": guide.display_name, "markdown": guide.body_markdown,
                      "wall_side": guide.wall_side, "topics": list(guide.topics)}}


@router.put("/api/v1/filing/{key:path}", response_model=None)
async def file_page(
    key: str, body: FilingBody, request: Request, principal: Principal = Depends(current_principal)
) -> JSONResponse:
    """Propose which topics a page is filed under. The page's stewards approve it like any other edit."""
    ctx = get_ctx(request)
    page = await ctx.registry.store.get_entity(key, principal=principal)
    if page is None:
        raise NotFoundError("Resource not found")
    svc = ctx.registry.versions
    cs = await svc.propose(
        title=f"File {page.display_name} under topics",
        reason=body.reason,
        items=[ChangeItemInput(
            record_type="entity", op="upsert", record_id=page.entity_id,
            payload={"attributes": {**page.attributes, "topics": split_topics(body.topics)}},
        )],
        principal=principal,
    )
    return JSONResponse(status_code=201 if cs.status == "merged" else 202, content={"change_set": svc.view(cs, principal)})


@router.post("/api/v1/topics", status_code=201)
async def create_topic(
    body: TopicCreateBody,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    store = ctx.registry.store
    norm_slug = _SLUG_CLEAN_RE.sub("-", body.slug.strip().lower()).strip("-")
    if not norm_slug:
        raise ValidationError("Topic slug must contain alphanumeric characters")

    topic = Topic(
        topic_id=f"topic:{norm_slug}",
        slug=norm_slug,
        pref_label=body.pref_label.strip(),
        alt_labels=body.alt_labels,
        broader_topic_id=body.broader_topic_id,
        related_topic_ids=body.related_topic_ids,
        topic_kind=body.topic_kind,
        owner_group=body.owner_group,
        status="active",
    )
    saved = await store.upsert_topic(topic)

    # Link into parent topic's narrower_topic_ids if broader_topic_id exists
    if body.broader_topic_id:
        all_topics = await store.list_topics(principal=principal, include_archived=True)
        parent = next((t for t in all_topics if t.topic_id == body.broader_topic_id), None)
        if parent is not None and saved.topic_id not in parent.narrower_topic_ids:
            parent.narrower_topic_ids = [*parent.narrower_topic_ids, saved.topic_id]
            await store.upsert_topic(parent)

    epochs = await store.get_epochs()
    ctx.events.publish("epoch_updated", {"reason": "topic_created", "data_epoch": epochs.data_epoch})
    return {"topic": saved.model_dump(mode="json"), "data_epoch": epochs.data_epoch}


@router.patch("/api/v1/topics/{topic_id:path}")
async def patch_topic(
    topic_id: str,
    body: TopicPatchInput,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    store = ctx.registry.store
    updated = await store.update_topic(topic_id, body, principal=principal)
    epochs = await store.get_epochs()
    ctx.events.publish("epoch_updated", {"reason": "topic_updated", "data_epoch": epochs.data_epoch})
    return {"topic": updated.model_dump(mode="json"), "data_epoch": epochs.data_epoch}


@router.get("/api/v1/topics/{slug}/contents")
async def get_topic_contents(
    slug: str, request: Request, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    """The topic's contents list: topics inside it, guides, then pages by type, one line each."""
    topic, sections = await get_ctx(request).wiki.topic_contents(slug, principal)
    get_ctx(request).registry.usage.opened(principal, f"topic:{topic.slug}")
    # Not the whole record: its links to other topics could name one with nothing the caller may read.
    return {"topic": topic.model_dump(include={"topic_id", "slug", "pref_label"}), "sections": [s.model_dump(mode="json") for s in sections]}


@router.get("/api/v1/topics/{slug}/items")
async def get_topic_items(
    slug: str,
    request: Request,
    as_of: str | None = None,
    recorded_as_of: str | None = None,
    recorded_at: str | None = None,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    store = ctx.registry.store
    eff_as_of = parse_dt(as_of)
    eff_rec = effective_recorded(recorded_as_of, recorded_at)

    topics = await store.list_topics(principal=principal, include_archived=True)
    topic = next((t for t in topics if t.slug == slug or t.topic_id == slug), None)
    if topic is None:
        raise NotFoundError("Topic not found")
    topic = current(topics, topic)  # an old name leads to the topic that replaced it

    attachments = await store.list_topic_attachments(principal=principal, topic_id=topic.topic_id)
    entities_out: list[dict[str, Any]] = []
    claims_out: list[dict[str, Any]] = []
    items_out: list[dict[str, Any]] = []

    all_claims = {
        c.claim_id: c
        for c in await store.query_claims(principal=principal, as_of=eff_as_of, recorded_as_of=eff_rec)
    }
    all_kitems = {k.item_id: k for k in await store.list_knowledge_items(principal=principal)}
    seen_e: set[str] = set()
    seen_c: set[str] = set()
    seen_k: set[str] = set()

    for att in attachments:
        if att.target_type == "claim":
            clm = all_claims.get(att.target_id)
            if clm is not None and clm.claim_id not in seen_c:
                seen_c.add(clm.claim_id)
                claims_out.append(clm.model_dump(mode="json"))
        elif att.target_type == "artifact":
            ki = all_kitems.get(att.target_id)
            if ki is not None and ki.item_id not in seen_k:
                seen_k.add(ki.item_id)
                items_out.append(ki.model_dump(mode="json"))
        else:
            ent = await store.get_entity(att.target_id, principal=principal)
            if ent is not None and ent.entity_id not in seen_e:
                seen_e.add(ent.entity_id)
                entities_out.append(ent.model_dump(mode="json"))

    return {
        "topic": topic.model_dump(mode="json"),
        "entities": entities_out,
        "claims": claims_out,
        "knowledge_items": items_out,
    }
