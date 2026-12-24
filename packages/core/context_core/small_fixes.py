"""Decides, by fixed rules, whether a change to a page is only a small fix (ADR-021).

A steward may approve a small fix their own assistant suggested. Every other change by the assistant to a page needs a
second steward, so this module lists what is allowed, compares every other part of the page for equality, and says no
whenever it is unsure. No model and nothing the assistant says about its own change is asked.

A small fix is one or more of these, and nothing else, on a public-side page that one team or business unit reads:

- a spelling slip in the text or summary, from the list in ``misspellings.yaml``
- a wiki link to a page that is not there, pointed at the one page whose title is the link's own words
- a later "last checked" date on a data source that has one, up to today
"""

from __future__ import annotations

import re
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

import yaml

from context_core import records
from context_core.compression import utc_now
from context_core.exceptions import ValidationError
from context_core.models import Entity, Principal, WallSide
from context_core.org import FIRM_ALL_GROUP, FIRM_UNIT_ID

#: As the web app reads them (apps/web/src/utils/wikiLinks.ts).
_LINK = re.compile(r"\[\[([^\][|]+?)(?:\|([^\][]+?))?\]\]")
#: A lower-case word with ordinary punctuation. A capital may start a name, which can be spelt any way it likes.
_WORD = re.compile(r"(\(?)([a-z]+)([.,;:!?)]*)")
#: Anywhere on the page, these mean that some of it is code or a quotation, which may run over several lines.
_MARKS = re.compile(r"[\"“”„«»‹›‘`]|~~~|<\w|(?<!\w)['’]|['’](?!\w)|\bsic\b", re.I)
#: Letters, digits and plain punctuation, single spaces, from a letter to a full stop. The NUL stands for a link.
_SENTENCES = re.compile(r"[A-Za-z\x00](?:[A-Za-z0-9\x00,;()%&'’-]| (?! )|[.!?](?= |$))*[.!?]")
#: Words that often come with an exact word to copy: "Type seperate in the search box."
_NAMING = re.compile(
    r"\b(?:called|names?|named|titles?|titled|labels?|labell?ed|marked|says?|reads?|states?|entitled|known|spelt|spelled|spelling|types?|typed"
    r"|enter(?:s|ed)?|search(?:es|ed)?|words?|head(?:ed|ings?)|subject|passwords?|passphrase|codes?|tags?|tagged|keywords?|folders?|tabs?|columns?"
    r"|fields?|filters?|buttons?|click|press|select|choose)\b",
    re.I,
)
#: "a) Files", "A. Files" and "iv. Files" are items of a list.
_ITEM = re.compile(r"[A-Za-z0-9]{1,4}[.)] ")
#: The line above: nothing, or a sentence. Not a label, a list, a table or a rule.
_OPENS_NOTHING = re.compile(rf"\s*|{_SENTENCES.pattern}")
_RULE = re.compile(r"\s*(?:=+|-+)\s*")


@cache
def misspellings() -> dict[str, str]:
    return dict(yaml.safe_load(Path(__file__).with_name("misspellings.yaml").read_text(encoding="utf-8")))


class _NotSmall(Exception):
    """Some part of the change is more than a small fix, or might be."""


def _same(old: Any, new: Any) -> None:
    if old != new:
        raise _NotSmall


def _plain(name: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", name.casefold()))


def _pop(value: dict[str, Any], *keys: str) -> list[Any]:
    return [value.pop(k, None) for k in keys]


class SmallFixes:
    """The check for one change, whose items are looked at together. The wiki is read once, and only if it is needed.

    It is read as the author. A page hidden from them counts as missing, so the answer never says that it exists.
    """

    def __init__(self, store: Any, author: Principal) -> None:
        self._store, self._author = store, author
        self._pages: list[Entity] | None = None

    async def _read(self) -> None:
        if self._pages is None:
            self._pages = await self._store.list_entities(principal=self._author, limit=None)
            topics = await self._store.list_topics(principal=self._author, include_archived=True)
            self._known = {k.casefold() for e in self._pages for k in (e.canonical_key, e.entity_id)}
            self._known |= {k.casefold() for t in topics for k in (t.slug, f"topic:{t.slug}", t.topic_id)}

    async def found(self, before: dict[str, Any] | None, after: dict[str, Any] | None) -> list[str]:
        """What a change to a page puts right, one line each, or nothing if any part of it is more than a small fix."""
        if not before or not after:
            return []
        try:
            return list(dict.fromkeys(await self._look(before, after)))
        except (_NotSmall, ValueError, KeyError, TypeError, ValidationError):
            return []

    async def _look(self, before: dict[str, Any], after: dict[str, Any]) -> list[str]:
        old, new = (Entity.model_validate(p).model_dump(mode="json") for p in (before, after))
        readers = new["read_acl_groups"]
        if new["wall_side"] != WallSide.public_side.value or len(readers) != 1 or new["status"] != "active":
            raise _NotSmall
        if not readers[0].startswith("unit:") or readers[0] == f"unit:{FIRM_UNIT_ID}":
            raise _NotSmall
        (text, _), (text2, _) = _pop(old, "description", "updated_at"), _pop(new, "description", "updated_at")
        record, record2 = (p["attributes"].pop("record", None) for p in (old, new))
        _same(old, new)
        texts, found = [(text, text2)], []
        if isinstance(record, dict) and isinstance(record2, dict):
            _same((record.get("kind"), record.get("schema")), (record2.get("kind"), record2.get("schema")))
            a, b = (records.parse(r["kind"], r).model_dump(mode="json") for r in (record, record2))
            (text, day), (text2, day2) = _pop(a, "summary", "last_checked"), _pop(b, "summary", "last_checked")
            _same(a, b)
            texts.append((text, text2))
            found += _checked(day or "", day2 or "")
        else:
            _same(record, record2)
        links = []
        for x, y in texts:
            changed, spelling = _text(x, y)
            links += changed
            found += spelling
        if links:  # everything that needs no reading has passed
            await self._read()
            found += [self._check_link(a, b, readers[0]) for a, b in links]
        return found

    def _check_link(self, old: re.Match[str], new: re.Match[str], readers: str) -> str:
        assert self._pages is not None
        if not old[2] or old[2] != new[2]:
            raise _NotSmall  # without words of its own, a link shows the new page's title, which readers did not see before
        was, now = old[1].strip(), new[1].strip()
        if was.casefold() in self._known or was.casefold().startswith(("topic:", "unit:")):
            raise _NotSmall  # it works, or names a topic or team, which come from the organisation file
        page = next((e for e in self._pages if e.canonical_key == now), None)
        words = _plain(old[2])
        named = [e for e in self._pages if e.status != "archived" and _plain(e.display_name) == words]
        if page is None or page.status != "active" or not words or [e.entity_id for e in named] != [page.entity_id]:
            raise _NotSmall
        if page.wall_side != WallSide.public_side or not {FIRM_ALL_GROUP, readers}.intersection(page.read_acl_groups):
            raise _NotSmall  # some readers could not open it
        return f"The link to {was} now goes to {page.display_name}"


def _spelling(old: str, new: str) -> list[str]:
    """The slips put right between two pieces of text."""
    found: list[str] = []
    was, now = old.split("\n"), new.split("\n")
    _same(len(was), len(now))
    for before, after in zip(was, now):
        if before == after:
            continue
        a, b = re.split(r"(\s+)", before), re.split(r"(\s+)", after)
        _same(len(a), len(b))
        for x, y in zip(a, b):
            if x == y:
                continue
            m, n = _WORD.fullmatch(x), _WORD.fullmatch(y)
            if m is None or n is None or m[1] != n[1] or m[3] != n[3] or misspellings().get(m[2]) != n[2]:
                raise _NotSmall
            found.append(f"Spelling: {m[2]} becomes {n[2]}")
    return found


def _in_plain_sentences(old: str, new: str) -> bool:
    """Whether every changed line is ordinary prose. In a quotation, heading, list, table, label or file name the exact
    letters can matter, so a line counts only if it looks like a sentence and does not follow something that opens one of those."""
    was, now = old.split("\n"), new.split("\n")
    if _MARKS.search(old):
        return False
    above = ""
    for before, after, below in zip(was, now, [*was[1:], ""]):
        if before != after:
            if not _SENTENCES.fullmatch(before) or _ITEM.match(before) or not _OPENS_NOTHING.fullmatch(above) or _RULE.fullmatch(below):
                return False
            if _NAMING.search(before) or _NAMING.search(above):
                return False
        above = before if before.strip() else above  # a blank line does not end a list or a quotation
    return True


def _text(old: str, new: str) -> tuple[list[tuple[re.Match[str], re.Match[str]]], list[str]]:
    """The links that go somewhere else, and the slips put right."""
    old, new = old.rstrip(), new.rstrip()  # a proposal's text arrives without the space at its end
    if "\x00" in old + new:
        raise _NotSmall
    links, relinked = list(_LINK.finditer(old)), list(_LINK.finditer(new))
    _same(len(links), len(relinked))
    # A mark no page holds stands for each link, so the words around them are compared line by line as they read
    old, new = _LINK.sub("\x00", old), _LINK.sub("\x00", new)
    spelling = _spelling(old, new)
    if spelling and not _in_plain_sentences(old, new):
        raise _NotSmall
    return [(a, b) for a, b in zip(links, relinked) if a[0] != b[0]], spelling


def _checked(old: str, new: str) -> list[str]:
    if old == new:
        return []
    if not date.fromisoformat(old) < date.fromisoformat(new) <= utc_now().date():
        raise _NotSmall
    return [f"Last checked on {new}"]


__all__ = ["SmallFixes", "misspellings"]
