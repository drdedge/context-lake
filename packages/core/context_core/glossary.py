"""The firm's terms: what each means, its other names and where it sits.

There is no separate list to keep. A term is a topic in the firm's hierarchies (its label, description and synonyms, all
in the organisation file) or a page, with its name, other names and description. Callers pass in topics and pages that
were read as the person asking, so a term on the far side of the information barrier is never here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from context_core.contents import short
from context_core.models import Entity, Topic
from context_core.page_refs import PageText, markdown_text

#: Pages of this type explain a term, a rule or an idea. Other pages are about a thing, and search finds those by name.
TERM_TYPE = "concept"
#: Other names shown for one term.
NAMES_SHOWN = 6


def other_names(names: Iterable[str]) -> list[str]:
    """Each on one line, because a line break could pass for another term."""
    return list(dict.fromkeys(" ".join(n.split()) for n in names if n.strip()))[:NAMES_SHOWN]


def path_of(topics: Sequence[Topic], topic: Topic, roots: Mapping[str, str]) -> list[str]:
    """Where a topic sits, from its hierarchy down to the topic above it. ``roots`` are the hierarchies' names."""
    by_id, seen, up = {t.topic_id: t for t in topics}, {topic.topic_id}, []
    parent = by_id.get(topic.broader_topic_id or "")
    while parent is not None and parent.topic_id not in seen:
        seen.add(parent.topic_id)
        up.append(parent.pref_label)
        parent = by_id.get(parent.broader_topic_id or "")
    return [*([roots[topic.hierarchy]] if topic.managed and topic.hierarchy in roots else []), *reversed(up)]


def meaning(about: str, others: Sequence[str]) -> str:
    """What a term means and its other names, in one line. Empty if there is nothing to say."""
    return " ".join([f"{about.rstrip('.')}."] * bool(about) + [f"Also called {', '.join(others)}."] * bool(others))


def _line(name: str, ident: str, about: str, others: Sequence[str], pages: int | None = None) -> str:
    held = f" ({pages} page{'' if pages == 1 else 's'})" if pages else ""
    said = meaning(about, others)
    return f"{name} [{ident}]{held}" + (f": {said}" if said else "")


def glossary_text(trees: Sequence[Mapping[str, Any]], pages: Iterable[Entity], *, only_filed: bool = False) -> PageText:
    """The whole glossary as numbered lines: each hierarchy as an outline, then the pages that explain a term, A to Z.

    ``only_filed`` leaves out topics with nothing the reader can open, for someone from outside the firm.
    """
    out = ["# Glossary", "", "_The firm's terms. Search with a term to see its meaning and what is filed under it._"]

    def outline(topics: Sequence[Mapping[str, Any]], depth: int) -> None:
        for t in topics:
            if t["status"] == "active" and (not only_filed or t["pages"] or t["guides"]):
                out.append("  " * depth + "- " + _line(t["label"], t["topic_id"], t["description"], other_names(t["synonyms"]), t["pages"]))
            outline(t["children"], depth + 1)

    for tree in trees:
        start = len(out)
        out.extend(["", f"## {tree['label']}", ""])
        outline(tree["topics"], 0)
        if len(out) == start + 3:
            del out[start:]
    letter = ""
    for e in sorted(pages, key=lambda e: (e.display_name.lower(), e.canonical_key)):
        first = e.display_name[:1].upper()
        if first != letter:
            letter = first
            out.extend(["", f"## Pages: {letter}", ""])
        out.append("- " + _line(" ".join(e.display_name.split()), e.canonical_key, short(e.description), other_names(e.aliases)))
    return markdown_text("\n".join(out) + "\n")
