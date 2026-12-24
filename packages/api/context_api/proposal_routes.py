"""Proposals from assistants (ADR-017).

Assistants file, read and withdraw them with their token under /agent/v1. The person approves under /api/v1, which
accepts a sign-in and never a token. There is deliberately no approve route under /agent/v1.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from context_core import proposals
from context_core.models import Principal
from context_mcp.curation_tools import tool_propose

from context_api.deps import current_principal, get_ctx, mark_side, token_principal

router = APIRouter()


class ProposeBody(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    items: list[proposals.ProposalItem] = Field(min_length=1, max_length=proposals.MAX_ITEMS)
    reason: str = Field(default="", max_length=1000)
    skill: str = Field(default="", max_length=80, description="The skill or agent that is asking")


class ApproveBody(BaseModel):
    version: str = Field(min_length=1, description="The version that was on the screen")
    items: list[proposals.ItemDecision] = Field(max_length=proposals.MAX_ITEMS)


# ---------------------------------------------------------------------------
# Assistants (token)
# ---------------------------------------------------------------------------


@router.post("/agent/v1/proposals", status_code=202)
async def propose(body: ProposeBody, request: Request, principal: Principal = Depends(token_principal)) -> dict[str, Any]:
    """Ask the person to approve changes. Nothing is saved until they do, at ``review_url``."""
    return await tool_propose(
        get_ctx(request).mcp_runtime, principal, title=body.title, items=body.items, reason=body.reason, skill=body.skill
    )


@router.get("/agent/v1/proposals")
async def waiting_for_the_person(request: Request, principal: Principal = Depends(token_principal)) -> dict[str, Any]:
    return {"proposals": await proposals.list_waiting(get_ctx(request), principal)}


@router.get("/agent/v1/proposals/{proposal_id}")
async def proposal_results(proposal_id: str, request: Request, principal: Principal = Depends(token_principal)) -> dict[str, Any]:
    """The proposal and what became of each item."""
    return mark_side(await proposals.read_proposal(get_ctx(request), principal, proposal_id), principal)


@router.post("/agent/v1/proposals/{proposal_id}/withdraw")
async def withdraw_proposal(proposal_id: str, request: Request, principal: Principal = Depends(token_principal)) -> dict[str, Any]:
    return await proposals.withdraw(get_ctx(request), principal, proposal_id, by_person=False)


# ---------------------------------------------------------------------------
# The person (signed in)
# ---------------------------------------------------------------------------


@router.get("/api/v1/proposals")
async def my_proposals(request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    return {"proposals": await proposals.list_waiting(get_ctx(request), principal)}


@router.get("/api/v1/proposals/{proposal_id}")
async def review_proposal(proposal_id: str, request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    return await proposals.read_proposal(get_ctx(request), principal, proposal_id)


@router.post("/api/v1/proposals/{proposal_id}/approve")
async def approve_proposal(
    proposal_id: str, body: ApproveBody, request: Request, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    ctx = get_ctx(request)
    done = await proposals.approve(ctx, principal, proposal_id, version=body.version, decisions=body.items)
    if any(i["status"] == "saved" for i in done["items"]):
        epochs = await ctx.registry.store.get_epochs()
        ctx.events.publish("epoch_updated", {"reason": "proposal_approved", "data_epoch": epochs.data_epoch})
    return done


@router.post("/api/v1/proposals/{proposal_id}/decline")
async def decline_proposal(proposal_id: str, request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    return await proposals.withdraw(get_ctx(request), principal, proposal_id, by_person=True)
