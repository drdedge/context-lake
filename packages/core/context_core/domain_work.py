"""What one team's or topic's part of the wiki needs, for a person who looks after it with their own assistant (ADR-023).

The same fixed rules that give hosted agents their work (``agent_work``), on what this person may read. It changes
nothing and files nothing: the assistant asks the person, and the answers go through ``propose`` like any other change.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable, Iterable
from itertools import chain, zip_longest
from typing import Any

from context_core import record_service
from context_core.agent_work import FINDING_KINDS, Candidate, Holdings, Record, consistency_job, gaps_job, pages_job, record_id
from context_core.agents import read_by_exactly
from context_core.exceptions import NotFoundError, ValidationError
from context_core.filing import pages_under
from context_core.models import Claim, Entity, Principal, utc_now
from context_core.org import OrgDirectory

MOST = 25
_QUOTE = 300
OPEN_QUESTION = "open_question"
#: Only the person can answer the first two, so they come first.
_ORDER = (
    OPEN_QUESTION, "missing_detail", "contradiction", "missing_page", "broken_link", "moving_figure", "missing_term", "duplicate", "old",
)
#: The reading and comparing takes seconds in a large lake, so one at a time.
_one_at_a_time = asyncio.Semaphore(1)


def _in_unit(unit_id: str) -> Callable[[Record], bool]:
    def mine(r: Record) -> bool:
        if isinstance(r, Claim):
            return r.scope_id == unit_id and read_by_exactly(unit_id, r.acl.read_acl_groups)
        return read_by_exactly(unit_id, r.read_acl_groups)

    return mine


def _on_pages(ids: set[str]) -> Callable[[Record], bool]:
    return lambda r: (r.subject_id if isinstance(r, Claim) else r.entity_id) in ids


async def area_of(runtime: Any, principal: Principal, org: OrgDirectory | None, about: str) -> tuple[dict[str, str], Callable[[Record], bool]]:
    """What ``about`` names, and which records belong to it."""
    unit_id = about.removeprefix("unit:")
    if unit_id in principal.unit_ids:
        unit = org.units.get(unit_id) if org is not None else None
        return {"id": unit_id, "is": "team", "name": unit.name if unit is not None else unit_id}, _in_unit(unit_id)
    slug = about.removeprefix("topic:").lower()
    topic = next((t for t in await runtime.store.list_topics(principal=principal) if t.slug == slug), None)
    if topic is None:  # another team's id gets the same answer as one that does not exist
        raise NotFoundError("There is no such topic, and it is not one of your teams. get_context lists your teams, read_wiki_structure the topics")
    return {"id": f"topic:{slug}", "is": "topic", "name": topic.pref_label}, _on_pages(await pages_under(runtime.store, principal, [slug]))


async def _own_questions(runtime: Any, principal: Principal) -> list[dict[str, Any]]:
    """What the person said they did not know when they wrote down their own work. Nobody else has these."""
    out = []
    for row in await record_service.list_records(runtime, principal, layer=record_service.ME):
        for question in row["record"].get("questions") or []:
            out.append({
                "kind": OPEN_QUESTION, "means": "Left open in your own notes", "page": {"id": row["id"], "title": row["record"]["name"], "is": "note"},
                "detail": "", "summary": question, "evidence": [],
            })
    return out


def _shown(c: Candidate, titles: dict[str, str]) -> dict[str, Any]:
    def about(r: Record) -> dict[str, str]:
        if isinstance(r, Entity):
            return {"id": r.canonical_key, "title": r.display_name, "is": "page"}
        return {"id": r.claim_id, "title": titles.get(r.subject_id, ""), "is": "fact"}

    return {
        "kind": c.kind, "means": FINDING_KINDS[c.kind], "page": about(c.subject), **({"related": [about(r) for r in c.related]} if c.related else {}),
        "detail": c.detail, "summary": c.summary,
        "evidence": [{"id": record_id(r), "quote": " ".join(q.split())[:_QUOTE]} for r, q in c.evidence if q.strip() and q.strip() != getattr(r, "display_name", None)],
    }


def _mixed(found: Iterable[dict[str, Any]], limit: int, offset: int) -> list[dict[str, Any]]:
    """Some of each kind, so that one long list of dead links does not hide the only contradiction."""
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for f in found:
        by_kind.setdefault(f["kind"], []).append(f)
    rows = zip_longest(*(by_kind[k] for k in _ORDER if k in by_kind))
    return [f for f in chain.from_iterable(rows) if f is not None][offset : offset + limit]


async def domain_work(runtime: Any, principal: Principal, *, about: str, limit: int = 10, offset: int = 0) -> dict[str, Any]:
    """The questions and faults in one team's or topic's pages, a mix of kinds, with how many there are of each."""
    about = (about or "").strip()
    if not about:
        raise ValidationError("about is the id of one of your teams, or a topic")
    limit, offset = max(1, min(int(limit), MOST)), max(0, int(offset))
    extra = getattr(runtime, "extra", None)
    org = extra.get("org") if extra is not None else getattr(runtime, "org", None)
    domain, mine = await area_of(runtime, principal, org, about)
    async with _one_at_a_time:
        now = utc_now()
        holds = await Holdings.load(runtime.store, principal, now, mine=mine)
        topics = await runtime.store.list_topics(principal=principal)
        titles = {e.entity_id: e.display_name for e in holds.pages}

        def look() -> list[dict[str, Any]]:
            jobs = (*pages_job(holds, Counter(), now), *consistency_job(holds, set()), *gaps_job(holds, topics, org))
            return [_shown(c, titles) for c in jobs]

        found = await asyncio.to_thread(look)
    if domain["is"] == "team" and domain["id"] == principal.unit_ids[0]:
        found = [*await _own_questions(runtime, principal), *found]
    counts = Counter(f["kind"] for f in found)
    return {
        "about": domain, "pages": len(holds.my_pages), "facts": len(holds.my_claims), "total": len(found), "offset": offset,
        "counts": {k: counts[k] for k in _ORDER if counts[k]}, "items": _mixed(found, limit, offset),
    }
