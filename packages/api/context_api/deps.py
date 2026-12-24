"""Helpers shared by the route files: the runtime, the signed-in person and date parsing."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import Request

from context_core.assistant_tools import check_on
from context_core.compression import ensure_utc
from context_core.exceptions import AuthorizationError
from context_core.models import Principal, WallSide
from context_core.versioned_store import current_actor


def wants_markdown(request: Request) -> bool:
    accept = (request.headers.get("accept") or "").lower()
    return "text/markdown" in accept and "application/json" not in accept


def get_ctx(request: Request) -> Any:
    return request.app.state.runtime


# What someone outside the organisation file may call, once assigned as a viewer. Anything not named here
# is refused, so a new endpoint stays closed to viewers until it is added on purpose.
_VIEWER_READS = frozenset(
    {
        "/api/v1/me",
        "/api/v1/stream",
        "/api/v1/entities",
        "/api/v1/entities/{id_or_key:path}",
        "/api/v1/claims",
        "/api/v1/claims/{claim_id}",
        "/api/v1/search",
        "/api/v1/graph",
        "/api/v1/hierarchies",
        "/api/v1/topics",
        "/api/v1/topics/{slug}/items",
        "/api/v1/topics/{slug}/contents",
        "/api/v1/wiki/pages",
        "/api/v1/wiki/pages/{key:path}",
        "/api/v1/tokens",
        "/agent/v1/layers.md",
        "/agent/v1/context",
        "/agent/v1/search",
        "/agent/v1/read",
    }
)
_VIEWER_OTHER = frozenset(
    {
        ("POST", "/api/v1/wiki/ask"),  # a search over what they can already read
        ("POST", "/api/v1/tokens"),  # their own assistant, with the same view
        ("DELETE", "/api/v1/tokens/{token_id}"),
    }
)


#: The tool each route for assistants stands for, so that one switch covers both ways in (ADR-022). A route that is not
#: here is refused, so a new one stays closed until it is added on purpose. None: it belongs to no tool and is always on.
ASSISTANT_ROUTES: dict[tuple[str, str], str | None] = {
    ("GET", "/agent/v1/tools"): None,
    ("GET", "/agent/v1/context"): "get_context",
    ("GET", "/agent/v1/layers.md"): "get_context",
    ("GET", "/agent/v1/search"): "search",
    ("GET", "/agent/v1/read"): "read",
    ("GET", "/agent/v1/find-data"): "find_data",
    ("GET", "/agent/v1/inbox"): "curation_inbox",
    ("GET", "/agent/v1/domain-work"): "domain_work",
    ("GET", "/agent/v1/contribute.txt"): "contribute_guide",
    ("GET", "/agent/v1/librarian.txt"): "contribute_guide",
    ("GET", "/agent/v1/skills.zip"): "contribute_guide",
    ("GET", "/agent/v1/proposals"): "read",
    ("GET", "/agent/v1/proposals/{proposal_id}"): "read",
    ("POST", "/agent/v1/proposals"): "propose",
    ("POST", "/agent/v1/proposals/{proposal_id}/withdraw"): "propose",
    ("POST", "/agent/v1/notes"): "remember",
    ("GET", "/agent/v1/memory/state"): "sync_memories",
    ("POST", "/agent/v1/memory/sync"): "sync_memories",
    ("POST", "/agent/v1/flags"): "flag",
}


def _viewer_may_call(request: Request) -> bool:
    path = getattr(request.scope.get("route"), "path", "")
    if request.method in ("GET", "HEAD"):
        return path in _VIEWER_READS
    return (request.method, path) in _VIEWER_OTHER


async def admit(request: Request, surface: Literal["sso", "token"]) -> Principal:
    """The signed-in caller, or an error. Every people-facing and assistant route goes through here."""
    ctx = get_ctx(request)
    principal = await ctx.auth.resolve_principal(request.headers, store=ctx.registry.store, surface=surface)
    if principal.viewer_only and not _viewer_may_call(request):
        raise AuthorizationError("Viewers can read the pages they were assigned, and nothing else")
    # Attribute writes made during this request (version history, ADR-007)
    current_actor.set(principal)
    return principal


async def current_principal(request: Request) -> Principal:
    """People, through sign-in. A personal access token is never accepted here."""
    return await admit(request, "sso")


async def token_principal(request: Request) -> Principal:
    """Assistants, through a personal access token (mock headers in mock mode), for a tool that is switched on."""
    principal = await admit(request, "token")
    route = (request.method, getattr(request.scope.get("route"), "path", ""))
    if route not in ASSISTANT_ROUTES:
        raise AuthorizationError("This route is not open to assistants")
    if (tool := ASSISTANT_ROUTES[route]) is not None:
        check_on(get_ctx(request).mcp_runtime, tool)
    return principal


def mark_side(answer: dict[str, Any], principal: Principal) -> dict[str, Any]:
    """Say on an answer to an assistant beyond the public side that it is not public-side text, as the MCP server does."""
    if principal.wall_side is WallSide.public_side:
        return answer
    return {**answer, "wall_side": principal.wall_side.value}


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return ensure_utc(value)


def effective_recorded(recorded_as_of: str | None, recorded_at: str | None) -> datetime | None:
    return parse_dt(recorded_as_of or recorded_at)
