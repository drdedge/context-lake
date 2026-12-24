"""How the wiki is used, for stewards (ADR-019). What each steward may see is decided in ``context_core.usage``."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, Response

from context_core.models import Principal
from context_core.usage_report import usage_report

from context_api.deps import current_principal, get_ctx

router = APIRouter()


@router.get("/api/v1/usage")
async def get_usage(
    request: Request, response: Response, days: Literal["30", "90", "180"] = "30", principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    """The pages people open, those they do not and why, and how searches end. Stewards only."""
    registry = get_ctx(request).registry
    response.headers["Cache-Control"] = "no-store"
    return await usage_report(registry.store, registry.usage, principal, days=int(days))
