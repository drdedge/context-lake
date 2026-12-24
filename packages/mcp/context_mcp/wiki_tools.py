"""Entity pages for MCP (ADR-009): `read_wiki_structure` lists them, `read` opens one.

Both run as the caller, on the caller's side of the wall, through the same WikiService as REST.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from context_core.contents import in_use, subtree
from context_core.exceptions import NotFoundError, ValidationError
from context_core.filing import hierarchy_trees, matching_topics, pages_by_topic, split_topics
from context_core.glossary import TERM_TYPE, glossary_text, meaning, other_names, path_of
from context_core.models import KnowledgeItem, Principal, Topic
from context_core.page_refs import PageText
from context_core.wiki import EntityPage, PageSection, WikiService, page_text, topic_text
from context_query.query_words import topics_in, words_of

from context_mcp.runtime import LakeRuntime


def _wiki(runtime: LakeRuntime) -> WikiService:
    svc = runtime.extra.get("wiki")
    if svc is None:
        raise ValidationError("Entity pages are not enabled for this runtime")
    return svc


async def tool_wiki_structure(
    runtime: LakeRuntime,
    principal: Principal,
    *,
    side: str | None = None,
    entity_types: list[str] | None = None,
    topic_slug: str | None = None,
    topics: list[str] | None = None,
    hierarchy: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    limit = max(1, min(int(limit), 1000))
    if hierarchy:
        return await _one_hierarchy(runtime, principal, hierarchy, side)
    res = await _wiki(runtime).structure(
        principal, side=side, entity_types=entity_types, topic_slug=topic_slug, topics=split_topics(topics), limit=limit, offset=max(0, int(offset))
    )
    narrowed = entity_types or topic_slug or topics or offset
    if res["total"] > limit and not narrowed:
        # Too many to list: say what is there, and let the caller pick a type or topic.
        res |= {"groups": [], "next_offset": None}
    if not narrowed:
        res["topics"] = [{"id": t.id, "title": t.title, "about": t.about} for t in await _wiki(runtime).topics(principal, side=side)]
        org = runtime.extra.get("org")
        if org is not None and org.hierarchies is not None and not principal.viewer_only:
            res["hierarchies"] = [{"id": h.id, "title": h.label, "about": h.description} for h in org.hierarchies.trees.values()]
    return res


async def _one_hierarchy(runtime: LakeRuntime, principal: Principal, hierarchy: str, side: str | None) -> dict[str, Any]:
    """Every topic in one hierarchy with its id, so an assistant can file pages without guessing."""
    org = runtime.extra.get("org")
    ws = _wiki(runtime).resolve_side(principal, side)
    trees = await hierarchy_trees(runtime.store, principal, org.hierarchies if org else None, side=ws)
    found = next((h for h in trees["hierarchies"] if h["id"] == hierarchy.strip().lower()), None)
    if found is None:
        raise ValidationError(f"There is no hierarchy '{hierarchy}'. Use one of: {', '.join(h['id'] for h in trees['hierarchies'])}")
    return {"side": ws.value, "hierarchy": found}


def _hierarchy_names(runtime: LakeRuntime) -> dict[str, str]:
    org = runtime.extra.get("org")
    return {h.id: h.label for h in org.hierarchies.trees.values()} if org is not None and org.hierarchies is not None else {}


async def topics_named(runtime: LakeRuntime, principal: Principal, query: str, topics: Sequence[Topic], limit: int = 5) -> list[dict[str, Any]]:
    """Topics called this, or named in a longer query: what the term means, its other names and where it sits.

    A topic from the organisation file may hold nothing the caller can read, because its name is open to everyone in the
    firm. It looks the same whether it is empty or holds hidden pages. Any other topic has to hold something.
    """
    active = [t for t in topics if t.status == "active"]
    named = matching_topics(active, query) or [t for t, _ in topics_in(active, frozenset(words_of(query)))]
    if not named:
        return []
    filed = await pages_by_topic(runtime.store, principal)
    roots = _hierarchy_names(runtime)
    out: list[dict[str, Any]] = []
    for t in named:
        pages = set().union(*(filed.get(tid, set()) for tid in subtree(in_use(topics, t), t.topic_id)))
        others = other_names(t.alt_labels)
        term = t.managed and not principal.viewer_only and bool(t.description or others)
        if pages or term:
            entry = {"id": t.topic_id, "title": t.pref_label, "hierarchy": t.hierarchy, "pages": len(pages), "about": t.description}
            out.append(entry | {k: v for k, v in (("also_called", others), ("path", path_of(topics, t, roots))) if v})
    return out[:limit]


async def open_topic(runtime: LakeRuntime, principal: Principal, *, id_or_slug: str) -> tuple[Topic, PageText]:
    """What a topic means and where it sits, then its contents list, for the `read` tool."""
    topics = await runtime.store.list_topics(principal=principal)
    sections: list[PageSection] = []
    try:
        topic, sections = await _wiki(runtime).topic_contents(id_or_slug, principal)
    except NotFoundError:
        # A term in the organisation file is open to everyone in the firm, whether or not anything is filed under it
        slug = id_or_slug.removeprefix("topic:").strip().lower()
        found = next((t for t in topics if t.slug == slug and t.managed and t.status == "active"), None)
        if found is None or principal.viewer_only:
            raise
        topic = found
    related = set(topic.related_topic_ids)
    near = [f"{t.pref_label} [{t.topic_id}]" for t in topics if t.topic_id in related and t.status == "active"]
    about = [meaning(topic.description, other_names(topic.alt_labels)),
             f"See also {', '.join(near)}." if near and not principal.viewer_only else "",
             "" if sections else "Nothing you can read is filed here."]
    return topic, topic_text(topic, sections, path=path_of(topics, topic, _hierarchy_names(runtime)), about=" ".join(a for a in about if a))


async def open_glossary(runtime: LakeRuntime, principal: Principal) -> PageText:
    """The firm's terms, as far as the caller may see them."""
    org = runtime.extra.get("org")
    side = _wiki(runtime).resolve_side(principal, None)
    trees = await hierarchy_trees(runtime.store, principal, org.hierarchies if org else None, side=side)
    pages = await runtime.store.list_entities(principal=principal, entity_types=[TERM_TYPE], limit=None)
    return glossary_text(trees["hierarchies"], [e for e in pages if e.status != "archived"], only_filed=principal.viewer_only)


async def open_guide(runtime: LakeRuntime, principal: Principal, *, item_id: str) -> KnowledgeItem:
    """A playbook or procedure the caller may read; missing and forbidden ones look the same."""
    for item in await runtime.store.list_knowledge_items(principal=principal):
        if item.item_id == item_id:
            return item
    raise NotFoundError("Resource not found")


async def open_page(runtime: LakeRuntime, principal: Principal, *, id_or_key: str) -> tuple[EntityPage, PageText] | None:
    """One entity page for the `read` tool; missing and forbidden pages look the same.

    Without the diagram, which draws the relationships that are already listed.
    """
    try:
        page = await _wiki(runtime).build_page(id_or_key, principal)
    except NotFoundError:
        return None
    return page, page_text(page.model_copy(update={"sections": [s for s in page.sections if s.kind != "diagram"]}))


async def page_links(
    runtime: LakeRuntime, principal: Principal, page: EntityPage
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    return await _wiki(runtime).page_links(page, principal)
