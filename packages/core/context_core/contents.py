"""Contents lists for topics and teams: what is filed here, one line each, and how to open it.

Kept shallow on purpose. A list shows the topics directly inside this one and a few pages of each type.
Anything longer says how many more there are and how to list them, so the reader takes one step at a time.
Everything comes from store reads made as the caller, so counts cover only what the caller may read.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from context_core.models import Entity, KnowledgeItem, Topic

#: Pages listed for each type before the rest become a count.
MAX_ENTRIES = 10
#: Knowledge items that configure the wiki; not reading material.
_NOT_GUIDES = ("page_template",)
#: A full stop that ends a sentence, and not one inside "e.g." or "no. 4".
_SENTENCE_END = re.compile(r"(?<=[a-z0-9)]{2})\.\s+(?=[A-Z])")


def is_guide(item: KnowledgeItem) -> bool:
    """Reading material, not an item that configures the wiki."""
    return item.knowledge_kind not in _NOT_GUIDES


@dataclass(frozen=True)
class Entry:
    id: str
    title: str
    about: str = ""


@dataclass(frozen=True)
class Group:
    """One heading of a contents list. ``total`` counts every entry, listed or not."""

    title: str
    entries: list[Entry]
    total: int
    more: dict[str, Any] = field(default_factory=dict)  # read_wiki_structure arguments that list the rest


def short(text: str, limit: int = 120) -> str:
    """The first sentence, cut at a word if it is still long."""
    first = _SENTENCE_END.split(" ".join((text or "").split()))[0].rstrip(".")
    return first if len(first) <= limit else first[: limit - 1].rsplit(" ", 1)[0] + "…"


def _how_many(n: int, thing: str) -> str:
    return f"{n} {thing}" + ("" if n == 1 else "s")


def _entries(entities: Iterable[Entity]) -> list[Entry]:
    ordered = sorted(entities, key=lambda e: (e.display_name.lower(), e.canonical_key))
    return [Entry(e.canonical_key, e.display_name, short(e.description)) for e in ordered[:MAX_ENTRIES]]


#: Kinds whose own name is a system word.
_KIND_TITLES = {"sop": "Procedures", "app": "Systems", "data_source": "Data sources", "profile": "Profiles", "issuer": "Issuers"}


def by_type(entities: Sequence[Entity], **more: Any) -> list[Group]:
    """One group per entity type, the biggest first."""
    kinds = Counter(e.entity_type for e in entities)
    return [
        Group(
            _KIND_TITLES.get(kind) or kind.replace("_", " ").capitalize(),
            _entries(e for e in entities if e.entity_type == kind),
            n,
            {"entity_types": [kind], **more} if n > MAX_ENTRIES else {},
        )
        for kind, n in sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def children(topics: Sequence[Topic], parent_id: str | None) -> list[Topic]:
    """The topics directly inside one topic, or the top-level topics for None."""
    known = {t.topic_id for t in topics}
    return [
        t for t in topics
        if t.merged_into_topic_id is None
        and (t.broader_topic_id if t.broader_topic_id in known else None) == parent_id
    ]


def current(topics: Sequence[Topic], topic: Topic) -> Topic:
    """The topic that took over from this one, following every merge."""
    by_id, seen = {t.topic_id: t for t in topics}, {topic.topic_id}
    while topic.merged_into_topic_id in by_id and topic.merged_into_topic_id not in seen:
        topic = by_id[topic.merged_into_topic_id]
        seen.add(topic.topic_id)
    return topic


def in_use(topics: Sequence[Topic], root: Topic) -> list[Topic]:
    """The topics that count when looking inside ``root``: retired ones are only seen by opening them."""
    return [t for t in topics if t.status != "archived" or t.topic_id == root.topic_id]


def subtree(topics: Sequence[Topic], root_id: str) -> set[str]:
    """A topic plus everything nested under it or merged into it."""
    found, frontier = {root_id}, [root_id]
    while frontier:
        cur = frontier.pop()
        for t in topics:
            if cur in (t.broader_topic_id, t.merged_into_topic_id) and t.topic_id not in found:
                found.add(t.topic_id)
                frontier.append(t.topic_id)
    return found


def topic_entries(
    topics: Sequence[Topic], parent_id: str | None, pages_of: dict[str, set[str]], items: Sequence[KnowledgeItem]
) -> list[Entry]:
    """The topics inside one topic that have something the caller may read, with how much."""
    out = []
    for t in children(topics, parent_id):
        tree = subtree(topics, t.topic_id)
        pages = set().union(*(pages_of.get(tid, set()) for tid in tree))
        guides = guide_entries(items, {x.slug for x in topics if x.topic_id in tree})
        holds = [_how_many(len(pages), "page")] * bool(pages) + [_how_many(len(guides), "guide")] * bool(guides)
        if holds:
            out.append(Entry(t.topic_id, t.pref_label, ", ".join(holds)))
    return out


def guide_entries(items: Iterable[KnowledgeItem], slugs: set[str]) -> list[Entry]:
    """Playbooks and procedures filed under any of these topics."""
    found = [k for k in items if is_guide(k) and slugs.intersection(k.topics)]
    return [Entry(k.item_id, k.display_name, k.knowledge_kind.replace("_", " ")) for k in sorted(found, key=lambda k: k.display_name.lower())]


def unit_groups(unit: Entity, entities: Sequence[Entity]) -> list[Group]:
    """For a team, business unit or the firm: the units inside it, and the pages that belong to it."""
    unit_id = unit.attributes.get("unit_id")
    if not unit_id:
        return []
    inside = [e for e in entities if e.attributes.get("unit_id") and e.attributes.get("parent") == unit_id]
    group = f"unit:{unit_id}"
    own_groups = {group, f"{group}:stewards"}
    own = [
        e for e in entities
        if not e.attributes.get("unit_id") and (e.owner_group in own_groups or own_groups.issuperset(e.read_acl_groups or ["-"]))
    ]
    out = [Group("Teams inside", _entries(inside), len(inside))] if inside else []
    if own:
        out.append(Group("Its own pages", _entries(own), len(own)))
    return out
