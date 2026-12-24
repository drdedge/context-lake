"""What assistants and hosted agents can call here, for people and for programs (ADR-022). Nothing here changes a switch."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from context_core.assistant_tools import AGENT_TOOLS, ASSISTANT_TOOLS, off_in
from context_core.models import Principal
from context_mcp.catalogue import describe

from context_api.deps import ASSISTANT_ROUTES, current_principal, get_ctx, token_principal

router = APIRouter()


async def _for_assistants(request: Request) -> dict[str, Any]:
    http: dict[str, list[str]] = {}
    for (method, path), tool in ASSISTANT_ROUTES.items():
        if tool is not None:
            http.setdefault(tool, []).append(f"{method} {path}")
    tools = await describe(request.app.state.primitive_mcp, ASSISTANT_TOOLS, off=off_in(get_ctx(request).mcp_runtime))
    return {"path": "/mcp/", "tools": [t | {"http": http.get(t["name"], [])} for t in tools]}


@router.get("/agent/v1/tools")
async def tools_for_assistants(request: Request, principal: Principal = Depends(token_principal)) -> dict[str, Any]:
    """Every tool, with its labels and inputs. One with ``on`` false was switched off by the firm and refuses calls."""
    return await _for_assistants(request)


@router.get("/api/v1/tools")
async def all_tools(request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """The same for people, with the tools of hosted agents."""
    return {
        "assistants": await _for_assistants(request),
        "agents": {"path": "/agent-mcp/", "tools": await describe(request.app.state.agent_mcp, AGENT_TOOLS)},
    }
