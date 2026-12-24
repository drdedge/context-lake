"""How an assistant helps its user contribute, over MCP: the same texts and skills as the pasted line (ADR-023)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from context_core.domain_work import area_of
from context_core.exceptions import NotFoundError, ValidationError
from context_core.models import Principal

_ROOT = Path(__file__).resolve().parents[3]
Role = Literal["share", "librarian"]
_FILES = {"share": ("contribute.txt", "ecl-contribute"), "librarian": ("librarian.txt", "ecl-librarian")}
_SCHEDULED = (
    "THIS IS A SCHEDULED RUN AND NOBODY IS THERE.\n"
    "- Leave out SAY THIS FIRST, every question, and the offer to automate. ALWAYS still holds.\n"
    "- Do SETTING UP without asking for anything. If a part of it is missing, stop and say which in one line.\n"
    "- Then follow only what the skill below says for a run on a schedule."
)
_SCHEDULED_SHARE = "\n- If you cannot run commands on this computer, or `begin` refuses, stop and say so in one line. Do not work round it."


async def guide(runtime: Any, principal: Principal, *, role: str = "share", area: str = "", scheduled: bool = False) -> str:
    """``guide_text`` for this person. The area is repeated among instructions, so it has to be a real one they may see."""
    area = area.strip()
    if area and role == "librarian":
        extra = getattr(runtime, "extra", None)
        org = extra.get("org") if extra is not None else getattr(runtime, "org", None)
        found, _ = await area_of(runtime, principal, org, area)
        area = found["id"]
    return guide_text(_ROOT, role=role, area=area, scheduled=scheduled)


def guide_text(root: Path, *, role: str = "share", area: str = "", scheduled: bool = False) -> str:
    """The instructions, then the skill they point to. ``scheduled`` is for a run with nobody there."""
    if role not in _FILES:
        raise ValidationError("role must be share or librarian")
    if area and role != "librarian":
        raise ValidationError("area is only for a librarian")
    start, skill = _FILES[role]
    try:
        told = (root / "plugin" / "start" / start).read_text(encoding="utf-8").strip()
        body = (root / "plugin" / "skills" / skill / "SKILL.md").read_text(encoding="utf-8").split("\n---", 1)[1].strip()
    except (OSError, IndexError) as exc:
        raise NotFoundError("The instructions are not part of this installation") from exc
    first = []
    if scheduled:
        first.append(_SCHEDULED + (_SCHEDULED_SHARE if role == "share" else ""))
    if area:
        first.append(f"The area is {area}.")
    return "\n\n".join([*first, told, f"THE SKILL {skill}", body]) + "\n"
