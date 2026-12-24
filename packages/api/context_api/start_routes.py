"""One line to paste into an assistant: the instructions it then reads, and the skills they point to (ADR-023)."""

from __future__ import annotations

import io
import zipfile
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse, Response

from context_api.deps import get_ctx, token_principal
from context_core.models import Principal
from context_mcp.contribute_guide import Role, guide

router = APIRouter()

#: The skills someone needs to contribute. The rest come with the plugin.
SKILLS = ("ecl-baseline", "ecl-contribute", "ecl-librarian")


@lru_cache(maxsize=2)
def _skills_zip(root: Path) -> bytes:
    """The same bytes every time, from the files in the image."""
    files = [root / "LICENSE", *(p for s in SKILLS for p in sorted((root / "plugin" / "skills" / s).rglob("*")) if p.is_file() and "__pycache__" not in p.parts)]
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w", zipfile.ZIP_DEFLATED) as z:
        for path in files:
            name = path.relative_to(root / "plugin").as_posix() if path.name != "LICENSE" else "skills/LICENSE"
            z.writestr(zipfile.ZipInfo(name), path.read_bytes(), zipfile.ZIP_DEFLATED)
    return held.getvalue()


async def _text(request: Request, principal: Principal, role: Role, area: str, scheduled: bool) -> PlainTextResponse:
    told = await guide(get_ctx(request).mcp_runtime, principal, role=role, area=area, scheduled=scheduled)
    return PlainTextResponse(told, headers={"X-Content-Type-Options": "nosniff"})


# What the contribute_guide tool returns, for an assistant without the MCP connection. The text comes from the source code and
# holds nothing from the lake, but like everything else here it is for people with access only.
@router.get("/agent/v1/contribute.txt", response_class=PlainTextResponse)
async def contribute_text(request: Request, scheduled: bool = False, principal: Principal = Depends(token_principal)) -> PlainTextResponse:
    """How an assistant helps its person share what they know."""
    return await _text(request, principal, "share", "", scheduled)


@router.get("/agent/v1/librarian.txt", response_class=PlainTextResponse)
async def librarian_text(request: Request, area: str = "", scheduled: bool = False, principal: Principal = Depends(token_principal)) -> PlainTextResponse:
    """How an assistant helps someone who looks after a topic or a team."""
    return await _text(request, principal, "librarian", area, scheduled)


@router.get("/agent/v1/skills.zip")
async def skills_zip(request: Request, principal: Principal = Depends(token_principal)) -> Response:
    """The skills those instructions use, for an assistant without the plugin."""
    return Response(_skills_zip(get_ctx(request).repo_root), media_type="application/zip")
