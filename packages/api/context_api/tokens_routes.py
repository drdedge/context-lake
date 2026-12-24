"""Personal access tokens for MCP and agent scripts (WP2.4). SSO surface only."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from context_api.deps import current_principal, get_ctx
from context_core.exceptions import NotFoundError
from context_core.models import Principal

router = APIRouter()


class TokenCreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    expires_in_days: int = Field(default=90, ge=1, le=365)


@router.post("/api/v1/tokens", status_code=201)
async def create_token(
    body: TokenCreateBody, request: Request, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    store = get_ctx(request).registry.store
    rec, plaintext = await store.create_api_token(
        principal.user_id, body.name.strip(), expires_in_days=body.expires_in_days
    )
    return {
        "token_id": rec["token_id"],
        "name": rec["name"],
        "created_at": rec["created_at"],
        "expires_at": rec["expires_at"],
        "token": plaintext,
    }


@router.get("/api/v1/tokens")
async def list_tokens(request: Request, principal: Principal = Depends(current_principal)) -> list[dict[str, Any]]:
    store = get_ctx(request).registry.store
    rows = await store.list_api_tokens(principal.user_id)
    return [
        {
            "token_id": r["token_id"],
            "name": r["name"],
            "created_at": r["created_at"],
            "expires_at": r["expires_at"],
            "last_used_at": r["last_used_at"],
            "revoked_at": r["revoked_at"],
        }
        for r in rows
    ]


@router.delete("/api/v1/tokens/{token_id}", status_code=204)
async def revoke_token(
    token_id: str, request: Request, principal: Principal = Depends(current_principal)
) -> Response:
    store = get_ctx(request).registry.store
    if not await store.revoke_api_token(principal.user_id, token_id):
        raise NotFoundError(f"Token not found: {token_id}")
    return Response(status_code=204)
