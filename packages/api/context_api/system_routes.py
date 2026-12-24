"""Health, who am I, demo personas, receipts and live events."""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from sse_starlette.sse import EventSourceResponse

from context_core.access import is_firm_steward
from context_core.exceptions import (
    AuthorizationError,
    NotFoundError,
)
from context_core.models import Principal
from context_core.org import FIRM_ALL_GROUP, FIRM_UNIT_ID

from context_api.deps import current_principal, get_ctx

router = APIRouter()


async def _health_payload(request: Request) -> dict[str, Any]:
    ctx = get_ctx(request)
    epochs = await ctx.registry.store.get_epochs()
    return {
        "status": "ok",
        "data_epoch": epochs.data_epoch,
        "policy_epoch": epochs.policy_epoch,
    }


@router.get("/healthz")
async def healthz(request: Request) -> dict[str, Any]:
    return await _health_payload(request)


@router.get("/api/v1/health")
async def api_health(request: Request) -> dict[str, Any]:
    return await _health_payload(request)


@router.get("/api/v1/me")
async def get_me(
    request: Request, response: Response, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    ctx = get_ctx(request)
    response.headers["Cache-Control"] = "no-store"
    org = getattr(ctx, "org", None)
    return {
        "units": org.unit_chain_info(principal.unit_ids) if org is not None else [],
        "steward_units": sorted(principal.steward_unit_ids),
        "access": "viewer" if principal.viewer_only else "member",
        "viewing": sorted(
            {g.removeprefix("unit:").replace(FIRM_ALL_GROUP, FIRM_UNIT_ID) for g in principal.viewer_groups}
        ),
        "viewing_topics": sorted(principal.viewer_topic_ids),
        "can_assign_viewers": is_firm_steward(principal) or bool(principal.steward_unit_ids),
        "user_id": principal.user_id,
        "display_name": principal.display_name,
        "email": principal.email,
        "roles": sorted(principal.roles),
        "groups": sorted(principal.groups),
        "wall_side": principal.wall_side.value,
        "actor_mode": principal.actor_mode,
        "channel_mode": principal.channel_mode,
        "auth_mode": principal.auth_mode,
        "groups_overage_resolved": principal.groups_overage_resolved,
        "memory_enabled": ctx.registry.policy.is_memory_allowed(principal),
    }


@router.get("/api/v1/personas")
async def list_personas(request: Request) -> dict[str, Any]:
    ctx = get_ctx(request)
    if os.environ.get("ENVIRONMENT", "").lower() == "production" or ctx.auth.auth_mode != "mock":
        raise AuthorizationError("Local mock personas exist only in mock mode")
    return {"personas": ctx.auth.directory.list_personas()}


@router.get("/api/v1/receipts/{receipt_id}")
async def get_receipt(
    receipt_id: str,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    receipt = await ctx.registry.store.get_receipt(receipt_id, principal=principal)
    if receipt is None:
        raise NotFoundError("Receipt not found")
    return {"receipt": receipt.model_dump(mode="json")}


@router.get("/api/v1/events")
async def sse_events(
    request: Request,
    principal: Principal = Depends(current_principal),
) -> EventSourceResponse:
    ctx = get_ctx(request)
    return EventSourceResponse(ctx.events.subscribe())
