"""Hosted agents that look after the wiki: who they are and how far they reach (ADR-020).

An agent is not a person and works for nobody in particular. It is named in the organisation file, belongs to one unit
at a time and is let in with a key that a steward of that unit made. Two rules hold wherever an agent turns up:

- **It writes only where its readers are exactly its own.** An agent for a team reads the business unit and the firm too,
  as any member does, but what it reports or proposes is only ever about pages read by exactly that unit, on exactly its
  own side of the information barrier. So nothing it read can surface in front of someone who could not read it.
- **It never decides.** A steward approves everything it proposes. Its opinion of someone else's change is a note.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from context_core.models import Principal, WallSide

#: Start of the user id of every agent. No person may have one like it.
AGENT_PREFIX = "agent:"
FIRM_ALL = "firm-all"
FIRM = "firm"

#: What the organisation file may allow an agent to do, besides reading.
REPORT, FIX, REVIEW = "report", "fix", "review"
MAY = (REPORT, FIX, REVIEW)
DEFAULT_OPEN_LIMIT = 10
MOST_OPEN = 50

#: All an agent may change on a page or a fact. Who can read it, who owns it and what kind of thing it is stay as they are.
_MAY_CHANGE = {
    "entity": frozenset({"description", "updated_at"}),
    "claim": frozenset({"object_value", "epistemic_status"}),
}


@dataclass(frozen=True)
class AgentSpec:
    """One entry under ``agents`` in the organisation file."""

    id: str
    name: str
    units: tuple[str, ...]
    wall_side: WallSide = WallSide.public_side
    may: frozenset[str] = frozenset({REPORT})
    open_limit: int = DEFAULT_OPEN_LIMIT


def is_agent_login(login: str | None) -> bool:
    return (login or "").strip().lower().startswith(AGENT_PREFIX)


def agent_user_id(agent_id: str, unit_id: str) -> str:
    return f"{AGENT_PREFIX}{agent_id}/{unit_id}"


def agents_from_dict(raw: Any, units: Mapping[str, Any]) -> dict[str, AgentSpec]:
    """The agents a firm lets in. A mistake here gives access, so every one of them stops the lake from starting."""
    if raw is None:
        return {}
    if not isinstance(raw, list):
        raise ValueError("agents must be a list")
    out: dict[str, AgentSpec] = {}
    for entry in raw:
        if not isinstance(entry, dict) or not entry.get("id"):
            raise ValueError("every agent needs an id")
        aid = str(entry["id"])
        where = f"agent '{aid}'"
        if not aid.replace("-", "").isalnum() or aid != aid.lower() or not aid.isascii() or len(aid) > 40:
            raise ValueError(f"{where}: the id may hold lower-case letters, digits and hyphens, up to 40")
        if aid in out:
            raise ValueError(f"duplicate {where}")
        if extra := set(entry) - {"id", "name", "units", "wall_side", "may", "open_limit"}:
            raise ValueError(f"{where}: '{sorted(map(str, extra))[0]}' is not a setting")
        listed = entry.get("units")
        if listed == "all":
            listed = list(units)
        if not isinstance(listed, list) or not listed:
            raise ValueError(f"{where}: units must be a list of unit ids, or all")
        if unknown := [str(u) for u in listed if str(u) not in units]:
            raise ValueError(f"{where}: there is no unit '{unknown[0]}'")
        side = entry.get("wall_side") or WallSide.public_side.value
        if side not in (WallSide.public_side.value, WallSide.private_side.value):
            raise ValueError(f"{where}: wall_side must be public_side or private_side. No agent works above the wall")
        may = entry.get("may", [REPORT])
        if not isinstance(may, list) or not may or any(m not in MAY for m in may):
            raise ValueError(f"{where}: may must be a list of {', '.join(MAY)}")
        limit = entry.get("open_limit", DEFAULT_OPEN_LIMIT)
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MOST_OPEN:
            raise ValueError(f"{where}: open_limit must be a number from 1 to {MOST_OPEN}")
        out[aid] = AgentSpec(
            id=aid, name=str(entry.get("name") or aid), units=tuple(dict.fromkeys(str(u) for u in listed)),
            wall_side=WallSide(side), may=frozenset(may), open_limit=limit,
        )
    return out


def own_unit(principal: Principal) -> str:
    """The unit an agent looks after: the narrowest of its chain."""
    return principal.unit_ids[0]


def read_by_exactly(unit_id: str, groups: Iterable[str] | None) -> bool:
    """Whether a record is open to this unit and nobody else."""
    found = set(groups or ())
    if unit_id == FIRM:
        return bool(found) and found <= {FIRM_ALL, f"unit:{FIRM}"}
    return found == {f"unit:{unit_id}"}


def _side_of(record_type: str, record: Mapping[str, Any]) -> tuple[Any, Any]:
    held = record.get("acl") or {} if record_type == "claim" else record
    return held.get("wall_side") or WallSide.public_side.value, held.get("read_acl_groups")


def in_reach(principal: Principal, record_type: str, record: Mapping[str, Any]) -> bool:
    """Whether a page or fact is the agent's to look after: read by exactly its unit, on exactly its side."""
    side, groups = _side_of(record_type, record)
    if str(getattr(side, "value", side)) != principal.wall_side.value or not read_by_exactly(own_unit(principal), groups):
        return False
    if record_type == "claim":
        return record.get("scope_type") in ("team", "bu", "firm") and record.get("scope_id") == own_unit(principal)
    return record_type == "entity"


def why_not_change(principal: Principal, record_type: str, before: Mapping[str, Any] | None, after: Mapping[str, Any] | None) -> str | None:
    """Why an agent may not propose this change, or None. Checked again whichever way the change was filed."""
    if record_type not in _MAY_CHANGE:
        return "Agents can propose changes to pages and facts only"
    if before is None or after is None:
        return "Agents can correct what is there, but not add or delete"
    if not (in_reach(principal, record_type, before) and in_reach(principal, record_type, after)):
        return "An agent can only change what is read by exactly its own unit, on its own side"
    if record_type == "claim" and any(r.get("channel") != "fact" or r.get("is_mandatory") for r in (before, after)):
        return "Agents cannot change directives or mandatory rules"
    if record_type == "claim" and after.get("epistemic_status") not in (before.get("epistemic_status"), "revoked"):
        return "Agents cannot raise the status of a fact"
    if record_type == "entity" and "topics" not in (after.get("attributes") or {}):
        # A page can be filed under topics without saying so itself, and an edit to its words leaves that alone
        before = {**before, "attributes": {k: v for k, v in (before.get("attributes") or {}).items() if k != "topics"}}
    changed = {k for k in {*before, *after} if before.get(k) != after.get(k)}
    if "object_value" in changed:
        changed.discard("provenance")  # the lake sets it aside when the words change (ADR-024); an agent cannot send any
    if not changed <= _MAY_CHANGE[record_type]:
        return "Agents can change the words of a page or fact, and nothing else about it"
    return None
