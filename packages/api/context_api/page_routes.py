"""New pages made by people in the wiki. Every one is filed as a change set and waits for a steward."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from context_core.change_service import MAX_TOPICS_PER_PAGE
from context_core.models import Principal
from context_core.new_pages import PAGE_REQUEST, asking, new_page_item, page_homes, page_kinds, page_request

from context_api.deps import current_principal, get_ctx
from context_api.versioning_routes import _svc

router = APIRouter()


class NewPageBody(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(min_length=1, max_length=4000, description="What the page is about")
    kind: str = Field(min_length=1, max_length=64, description="An entity type from the options")
    unit_id: str = Field(min_length=1, max_length=128, description="The team, business unit or firm it belongs to")
    topics: list[str] = Field(default_factory=list, max_length=MAX_TOPICS_PER_PAGE, description="Ids of topics to file it under")


@router.get("/api/v1/new-page")
async def new_page_options(request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """Where the caller may add a page, the kinds to choose from, and the side it would be written on."""
    ctx = get_ctx(request)
    return {
        "homes": page_homes(principal, ctx.org),
        "kinds": page_kinds(await ctx.registry.store.list_vocab_terms(vocab="entity_type"), ctx.org),
        "wall_side": principal.wall_side.value,
    }


@router.post("/api/v1/new-page", status_code=202)
async def propose_new_page(
    body: NewPageBody, request: Request, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    ctx = get_ctx(request)
    svc = _svc(request)
    store = ctx.registry.store
    item = new_page_item(
        title=body.title,
        summary=body.summary,
        kind=body.kind,
        unit_id=body.unit_id,
        principal=principal,
        org=ctx.org,
        kinds=page_kinds(await store.list_vocab_terms(vocab="entity_type"), ctx.org),
        readable=await store.list_entities(principal=principal, limit=None),
        topics=body.topics,
    )
    cs = await svc.propose(title=f"New page: {item.payload['display_name']}", items=[item], principal=principal)
    return {"change_set": svc.view(cs, principal)}


class PageRequestBody(BaseModel):
    words: str = Field(min_length=1, max_length=300, description="What the page should be about")
    unit_id: str = Field(min_length=1, max_length=128, description="The team, business unit or firm whose stewards to ask")


@router.post("/api/v1/page-requests", status_code=201)
async def ask_for_page(body: PageRequestBody, request: Request, principal: Principal = Depends(current_principal)) -> dict[str, bool]:
    """Tell the stewards of one of the caller's units that something is missing. They read it in their inbox."""
    ctx = get_ctx(request)
    store = ctx.registry.store
    waiting = await store.query_claims(
        principal=principal, predicates=[PAGE_REQUEST], scope_id=body.unit_id, epistemic_statuses=["unverified_observation"]
    )
    wanted = page_request(words=body.words, unit_id=body.unit_id, principal=principal, org=ctx.org, waiting=waiting)
    if wanted is None:
        return {"sent": True}
    sending = asking.set(True)
    try:
        res = await store.write_claim(wanted, principal=principal)
    finally:
        asking.reset(sending)
    ctx.events.publish("claim_written", {"claim_id": res.claim.claim_id, "data_epoch": res.data_epoch})
    return {"sent": True}
