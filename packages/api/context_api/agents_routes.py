"""Hosted agents, for the stewards they work for (ADR-020). Who may see and do what is decided in ``AgentService``."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from context_core.agent_service import KEY_DAYS, AgentService
from context_core.models import Principal

from context_api.deps import current_principal, get_ctx

router = APIRouter()


def _agents(request: Request) -> AgentService:
    return get_ctx(request).agents


class KeyBody(BaseModel):
    unit_id: str
    agent_id: str | None = Field(default=None, description="Leave out for a key for every agent that may work in the unit")
    days: int = KEY_DAYS


@router.get("/api/v1/agents")
async def get_agents(request: Request, response: Response, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return await _agents(request).overview(principal)


@router.post("/api/v1/agents/keys", status_code=201)
async def create_agent_keys(
    body: KeyBody, request: Request, response: Response, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    """The keys are in this answer and nowhere else afterwards."""
    response.headers["Cache-Control"] = "no-store"
    return {"keys": await _agents(request).create_keys(principal, unit_id=body.unit_id, agent_id=body.agent_id, days=body.days)}


@router.delete("/api/v1/agents/keys/{key_id}")
async def revoke_agent_key(key_id: str, request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    await _agents(request).revoke_key(principal, key_id)
    return {"key_id": key_id, "status": "revoked"}


@router.get("/api/v1/agents/log")
async def get_agent_log(request: Request, response: Response, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return {"log": await _agents(request).activity(principal)}


@router.get("/api/v1/agents/findings")
async def get_agent_findings(request: Request, response: Response, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return {"findings": await _agents(request).findings(principal)}


@router.post("/api/v1/agents/findings/{finding_id}/{action}")
async def decide_agent_finding(
    finding_id: str, action: Literal["done", "dismiss"], request: Request, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    return await _agents(request).decide_finding(principal, finding_id, action)
