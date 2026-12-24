"""Token-only agent surface under /agent/v1 (not behind the portal's sign-in).

The MCP tools over plain HTTP, for agents and skills that have no MCP client: the same code, checks and answers.
Changes to a shared layer go through POST /agent/v1/proposals (proposal_routes.py), which the person approves.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from context_api.deps import get_ctx, mark_side, token_principal
from context_core.memory_sync import MAX_CONTENT_CHARS, MAX_ITEMS, sync_memories
from context_core.memory_sync import origin_memories as _origin_memories
from context_core.memory_sync import sha256_text as _sha
from context_core.exceptions import SurfacePolicyError
from context_core.models import Principal
from context_mcp import curation_tools as tools

router = APIRouter()

Origin = Literal["claude-code", "codex"]
MemoryType = Literal["user", "feedback", "project", "reference"]


class SyncItem(BaseModel):
    external_key: str = Field(min_length=1, max_length=300)
    memory_type: MemoryType
    name: str = ""
    description: str = ""
    content: str = Field(max_length=MAX_CONTENT_CHARS)
    content_sha256: str = ""


class SyncBody(BaseModel):
    origin: Origin
    items: list[SyncItem] = Field(default_factory=list, max_length=MAX_ITEMS)
    supersede_missing: bool = True
    delete: dict[str, str] = Field(default_factory=dict, max_length=MAX_ITEMS)


@router.get("/agent/v1/memory/state")
async def memory_state(
    request: Request,
    origin: Origin = Query(...),
    principal: Principal = Depends(token_principal),
) -> dict[str, str]:
    store = get_ctx(request).registry.store
    existing = await _origin_memories(store, principal, origin)
    return {k: _sha(m.content) for k, m in existing.items()}


@router.post("/agent/v1/memory/sync")
async def memory_sync(
    body: SyncBody, request: Request, principal: Principal = Depends(token_principal)
) -> dict[str, Any]:
    store = get_ctx(request).registry.store
    return await sync_memories(
        store,
        principal,
        body.origin,
        [i.model_dump() for i in body.items],
        supersede_missing=body.supersede_missing,
        delete=body.delete,
    )


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


@router.get("/agent/v1/context")
async def context(request: Request, task: str | None = None, principal: Principal = Depends(token_principal)) -> dict[str, Any]:
    """Start here: the person's layered rules as markdown, their units, and counts of what is waiting for them."""
    return mark_side(await tools.tool_get_context(get_ctx(request).mcp_runtime, principal, task=task), principal)


@router.get("/agent/v1/search")
async def search(
    request: Request,
    query: str = Query(min_length=1),
    layer: Literal["user", "team", "bu", "firm"] | None = None,
    kind: Literal["claim", "memory", "page"] | None = None,
    limit: int | None = Query(default=None, ge=1, le=100),
    match: Literal["words", "exact", "regex"] = "words",
    ignore_case: bool = True,
    principal: Principal = Depends(token_principal),
) -> dict[str, Any]:
    """Facts, the person's own notes and pages. Each result has a ``ref`` to its exact lines, for ``read``."""
    return mark_side(await tools.tool_search_lake(
        get_ctx(request).mcp_runtime, principal, query=query, layer=layer, kind=kind, limit=limit, match=match, ignore_case=ignore_case
    ), principal)


@router.get("/agent/v1/read")
async def read(
    request: Request, id: str = Query(min_length=1), lines: str | None = None, principal: Principal = Depends(token_principal)
) -> dict[str, Any]:
    """A page, topic, team, fact, note, change or proposal, or just the lines of a ``ref``."""
    return mark_side(await tools.tool_read_lake(get_ctx(request).mcp_runtime, principal, id=id, lines=lines), principal)


@router.get("/agent/v1/find-data")
async def find_data(request: Request, what: str = Query(min_length=1), principal: Principal = Depends(token_principal)) -> dict[str, Any]:
    """Where a figure lives, who owns it and how to get it. Never the figure."""
    return mark_side(await tools.tool_find_data(get_ctx(request).mcp_runtime, principal, what=what), principal)


@router.get("/agent/v1/inbox")
async def inbox(
    request: Request, role: Literal["mine", "steward"] = "mine", limit: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(token_principal),
) -> dict[str, Any]:
    return mark_side(await tools.tool_curation_inbox(get_ctx(request).mcp_runtime, principal, role=role, limit=limit), principal)


@router.get("/agent/v1/domain-work")
async def domain_work(
    request: Request, about: str = Query(min_length=1), limit: int = Query(default=10, ge=1, le=25), offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(token_principal),
) -> dict[str, Any]:
    """Open questions and faults in the pages of one of the person's teams, or of a topic."""
    return mark_side(await tools.tool_domain_work(get_ctx(request).mcp_runtime, principal, about=about, limit=limit, offset=offset), principal)


# ---------------------------------------------------------------------------
# The person's own notes, and remarks for stewards
# ---------------------------------------------------------------------------


class NoteBody(BaseModel):
    key: str = Field(min_length=1, max_length=300)
    content: str = Field(default="", max_length=MAX_CONTENT_CHARS)
    memory_type: Literal["user", "feedback", "project", "reference", "note"] = "note"
    description: str | None = None
    delete: bool = False


@router.post("/agent/v1/notes")
async def remember(body: NoteBody, request: Request, principal: Principal = Depends(token_principal)) -> dict[str, Any]:
    """Save, update or delete one of the person's own notes, by its key. Nobody else reads them."""
    runtime = get_ctx(request).mcp_runtime
    if not runtime.policy.is_memory_allowed(principal):
        raise SurfacePolicyError("Personal notes are off for shared and service sign-ins")
    return await tools.tool_remember(runtime, principal, **body.model_dump())


class FlagBody(BaseModel):
    subject: str = Field(min_length=1, max_length=256)
    kind: Literal["gap", "stale", "wrong", "contradiction"]
    description: str = Field(min_length=1, max_length=2000)


@router.post("/agent/v1/flags", status_code=201)
async def flag(body: FlagBody, request: Request, principal: Principal = Depends(token_principal)) -> dict[str, Any]:
    """Tell the team's stewards that something is missing or wrong. It is set apart and never becomes a rule."""
    return await tools.tool_flag(get_ctx(request).mcp_runtime, principal, **body.model_dump())
