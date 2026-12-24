"""What stewards see about use (ADR-019): the pages worth looking after, those nobody opens and why, and the searches."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from context_core import records
from context_core.compression import utc_now
from context_core.filing import pages_by_topic
from context_core.models import Claim, Entity, Principal, WallSide
from context_core.usage import Usage
from context_core.wiki import SHARED_SCOPES

#: Pages for the firm, its units and teams come from the organisation file, so nobody can retire them.
_UNIT_TYPES = frozenset({"firm", "business_unit", "team"})
#: Nothing is called unused until people have had this long to find it.
NEW_FOR = timedelta(days=14)
OLD_AFTER = timedelta(days=180)
MOST = 100
_LINK = re.compile(r"\[\[([^\][|]+)")


def _linked_to(pages: Iterable[Entity], claims: Iterable[Claim]) -> set[str]:
    """Ids and keys of pages that some other page leads to."""
    out: set[str] = set()
    key_of = {}
    for p in pages:
        key_of[p.entity_id] = p.canonical_key
        held = records.record_of(p)
        to = {link.ref for _, link in records.refs(held[1]) if link.ref} if held else set()
        out |= (to | set(_LINK.findall(p.description))) - {p.canonical_key, p.entity_id}
    for c in claims:
        if c.epistemic_status not in ("approved_fact", "convention"):  # anyone can add the others
            continue
        to = set(_LINK.findall(c.object_value)) | ({c.object_entity_id} if c.object_entity_id else set())
        out |= to - {c.subject_id, key_of.get(c.subject_id)}  # type: ignore[arg-type]
    return out


async def usage_report(store: Any, usage: Usage, principal: Principal, *, days: int, now: datetime | None = None) -> dict[str, Any]:
    """Use over the last ``days`` days, for the pages this steward looks after and may read."""
    now = now or utc_now()
    page_rows, search_rows = await usage.rows_for(principal, days)
    readable = [e for e in await store.list_entities(principal=principal, limit=None) if e.status != "archived"]
    mine, not_counted = [], 0
    access = {}
    for e in readable:
        if e.entity_type not in _UNIT_TYPES and principal.own_groups.intersection(e.write_acl_groups):
            access[e.canonical_key] = (WallSide(e.wall_side).value, frozenset(e.read_acl_groups))
            if usage.judges(principal, access[e.canonical_key]):
                mine.append(e)
            else:
                not_counted += 1
    page_rows = [r for r in page_rows if r["page"] in access and usage.countable(access[r["page"]], r["unit_id"], r["wall_side"])]
    claims = [c for c in await store.visible_claims(principal=principal) if c.scope_type in SHARED_SCOPES]
    changed = {e.entity_id: e.updated_at for e in mine}
    for c in claims:
        if c.subject_id in changed:
            changed[c.subject_id] = max(changed[c.subject_id], c.recorded_at)

    reads: dict[str, Counter[str]] = defaultdict(Counter)
    seen: Counter[str] = Counter()
    for r in page_rows:
        reads[r["page"]][r["via"]] += r["reads"]
        seen[r["page"]] += r["seen"]

    def view(e: Entity) -> dict[str, Any]:
        n = reads[e.canonical_key]
        return {
            "key": e.canonical_key, "title": e.display_name, "entity_type": e.entity_type,
            "reads": n.total(), "by_people": n["people"], "by_assistants": n["assistants"], "seen": seen[e.canonical_key],
            "changed": changed[e.entity_id].isoformat(), "old": now - changed[e.entity_id] > OLD_AFTER,
        }

    used = sorted((e for e in mine if reads[e.canonical_key].total()), key=lambda e: (-reads[e.canonical_key].total(), e.display_name.lower()))
    unread = sorted((e for e in mine if not reads[e.canonical_key].total()), key=lambda e: (-seen[e.canonical_key], e.display_name.lower()))
    waiting = [e for e in unread if now - e.created_at < NEW_FOR]
    unread = [e for e in unread if now - e.created_at >= NEW_FOR]

    filed = set().union(*(await pages_by_topic(store, principal)).values())
    linked = _linked_to(readable, claims)
    hard, unwanted = [], []
    for e in unread:
        if seen[e.canonical_key]:
            hard.append(view(e) | {"why": "passed_over"})
        elif e.entity_id not in filed and not linked.intersection((e.entity_id, e.canonical_key)):
            hard.append(view(e) | {"why": "no_way_in"})
        else:
            unwanted.append(view(e))

    days_seen = [r["first_day"] for r in (*page_rows, *search_rows)]
    return {
        "days": days,
        "side": principal.wall_side.value,
        "counting_since": min(days_seen, default=None),
        "pages": {
            "total": len(mine), "opened": len(used), "too_new": len(waiting), "not_counted": not_counted,
            "reads_by_people": sum(reads[e.canonical_key]["people"] for e in used),
            "reads_by_assistants": sum(reads[e.canonical_key]["assistants"] for e in used),
            "used": [view(e) for e in used[:MOST]],
            "hard_to_find": hard[:MOST], "hard_to_find_total": len(hard),
            "not_needed": unwanted[:MOST], "not_needed_total": len(unwanted),
        },
        "searches": _searches(search_rows),
        "topics": await usage.topics_for(principal, days),
        "teams": _teams(usage, principal, search_rows),
    }


def _searches(rows: list[dict[str, Any]]) -> dict[str, int]:
    outcomes: Counter[str] = Counter()
    via: Counter[str] = Counter()
    for r in rows:
        outcomes[r["outcome"]] += r["searches"]
        via[r["via"]] += r["searches"]
    return {
        "total": outcomes.total(), "by_people": via["people"], "by_assistants": via["assistants"],
        **{k: outcomes[k] for k in ("nothing", "partial", "unopened", "opened")},
    }


def _teams(usage: Usage, principal: Principal, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Searches only: a team's reads beside a page's reads would soon show which team reads which page."""
    searches: Counter[str] = Counter()
    missed: Counter[str] = Counter()
    for r in rows:
        name = usage.unit_name(principal, r["unit_id"])
        searches[name] += r["searches"]
        missed[name] += r["searches"] if r["outcome"] in ("nothing", "partial") else 0
    return [{"name": n, "searches": k, "missed": missed[n]} for n, k in sorted(searches.items(), key=lambda t: (-t[1], t[0]))]
