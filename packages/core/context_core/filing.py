"""What is filed under the firm's topics, as one caller may read it (ADR-018)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from context_core import contents
from context_core.exceptions import ValidationError
from context_core.hierarchies import DEFAULT_HIERARCHY, OTHER_HIERARCHY, Hierarchies
from context_core.models import KnowledgeItem, Principal, Topic, WallSide
from context_core.org import FIRM_STEWARD_GROUP
from context_core.policy import wall_allows


async def pages_by_topic(store: Any, principal: Principal, entity_ids: set[str] | None = None, side: WallSide | None = None, *, links: Sequence[Any] | None = None) -> dict[str, set[str]]:
    """The pages filed directly under each topic, by topic id. A filed fact counts as its page.

    ``entity_ids`` are the pages the caller may read, if already known. ``side`` keeps to one side of the barrier,
    and ``links`` are the topic links to use, if already read as this caller.
    """

    def on_side(wall: WallSide) -> bool:
        return side is None or wall_allows(side, wall)

    if links is None:
        links = await store.list_topic_attachments(principal=principal)
    links = [a for a in links if on_side(a.wall_side)]
    read = await store.get_claims(sorted({a.target_id for a in links if a.target_type == "claim"}), principal=principal)
    subjects = {cid: c.subject_id for cid, c in read.items() if on_side(c.acl.wall_side)}
    targets = {a.attachment_id: subjects.get(a.target_id) if a.target_type == "claim" else a.target_id for a in links}
    if entity_ids is None:
        found = await store.get_entities(sorted({t for t in targets.values() if t}), principal=principal)
        entity_ids = {eid for eid, e in found.items() if e.status != "archived" and on_side(e.wall_side)}
    out: dict[str, set[str]] = {}
    for a in links:
        target = targets[a.attachment_id]
        if target in entity_ids:
            out.setdefault(a.topic_id, set()).add(target)
    return out


def knows_topic(ledger: Any, principal: Principal, topic_id: str, *, managed: bool, owner_group: str | None) -> bool:
    """Whether someone knows a topic's name whatever is filed under it.

    That is everyone for a topic in the organisation file, its stewards, who approved the name, whoever made it,
    and any steward on the maker's side of the barrier, so a team's steward can file the first page there. They see
    it the same whether it is empty or holds only things they may not read, so it never tells them that something
    was filed there. Asking for a topic is not making it: a request for an id in use must not show who has it.
    """
    if managed or owner_group in principal.own_groups or topic_id in principal.viewer_topic_ids:
        return True
    first = ledger.get_version("topic", topic_id, 1)
    made = ledger.get_change_set(first.change_id) if first else None
    if made is None:
        return False
    if made.author_id == principal.user_id:
        return True
    side = (made.author or {}).get("wall_side")
    steward = any(g == FIRM_STEWARD_GROUP or g.endswith(":stewards") for g in principal.own_groups)
    return steward and side is not None and wall_allows(principal.wall_side, side)


async def end_topic_viewing(store: Any, topic_ids: set[str], *, ended_by: str) -> None:
    """End every viewer assignment to these topics. Who had access, and who ended it, stays on record."""
    for row in await store.list_viewer_assignments():
        if row["target_type"] == "topic" and row["target_id"] in topic_ids:
            await store.end_viewer_assignment(row["assignment_id"], ended_by=ended_by)


async def open_topics(store: Any, ledger: Any, topics: Sequence[Topic], principal: Principal) -> list[Topic]:
    """The topics whose names the caller may see: ones they know, and ones that lead to something they may read.

    The rest look like topics that do not exist, and the links to them are taken off the others.
    """
    known = {t.topic_id for t in topics if t.managed or t.owner_group in principal.own_groups or t.topic_id in principal.viewer_topic_ids}
    if len(known) == len(topics):
        return list(topics)
    links = await store.list_topic_attachments(principal=principal)
    known |= {a.topic_id for a in links if a.attachment_source == "page"}  # these carry the page's own readers
    if known.issuperset(t.topic_id for t in topics):
        return list(topics)
    items = {k.item_id: k for k in await store.list_knowledge_items(principal=principal) if k.knowledge_kind != "page_template"}
    ids = {t.slug: t.topic_id for t in topics}
    seen = {*known, *await pages_by_topic(store, principal, links=[a for a in links if a.topic_id not in known]), *(ids[s] for k in items.values() for s in k.topics if s in ids)}
    seen |= {a.topic_id for a in links if a.target_id in items}
    seen |= {
        t.topic_id for t in topics
        if t.topic_id not in seen and knows_topic(ledger, principal, t.topic_id, managed=t.managed, owner_group=t.owner_group)
    }
    # A topic also shows when something inside it, or merged into it, does
    by_id = {t.topic_id: t for t in topics}
    frontier = list(seen)
    while frontier:
        t = by_id.get(frontier.pop())
        for up in (t.broader_topic_id, t.merged_into_topic_id) if t else ():
            if up and up not in seen:
                seen.add(up)
                frontier.append(up)
    # The old name of a topic that shows still leads there, unless it holds something hidden of its own
    old = [t for t in topics if t.topic_id not in seen and t.merged_into_topic_id in seen]
    if old:
        used = (await store.topics_in_use())[1]
        seen |= {t.topic_id for t in old if not used.get(t.topic_id)}
    return [
        t.model_copy(update={
            "broader_topic_id": t.broader_topic_id if t.broader_topic_id in seen else None,
            "merged_into_topic_id": t.merged_into_topic_id if t.merged_into_topic_id in seen else None,
            "narrower_topic_ids": [i for i in t.narrower_topic_ids if i in seen],
            "related_topic_ids": [i for i in t.related_topic_ids if i in seen],
        })
        for t in topics if t.topic_id in seen
    ]


def split_topics(value: str | Sequence[str] | None) -> list[str]:
    """Topic ids from a list or a comma-separated parameter, with or without the ``topic:`` prefix."""
    parts = value.split(",") if isinstance(value, str) else list(value or [])
    return list(dict.fromkeys(p.strip().lower().removeprefix("topic:") for p in parts if p.strip()))


async def topic_filter(store: Any, principal: Principal, wanted: Sequence[str]) -> list[set[str]]:
    """The topic ids to match, one set for each hierarchy named: any topic in a set, and every set.

    Each topic brings everything inside it. So ``europe, asia, loans`` means loans in Europe or Asia.
    """
    topics = await store.list_topics(principal=principal, include_archived=True)
    by_slug = {t.slug: t for t in topics}
    groups: dict[str, set[str]] = {}
    for slug in wanted:
        topic = by_slug.get(slug)
        if topic is None:
            raise ValidationError(f"There is no topic '{slug}'. List the topics to see the ids")
        topic = contents.current(topics, topic)
        groups.setdefault(topic.hierarchy, set()).update(contents.subtree(contents.in_use(topics, topic), topic.topic_id))
    return list(groups.values())


async def pages_under(store: Any, principal: Principal, wanted: Sequence[str]) -> set[str]:
    """The pages the caller may read that match these topics, as in ``topic_filter``."""
    groups = await topic_filter(store, principal, wanted)
    filed = await pages_by_topic(store, principal)
    sets = [set().union(*(filed.get(tid, set()) for tid in group)) for group in groups]
    return set.intersection(*sets) if sets else set()


async def guides_under(store: Any, principal: Principal, wanted: Sequence[str]) -> set[str]:
    """Guides the caller may read that match these topics, by item id."""
    groups = await topic_filter(store, principal, wanted)
    slug_of = {t.topic_id: t.slug for t in await store.list_topics(principal=principal, include_archived=True)}
    named = [{slug_of[tid] for tid in g if tid in slug_of} for g in groups]
    items: Iterable[KnowledgeItem] = await store.list_knowledge_items(principal=principal)
    return {k.item_id for k in items if named and all(g.intersection(k.topics) for g in named)}


def matching_topics(topics: Iterable[Topic], query: str) -> list[Topic]:
    """Topics whose name, id or synonyms hold every word of the query, the closest first."""
    whole = " ".join(query.lower().split())
    words = whole.split()
    if not words:
        return []
    ranked = []
    for t in topics:
        names = [t.pref_label.lower(), t.slug, t.slug.replace("-", " "), *(a.lower() for a in t.alt_labels)]
        if any(all(w in name for w in words) for name in names):
            ranked.append((whole not in names, not any(n.startswith(whole) for n in names), t.pref_label.lower(), t))
    return [r[-1] for r in sorted(ranked, key=lambda r: r[:-1])]


async def hierarchy_trees(store: Any, principal: Principal, defined: Hierarchies | None, *, side: WallSide | None = None) -> dict[str, Any]:
    """Every hierarchy as a tree, with how many pages and guides the caller can read under each topic.

    A count covers everything inside a topic, and a page filed twice counts once. Names in the organisation
    file are open to every member, so an empty topic is still listed. The store leaves out topics made in the app
    that lead to nothing the caller may read, because the name could say something about what is there.
    """
    topics = await store.list_topics(principal=principal, include_archived=True)
    live = [t for t in topics if t.status in ("active", "proposed")]
    filed = await pages_by_topic(store, principal, side=side)
    items = [k for k in await store.list_knowledge_items(principal=principal) if k.knowledge_kind != "page_template"]
    guides: dict[str, set[str]] = {}
    for k in items:
        for slug in k.topics:
            guides.setdefault(slug, set()).add(k.item_id)
    children: dict[str | None, list[Topic]] = {}
    known = {t.topic_id for t in live}
    for t in live:
        children.setdefault(t.broader_topic_id if t.broader_topic_id in known else None, []).append(t)
    merged: dict[str, list[Topic]] = {}
    for t in topics:
        if t.merged_into_topic_id:
            merged.setdefault(t.merged_into_topic_id, []).append(t)

    def order(t: Topic) -> tuple[Any, ...]:
        return (not t.managed, t.position if t.managed else 0, t.pref_label.lower())

    def held(t: Topic, seen: frozenset[str] = frozenset()) -> tuple[set[str], set[str]]:
        pages, notes = set(filed.get(t.topic_id, ())), set(guides.get(t.slug, ()))
        for m in merged.get(t.topic_id, []):
            if m.topic_id not in seen:
                more = held(m, seen | {t.topic_id})
                pages, notes = pages | more[0], notes | more[1]
        return pages, notes

    def node(t: Topic, seen: frozenset[str]) -> tuple[dict[str, Any] | None, set[str], set[str]]:
        pages, notes = held(t)
        kids = []
        for c in sorted(children.get(t.topic_id, []), key=order):
            if c.topic_id not in seen:
                child, p, g = node(c, seen | {t.topic_id})
                pages, notes = pages | p, notes | g
                if child:
                    kids.append(child)
        if side is not None and not t.managed and not pages and not notes and not kids:  # nothing on that side
            return None, pages, notes
        return {
            "id": t.slug, "topic_id": t.topic_id, "label": t.pref_label, "description": t.description, "synonyms": t.alt_labels,
            "status": t.status, "from_file": t.managed, "pages": len(pages), "guides": len(notes), "children": kids,
        }, pages, notes

    roots: dict[str, list[dict[str, Any]]] = {}
    for t in sorted(children.get(None, []), key=order):
        built, _, _ = node(t, frozenset())
        if built:
            roots.setdefault(DEFAULT_HIERARCHY if defined is None else t.hierarchy if t.managed else OTHER_HIERARCHY, []).append(built)
    names = [(h.id, h.label, h.description) for h in defined.trees.values()] if defined else [(DEFAULT_HIERARCHY, "Topics", "")]
    if defined and roots.get(OTHER_HIERARCHY):
        names.append((OTHER_HIERARCHY, "Other topics", "Topics people made before the firm set its own"))
    retired = [
        {"id": t.slug, "label": t.pref_label, "pages": len(filed[t.topic_id])}
        for t in topics
        if t.status == "archived" and filed.get(t.topic_id)
    ]
    return {
        "from_file": defined is not None,
        "hierarchies": [
            {"id": hid, "label": label, "description": about, "topics": roots.get(hid, [])}
            for hid, label, about in names
            if roots.get(hid) or not principal.viewer_only
        ],
        # Topics that are no longer used but still have pages, which need filing somewhere else
        "retired": retired if principal.steward_unit_ids else [],
    }
