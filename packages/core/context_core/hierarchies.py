"""The firm's own hierarchies, written in the organisation file (ADR-018).

A firm lists its topics, and any other way it wants to browse the wiki (systems, processes, places), as
trees under ``hierarchies:``. Every node becomes a topic, so pages can be filed under it, searched by it
and shared by it. The file is the only place these topics are edited.

A node's ``id`` is what pages and links point at, so it stays the same when a node is renamed or moved.
Pure Python, no database: callers pass in the topics that exist and save what ``plan`` returns.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from context_core.content_checks import find_secrets
from context_core.models import Topic

DEFAULT_HIERARCHY = "topics"

_ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_MAX_ID = 100  # "topic:<id>" has to fit its column
_MAX_LABEL = 200
_MAX_DEPTH = 10
#: The heading for topics people made in the app when the file defines the hierarchies.
OTHER_HIERARCHY = "other"
_HIERARCHY_KEYS = {"label", "description", "nodes"}
_NODE_KEYS = {"id", "label", "description", "synonyms", "related", "former_ids", "status", "replaced_by", "children"}
_KIND_KEYS = {"id", "label", "description", "under"}
#: Topic fields the file decides. A stored topic is rewritten only when one of them differs.
_FROM_FILE = (
    "pref_label", "alt_labels", "description", "hierarchy", "position", "managed", "broader_topic_id",
    "narrower_topic_ids", "related_topic_ids", "topic_kind", "merged_into_topic_id", "status",
)


class HierarchyError(ValueError):
    """The hierarchies cannot be used. ``problems`` lists everything that has to be fixed."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = list(problems)
        super().__init__("The hierarchies in the organisation file need fixing:\n" + "\n".join(f"- {p}" for p in self.problems))


@dataclass(frozen=True)
class Node:
    id: str
    hierarchy: str
    label: str
    parent: str | None
    position: int
    description: str = ""
    synonyms: tuple[str, ...] = ()
    related: tuple[str, ...] = ()
    former_ids: tuple[str, ...] = ()
    retired: bool = False
    replaced_by: str | None = None


@dataclass(frozen=True)
class Hierarchy:
    id: str
    label: str
    description: str = ""


@dataclass(frozen=True)
class PageKind:
    id: str
    label: str
    under: str
    description: str = ""


@dataclass(frozen=True)
class PageKinds:
    """Which kinds of page people can make: the built-in ones, less ``hide``, plus ``add``."""

    add: tuple[PageKind, ...] = ()
    hide: frozenset[str] = frozenset()


@dataclass
class Plan:
    """What reading the file would change in the lake."""

    save: list[Topic] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    #: (old, new) topic ids that are the same topic under a new id, so people keep the access they were given
    renamed: list[tuple[str, str]] = field(default_factory=list)
    #: Topic ids that became part of another topic. Access to them ends, because it would now open more
    ended: list[str] = field(default_factory=list)


class _Reader:
    """Walks the file and collects every problem, so one run of the check shows them all."""

    def __init__(self) -> None:
        self.problems: list[str] = []

    def mapping(self, value: Any, where: str, allowed: Collection[str]) -> dict[str, Any]:
        if not isinstance(value, dict):
            self.problems.append(f"{where} must be a mapping")
            return {}
        for key in value:
            if key not in allowed:
                self.problems.append(f"{where}: unknown setting '{key}' (use {', '.join(sorted(allowed))})")
        return value

    def items(self, value: Any, where: str) -> list[Any]:
        if value is None:
            return []
        if not isinstance(value, list):
            self.problems.append(f"{where} must be a list")
            return []
        return value

    def ident(self, value: Any, where: str) -> str:
        text = "" if value is None else str(value).strip()
        if not _ID_RE.fullmatch(text) or len(text) > _MAX_ID:
            self.problems.append(
                f"{where}: the id {text!r} must be lower-case letters, digits and single hyphens, up to {_MAX_ID} characters"
            )
        return text

    def text(self, value: Any, where: str, *, limit: int = 2000) -> str:
        if isinstance(value, (dict, list)):
            self.problems.append(f"{where} must be text")
            return ""
        text = " ".join(str(value or "").split())
        if len(text) > limit:
            self.problems.append(f"{where} is longer than {limit} characters")
        if find_secrets(text):
            self.problems.append(f"{where} holds a secret; everyone in the firm can read it")
        return text


@dataclass
class Hierarchies:
    trees: dict[str, Hierarchy] = field(default_factory=dict)
    nodes: dict[str, Node] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Any) -> Hierarchies | None:
        """The hierarchies, or None when the file has no such section."""
        if data is None:
            return None
        read = _Reader()
        out = cls()
        if not isinstance(data, dict) or not data:
            raise HierarchyError(["'hierarchies' must map a name, such as topics, to its nodes"])
        for raw_id, raw in data.items():
            hid = read.ident(raw_id, "hierarchies")
            if hid == OTHER_HIERARCHY:
                read.problems.append(f"'{hid}' is kept for topics made in the app; give the hierarchy another name")
            body = read.mapping(raw, hid, _HIERARCHY_KEYS)
            label = read.text(body.get("label"), f"{hid}.label", limit=_MAX_LABEL) or hid.replace("-", " ").capitalize()
            out.trees[hid] = Hierarchy(hid, label, read.text(body.get("description"), f"{hid}.description"))
            out._add(read, body.get("nodes"), f"{hid}.nodes", hid, None)
        out._check(read)
        if read.problems:
            raise HierarchyError(read.problems)
        return out

    def _add(self, read: _Reader, raw_nodes: Any, where: str, hierarchy: str, parent: str | None, depth: int = 1) -> None:
        if raw_nodes and depth > _MAX_DEPTH:
            read.problems.append(f"'{parent}' is {_MAX_DEPTH} levels deep, so it cannot hold more topics")
            return
        for position, raw in enumerate(read.items(raw_nodes, where)):
            at = f"{where}[{position + 1}]"
            body = read.mapping(raw, at, _NODE_KEYS)
            if not body:
                continue
            nid = read.ident(body.get("id"), at)
            label = read.text(body.get("label"), f"{nid}.label", limit=_MAX_LABEL)
            if not label:
                read.problems.append(f"'{nid}' needs a label")
            if nid in self.nodes:
                read.problems.append(f"'{nid}' is used twice; an id must be unique across all hierarchies")
                continue
            status = body.get("status") or "active"
            if status not in ("active", "retired"):
                read.problems.append(f"'{nid}': status must be active or retired")
            replaced_by = body.get("replaced_by")

            def words(key: str, owner: str = nid, source: dict[str, Any] = body) -> tuple[str, ...]:
                found = [read.text(v, f"{owner}.{key}", limit=_MAX_LABEL) for v in read.items(source.get(key), f"{owner}.{key}")]
                return tuple(dict.fromkeys(v for v in found if v))

            self.nodes[nid] = Node(
                id=nid,
                hierarchy=hierarchy,
                label=label,
                parent=parent,
                position=position,
                description=read.text(body.get("description"), f"{nid}.description"),
                synonyms=words("synonyms"),
                related=words("related"),
                former_ids=words("former_ids"),
                retired=status == "retired",
                replaced_by=str(replaced_by).strip() if replaced_by else None,
            )
            self._add(read, body.get("children"), f"{nid}.children", hierarchy, nid, depth + 1)

    def _check(self, read: _Reader) -> None:
        former: dict[str, str] = {}
        meanings: dict[str, set[str]] = {}
        siblings: Counter[tuple[str, str | None, str]] = Counter()
        for n in self.nodes.values():
            for other in n.related:
                if other not in self.nodes:
                    read.problems.append(f"'{n.id}' is related to '{other}', which is not in the file")
            for old in n.former_ids:
                read.ident(old, f"{n.id}.former_ids")
                if old in self.nodes:
                    read.problems.append(f"'{old}' is a former id of '{n.id}' and is also still in use")
                elif former.setdefault(old, n.id) != n.id:
                    read.problems.append(f"'{old}' is a former id of both '{former[old]}' and '{n.id}'")
            if n.replaced_by is not None:
                target = self.nodes.get(n.replaced_by)
                if not n.retired:
                    read.problems.append(f"'{n.id}' has replaced_by, so it also needs status: retired")
                if target is None:
                    read.problems.append(f"'{n.id}' is replaced by '{n.replaced_by}', which is not in the file")
                elif target.retired:
                    read.problems.append(f"'{n.id}' is replaced by '{target.id}', which is retired itself")
            if n.retired:
                live = [c.id for c in self.nodes.values() if c.parent == n.id and not c.retired]
                if live:
                    read.problems.append(f"'{n.id}' is retired but still holds {', '.join(live)}; move them first")
                continue
            siblings[(n.hierarchy, n.parent, n.label.casefold())] += 1
            for word in (n.label, *n.synonyms):
                meanings.setdefault(word.casefold(), set()).add(n.id)
        for (hierarchy, parent, label), count in siblings.items():
            if count > 1:
                read.problems.append(f"'{parent or hierarchy}' holds {count} nodes called '{label}'")
        self.warnings = [
            f"'{word}' means {', '.join(sorted(ids))}, so a search for it finds them all"
            for word, ids in sorted(meanings.items())
            if len(ids) > 1
        ]

    # ------------------------------------------------------------- the lake
    def plan(self, stored: Iterable[Topic], *, filed: Mapping[str, int], viewed: Collection[str], owner_group: str) -> Plan:
        """Compare the file with the topics in the lake.

        ``filed`` counts what is filed under each topic and ``viewed`` holds the topics someone was given
        read access to, both by topic id. A topic that is in use never disappears because its lines are
        missing: the file has to say that it is retired, so a slip in an editor cannot hide pages.
        """
        plan = Plan()
        stored = list(stored)
        by_slug = {t.slug: t for t in stored}
        former = {old: n.id for n in self.nodes.values() for old in n.former_ids}
        # A topic people already made under this id is taken over, with its pages, whatever its internal id
        ids = {slug: by_slug[slug].topic_id if slug in by_slug else f"topic:{slug}" for slug in (*self.nodes, *former)}
        taken = {t.topic_id: t.slug for t in stored}
        for slug, tid in ids.items():
            if taken.get(tid, slug) != slug:
                plan.problems.append(f"'{slug}' cannot be used: an older topic called '{taken[tid]}' already has that internal id")

        wanted: dict[str, Topic] = {}

        def want(slug: str, **values: Any) -> None:
            base = by_slug.get(slug) or Topic(topic_id=ids[slug], slug=slug, pref_label=slug, owner_group=owner_group)
            wanted[slug] = base.model_copy(update={"managed": True, **values})

        replaced: dict[str, list[str]] = {}
        for n in self.nodes.values():
            if n.replaced_by:
                replaced.setdefault(n.replaced_by, []).extend((n.label, *n.synonyms))
        for n in self.nodes.values():
            words = dict.fromkeys(w for w in (*n.synonyms, *replaced.get(n.id, ())) if w != n.label)
            want(
                n.id,
                pref_label=n.label,
                alt_labels=list(words),
                description=n.description,
                hierarchy=n.hierarchy,
                position=n.position,
                broader_topic_id=ids[n.parent] if n.parent else None,
                related_topic_ids=[ids[r] for r in n.related],
                merged_into_topic_id=ids[n.replaced_by] if n.replaced_by else None,
                status="merged" if n.replaced_by else "archived" if n.retired else "active",
                topic_kind="merged_alias" if n.replaced_by else "curated_core",
            )
        for old, now in former.items():
            node = self.nodes[now]
            label = by_slug[old].pref_label if old in by_slug else node.label
            want(
                old, pref_label=label, hierarchy=node.hierarchy, broader_topic_id=None,
                related_topic_ids=[], merged_into_topic_id=ids[now], status="merged", topic_kind="merged_alias",
            )
            if ids[old] in viewed:
                joined = [o for o in node.former_ids if o in by_slug and o != old and by_slug[o].merged_into_topic_id != ids[old]]
                if now in by_slug or joined:
                    plan.ended.append(ids[old])
                    plan.changes.append(f"end the access people were given to '{old}', because it is now part of '{now}'")
                else:
                    plan.renamed.append((ids[old], ids[now]))

        others = [t for t in stored if t.slug not in wanted]
        for t in others:
            if not t.managed or t.status != "active":
                continue
            # What was filed or shared under an old name of this topic stays there and is found through it
            names = _names_of(t.topic_id, stored)
            pages = sum(filed.get(i, 0) for i in names)
            uses = [f"{pages} pages or guides filed under it"] if pages else []
            uses += ["people who were given access to it"] if names.intersection(viewed) else []
            if uses:
                plan.problems.append(
                    f"'{t.slug}' ({t.pref_label}) is missing from the file but has {' and '.join(uses)}. Put it back and "
                    "add 'status: retired', with 'replaced_by: <id>' if another topic takes over, or list "
                    f"'{t.slug}' under the former_ids of the node that was renamed"
                )
            wanted[t.slug] = t.model_copy(update={"status": "archived"})

        # Children are derived from the parents, including topics people made in the app under one of these
        everything = [*wanted.values(), *(t for t in others if t.slug not in wanted)]
        inside: dict[str, list[Topic]] = {}
        for t in everything:
            if t.broader_topic_id:
                inside.setdefault(t.broader_topic_id, []).append(t)
        for slug, t in wanted.items():
            children = sorted(inside.get(t.topic_id, []), key=lambda c: (not c.managed, c.position, c.slug))
            after = t.model_copy(update={"narrower_topic_ids": [c.topic_id for c in children]})
            before = by_slug.get(slug)
            if before is None or any(getattr(before, f) != getattr(after, f) for f in _FROM_FILE):
                plan.save.append(after)
                note = _describe(before, after, {x.topic_id: x.slug for x in everything})
                if note:
                    # Moving a topic in or out of one that was shared changes what those people can read
                    shared = _reaches(after.topic_id, stored, viewed) or _reaches(after.topic_id, everything, viewed)
                    plan.changes.append(note + (" (changes what people who were given access to a topic can read)" if shared else ""))
        return plan


def _names_of(topic_id: str, topics: Sequence[Topic]) -> set[str]:
    """A topic and every topic that leads to it, by internal id."""
    found, frontier = {topic_id}, [topic_id]
    while frontier:
        cur = frontier.pop()
        for t in topics:
            if t.merged_into_topic_id == cur and t.topic_id not in found:
                found.add(t.topic_id)
                frontier.append(t.topic_id)
    return found


def _reaches(topic_id: str, topics: Iterable[Topic], viewed: Collection[str]) -> bool:
    """Whether the topic, or one it sits in or was merged into, was shared with someone."""
    by_id = {t.topic_id: t for t in topics}
    frontier, seen = [topic_id], set()
    while frontier:
        t = by_id.get(frontier.pop())
        if t is None or t.topic_id in seen:
            continue
        if t.topic_id in viewed:
            return True
        seen.add(t.topic_id)
        frontier += [x for x in (t.broader_topic_id, t.merged_into_topic_id) if x]
    return False


def _describe(before: Topic | None, after: Topic, slugs: Mapping[str, str]) -> str:
    name = f"'{after.slug}' ({after.pref_label})"
    if after.status == "merged" and (before is None or before.status != "merged" or before.merged_into_topic_id != after.merged_into_topic_id):
        return f"redirect {name} to '{slugs.get(after.merged_into_topic_id or '', '')}'"
    if before is None:
        return f"add {name}"
    if after.status == "archived" and before.status != "archived":
        return f"retire {name}"
    done = []
    if not before.managed:
        done.append("take over from the app")
    if before.status != after.status:
        done.append("bring back")
    if before.pref_label != after.pref_label:
        done.append(f"rename from '{before.pref_label}'")
    if before.broader_topic_id != after.broader_topic_id or before.hierarchy != after.hierarchy:
        done.append(f"move to '{slugs.get(after.broader_topic_id or '', after.hierarchy)}'")
    if not done and all(getattr(before, f) == getattr(after, f) for f in _FROM_FILE if f != "narrower_topic_ids"):
        return ""  # only its children changed, and they are listed themselves
    return f"{' and '.join(done) or 'update'} {name}"


def released(stored: Iterable[Topic]) -> list[Topic]:
    """Topics to hand back to the app once the file no longer has hierarchies."""
    return [t.model_copy(update={"managed": False, "hierarchy": DEFAULT_HIERARCHY}) for t in stored if t.managed]


def page_kinds_from_dict(data: Any) -> PageKinds:
    """The optional ``page_kinds:`` section: kinds of page to add to the built-in ones, and kinds to hide."""
    if data is None:
        return PageKinds()
    read = _Reader()
    body = read.mapping(data, "page_kinds", {"add", "hide"})
    add = []
    for n, raw in enumerate(read.items(body.get("add"), "page_kinds.add")):
        where = f"page_kinds.add[{n + 1}]"
        kind = read.mapping(raw, where, _KIND_KEYS)
        kid = read.ident(kind.get("id"), where).replace("-", "_")
        label = read.text(kind.get("label"), f"{where}.label", limit=_MAX_LABEL)
        if not label:
            read.problems.append(f"{where} needs a label")
        add.append(PageKind(kid, label, str(kind.get("under") or "thing").strip(), read.text(kind.get("description"), f"{where}.description")))
    hide = frozenset(str(k).strip().replace("-", "_") for k in read.items(body.get("hide"), "page_kinds.hide"))
    if read.problems:
        raise HierarchyError(read.problems)
    return PageKinds(add=tuple(add), hide=hide)
