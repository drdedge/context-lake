"""What there is for a hosted agent to look at, worked out by fixed rules (ADR-020).

The lake picks the work, so an agent never has to be told by the text of a page what to do next. Each candidate carries
all an agent needs to judge that one thing, and can be reported as it stands by an agent that has no model at all.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from context_core import records
from context_core.agents import in_reach
from context_core.curation import SimilarTexts, _contradicts, _strip_signals, normalise
from context_core.models import Claim, Entity, Principal, WallSide
from context_core.moving_numbers import find_moving_numbers
from context_core.org import OrgDirectory
from context_core.usage_report import OLD_AFTER

Record = Entity | Claim

#: What a finding can say, in the words a steward reads.
FINDING_KINDS = {
    "broken_link": "A link leads nowhere",
    "moving_figure": "Holds a figure that keeps changing",
    "old": "Not looked at for a long time",
    "unclear": "Hard to follow",
    "duplicate": "Says the same as another entry",
    "contradiction": "Disagrees with another entry",
    "missing_page": "Names something that has no page",
    "missing_detail": "Leaves out things people will ask",
    "missing_term": "Uses a term nobody has explained",
}
JOBS: dict[str, frozenset[str]] = {
    "pages": frozenset({"broken_link", "moving_figure", "old", "unclear"}),
    "consistency": frozenset({"duplicate", "contradiction"}),
    "gaps": frozenset({"missing_page", "missing_detail", "missing_term"}),
    "proposals": frozenset(),  # reviews, not findings
}
#: Kinds that are about one name on a page, so a page can have several.
WITH_DETAIL = frozenset({"broken_link", "missing_page", "missing_term"})

MAX_TEXT = 4000
_SIM_DUPLICATE, _SIM_SAME_MATTER = 0.8, 0.5
_LINK = re.compile(r"\[\[([^\][|]+)")
_ACRONYM = re.compile(r"\b[A-Z][A-Z&]{2,6}\b")
#: Capitals everybody knows, or that are not a term of the firm's own.
_KNOWN = frozenset(
    "THE AND NOT FOR ALL USA EUR USD GBP CHF JPY PDF CSV XLS XLSX SQL API URL CEO CFO COO CIO CTO FAQ IT HR TBC TBD NAV AUM IRR YTD ASAP GMT UTC BST EST".split()
)
_DIRECTORY_TYPES = frozenset({"firm", "business_unit", "team", "org_unit", "user"})


@dataclass
class Candidate:
    kind: str
    subject: Record
    related: list[Record] = field(default_factory=list)
    detail: str = ""
    summary: str = ""  # what an agent without a model would report
    evidence: list[tuple[Record, str]] = field(default_factory=list)


def record_id(r: Record) -> str:
    """The id an agent uses for a page or fact."""
    return r.canonical_key if isinstance(r, Entity) else r.claim_id


def record_text(r: Record) -> str:
    """The words of a page or fact. Quotes are looked for in here."""
    if isinstance(r, Claim):
        return str(r.object_value)
    held = records.record_of(r)
    return "\n".join([r.display_name, r.description, *(records.texts(held[1]) if held else ())])


def _line_with(text: str, words: str) -> str:
    """The line these words are on, short enough to quote."""
    at = text.find(words)
    if at < 0:
        return ""
    start, end = text.rfind("\n", 0, at) + 1, text.find("\n", at)
    line = text[start : end if end >= 0 else len(text)]
    if len(line) <= 200:
        return line.strip()
    at -= start
    return line[max(0, at - 60) : at + max(len(words), 100)].strip()[:200]


def _agent_looks_after(agent: Principal, r: Record) -> bool:
    if isinstance(r, Entity):
        return in_reach(agent, "entity", r.model_dump(mode="json", include={"wall_side", "read_acl_groups"}))
    return in_reach(agent, "claim", r.model_dump(mode="json", include={"acl", "scope_type", "scope_id"}))


@dataclass
class Holdings:
    """What one agent or person can read, and the part of it that they look after."""

    principal: Principal
    pages: list[Entity]
    claims: list[Claim]
    my_pages: list[Entity]
    my_claims: list[Claim]

    @classmethod
    async def load(cls, store: Any, principal: Principal, now: datetime, *, mine: Callable[[Record], bool] | None = None) -> Holdings:
        """``mine`` says which records to look after. Left out, it is what an agent may write about."""
        mine = mine or (lambda r: _agent_looks_after(principal, r))
        pages = [e for e in await store.list_entities(principal=principal, limit=None) if e.status != "archived"]
        claims = [
            c for c in await store.visible_claims(principal=principal)
            if c.superseded_at is None and c.epistemic_status in ("approved_fact", "convention")
            and c.scope_type in ("team", "bu", "firm") and not (c.valid_to is not None and c.valid_to <= now)
        ]
        return cls(
            principal, pages, claims,
            [e for e in pages if e.entity_type not in _DIRECTORY_TYPES and mine(e)],
            [c for c in claims if mine(c)],
        )


def pages_job(h: Holdings, reads: Counter[str], now: datetime) -> list[Candidate]:
    out: list[Candidate] = []
    names = {k.casefold() for e in h.pages for k in (e.canonical_key, e.entity_id, e.display_name, *e.aliases)}
    page_of = {e.entity_id: e for e in h.pages}
    for r in (*h.my_pages, *h.my_claims):
        text = record_text(r)
        for target in dict.fromkeys(t.strip() for t in _LINK.findall(text)):
            if target.split("#")[0].casefold() not in names and not target.startswith(("topic:", "guide:", "unit:")):
                out.append(Candidate(
                    "broken_link", r, detail=target[:80], evidence=[(r, _line_with(text, target))],
                    summary=f"The link to '{target[:80]}' goes to a page that is not there, or that this unit cannot open.",
                ))
        if figures := find_moving_numbers(text):
            line = next((ln.strip() for ln in text.split("\n") if find_moving_numbers(ln)), "")
            out.append(Candidate(
                "moving_figure", r, evidence=[(r, line[:200])],
                summary=f"It gives a figure that will be out of date ({', '.join(figures)[:80]}). Say where to look it up instead.",
            ))
    changed = {e.entity_id: e.updated_at for e in h.my_pages}
    for c in h.claims:
        if c.subject_id in changed:
            changed[c.subject_id] = max(changed[c.subject_id], c.recorded_at)
    old = [e for e in h.my_pages if now - changed[e.entity_id] > OLD_AFTER]
    old.sort(key=lambda e: (-reads[e.canonical_key], changed[e.entity_id]))
    for e in old:
        days = (now - changed[e.entity_id]) // timedelta(days=1)
        out.append(Candidate("old", e, evidence=[(e, e.display_name)], summary=f"Nothing on this page has changed for {days} days. Check it is still right."))
    order = {"broken_link": 0, "moving_figure": 0, "old": 1}
    key_of = lambda r: r.canonical_key if isinstance(r, Entity) else page_of[r.subject_id].canonical_key if r.subject_id in page_of else ""  # noqa: E731
    return sorted(out, key=lambda c: (order[c.kind], -reads[key_of(c.subject)]))


def consistency_job(h: Holdings, known_pairs: set[frozenset[str]]) -> list[Candidate]:
    out: list[Candidate] = []
    seen: set[frozenset[str]] = set(known_pairs)

    def pair(kind: str, mine: Record, other: Record, summary: str) -> None:
        both = frozenset((record_id(mine), record_id(other)))
        if both not in seen:
            seen.add(both)
            out.append(Candidate(kind, mine, [other], summary=summary, evidence=[(mine, record_text(mine)[:200].strip()), (other, record_text(other)[:200].strip())]))

    by_subject: dict[str, list[Claim]] = {}
    for c in h.claims:
        by_subject.setdefault(c.subject_id, []).append(c)
    near = {
        sid: SimilarTexts([_strip_signals(str(o.object_value)) for o in by_subject[sid]], _SIM_SAME_MATTER)
        for sid in {c.subject_id for c in h.my_claims}
    }
    for c in h.my_claims:
        for i in near[c.subject_id].find(_strip_signals(str(c.object_value))):
            other = by_subject[c.subject_id][i]
            if other.claim_id != c.claim_id and _contradicts(str(c.object_value), str(other.object_value)):
                pair("contradiction", c, other, "These two entries about the same page do not agree. One of them may be out of date.")
    same = SimilarTexts([str(c.object_value) for c in h.claims], _SIM_DUPLICATE)
    for c in h.my_claims:
        for i in same.find(str(c.object_value)):
            other = h.claims[i]
            if other.claim_id != c.claim_id and not _contradicts(str(c.object_value), str(other.object_value)):
                pair("duplicate", c, other, "These two entries say the same. Keep one, so that they cannot drift apart.")
    by_name: dict[tuple[str, str], list[Entity]] = {}
    for e in h.pages:
        for name in {normalise(n) for n in (e.display_name, *e.aliases)} - {""}:
            by_name.setdefault((e.entity_type, name), []).append(e)
    mine = {e.entity_id for e in h.my_pages}
    for pages in by_name.values():
        for e in pages:
            for other in pages:
                if e.entity_id in mine and other.entity_id != e.entity_id:
                    pair("duplicate", e, other, "These two pages have the same name. Join them, or say in the names how they differ.")
    return out


def _explained(org: OrgDirectory | None, topics: Iterable[Any], pages: Sequence[Entity]) -> set[str]:
    out = {n.upper() for t in topics for n in (t.pref_label, *t.alt_labels)}
    out |= {n.upper() for e in pages for n in (e.display_name, *e.aliases)}
    if org is not None:
        out |= {n.upper() for u in org.units.values() for n in (u.name, u.id)}
    return {w for name in out for w in (name, *re.findall(r"[A-Z&]{3,7}", name))}


def gaps_job(h: Holdings, topics: Sequence[Any], org: OrgDirectory | None) -> list[Candidate]:
    out: list[Candidate] = []
    directory = records.Directory(h.pages)
    wanted: dict[str, list[Entity]] = {}
    for e in h.my_pages:
        held = records.record_of(e)
        if held is None:
            continue
        for where, link in records.refs(held[1]):
            if directory.find(where, link) is None and not (link.ref or "").startswith("unit:") and where not in ("from_team", "to_team", "team", "followed_by"):
                wanted.setdefault(link.name, []).append(e)
        if asks := records.gaps(*held):
            out.append(Candidate("missing_detail", e, summary="People will ask: " + " ".join(asks[:3]), evidence=[(e, e.display_name)]))
    missing = []
    for name, pages in sorted(wanted.items(), key=lambda w: (-len(w[1]), w[0])):
        n = len({p.entity_id for p in pages})
        missing.append(Candidate(
            "missing_page", pages[0], detail=name[:80], evidence=[(pages[0], _line_with(record_text(pages[0]), name))],
            summary=f"'{name[:80]}' is named on {n} page{'s' if n > 1 else ''} but has no page of its own.",
        ))
    terms: list[Candidate] = []
    # Terms are explained in the organisation file, which both sides of the barrier read, so nobody is asked to add one
    # that was only ever seen on the private side: it could be the name of a deal
    if h.principal.wall_side is WallSide.public_side:
        used: dict[str, list[Record]] = {}
        for r in (*h.my_pages, *h.my_claims):
            text = record_text(r)
            for term in set(_ACRONYM.findall(text)) - _KNOWN:
                if f"({term})" not in text and not re.search(rf"\b{re.escape(term)} \(", text):
                    used.setdefault(term, []).append(r)
        for term in _explained(org, topics, h.pages) & set(used):
            del used[term]
        for term, where in sorted(used.items(), key=lambda u: (-len(u[1]), u[0])):
            if len(where) >= 2:
                terms.append(Candidate(
                    "missing_term", where[0], detail=term, evidence=[(where[0], _line_with(record_text(where[0]), term))],
                    summary=f"'{term}' is used in {len(where)} places and explained in none. Add it to the glossary, or say what it means.",
                ))
    return [*missing, *out, *terms]


def change_signals(h: Holdings, items: Sequence[Any]) -> list[dict[str, Any]]:
    """What the pages on file say about a waiting change: entries it would contradict or repeat, and links that lead nowhere."""
    out: list[dict[str, Any]] = []
    names = {k.casefold() for e in h.pages for k in (e.canonical_key, e.entity_id, e.display_name, *e.aliases)}
    for item in items:
        after = item.after or {}
        said = str(after.get("object_value") if item.record_type == "claim" else after.get("description") or "")
        if not said or after.get("epistemic_status") == "revoked":
            continue
        for target in dict.fromkeys(t.strip() for t in _LINK.findall(said)):
            if target.split("#")[0].casefold() not in names and not target.startswith(("topic:", "guide:", "unit:")):
                out.append({"says": f"It links to '{target[:80]}', which is not there or cannot be opened here.", "evidence": []})
        if item.record_type != "claim":
            continue
        own = (item.before or {}).get("claim_id")
        others = [c for c in h.claims if c.claim_id != own]
        for i in SimilarTexts([_strip_signals(str(c.object_value)) for c in others], _SIM_SAME_MATTER).find(_strip_signals(said)):
            other, there = others[i], str(others[i].object_value)
            if _contradicts(said, there) and other.subject_id == after.get("subject_id"):
                says = "It does not agree with an entry already on file about the same page."
            elif normalise(said) == normalise(there):
                says = "The same is already on file."
            else:
                continue
            out.append({"says": says, "evidence": [{"id": other.claim_id, "quote": there[:200].strip()}]})
    return out[:5]


