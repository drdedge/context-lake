"""What a word search is looking for: its words, the topics it names, and how much of it something covers."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from context_core.contents import current, in_use, subtree
from context_core.curation import tokens
from context_core.filing import pages_by_topic
from context_core.models import Principal, Topic
from context_core.ports import StorePort

#: Words people put in a question that no page is about.
_FILLER = frozenset(
    "a an the is are was do does did can what what's whats where where's who who's which when how why "
    "our my your we i you me us it of for in on at to from by with and or find show tell get about".split()
)


_PARTS = re.compile(r"[^\W_]+")


def without_filler(query: str) -> str:
    """The words of a question that say what it is about: "what is our AUM?" becomes "AUM". Empty if that changes nothing."""
    words = query.rstrip("?!. ").split()
    kept = [w for w in words if w.lower() not in _FILLER]
    return " ".join(kept) if kept and len(kept) < len(query.split()) else ""


def _spaced(text: str) -> str:
    return " ".join(_PARTS.findall(text.lower()))


def words_of(text: str) -> dict[str, str]:
    """The words to look for, in order, each with how it was written. Stop words and punctuation are left out."""
    out: dict[str, str] = {}
    for part in re.split(r"[\s,;/]+", re.sub(r"['’]s\b", "", text)):
        found = tokens(part)
        if found or (not part.isascii() and _PARTS.search(part)):  # tokens() knows only a to z
            plain = len(found) == 1 and part.isascii() and "_" not in part
            out.setdefault(next(iter(found)) if plain else " ".join(_PARTS.findall(part.lower())), part.strip(",:?!\"'()"))
    return out


@dataclass(frozen=True, slots=True)
class NamedTopic:
    """A topic the query names, with what is filed there as the caller may read it."""

    topic: Topic
    words: frozenset[str]  # the query's words that name it
    slugs: frozenset[str]  # it and everything inside it
    pages: frozenset[str]


@dataclass(frozen=True, slots=True)
class Query:
    """A word search. ``weights`` adds up to 1: a topic's name counts as one thing, however many words it has."""

    weights: Mapping[str, float]
    written: Mapping[str, str]  # each word as the person wrote it, in order
    typing: str | None = None  # the last word, when it may be unfinished
    typed: str = ""  # that word exactly as typed so far
    topics: tuple[NamedTopic, ...] = ()
    text: str = ""  # the whole query as typed

    def names(self, names: Iterable[str]) -> bool:
        """Whether the query says one of these names in full: "Alpha Credit payment terms" says Alpha Credit.

        A name of one word does not count, because it may be meant as an ordinary word.
        """
        said = f" {_spaced(self.text)} "
        return any(" " in name and f" {name} " in said for name in map(_spaced, names))

    def share(self, words: Iterable[str]) -> float:
        """How much of the query these words cover, from 0 to 1."""
        return round(sum(self.weights[w] for w in words), 6)

    def matched(self, words: Iterable[str]) -> tuple[str, ...]:
        """For a partial match, the words it has, as the person wrote them. Empty for a full match."""
        have = set(words)
        return () if have >= set(self.weights) else tuple(dict.fromkeys(shown for w, shown in self.written.items() if w in have))

    def _form(self, word: str) -> str:
        """The forms of a word that count. Short words match few endings, so that "cents" does not find "center"."""
        typing = word == self.typing
        if " " in word:  # written as one, such as a_b_c or SOFR+575, so found only as one
            form = r"[\W_]{1,3}".join(re.escape(w) for w in word.split()) + r"\b"
            return f"(?:{re.escape(self.typed)}|{form})" if typing else form
        if len(word) == 4 and word.isalpha() and word[-1] == "e":  # rate, rates, rated, rating
            word, endings = word[:-1], r"(?:e[sdr]?|ing)\b"
        else:
            endings = "" if len(word) > 4 else r"(?:s|y|ly|ed|ing|or)?\b" if len(word) == 4 else r"s?\b" if len(word) == 3 and word.isalpha() else r"\b"
        form = re.escape(word) + (endings if word[-1].isalnum() else "")
        return f"(?:{re.escape(self.typed)}|{form})" if typing else form

    @property
    def pattern(self) -> str:
        """Longest words first, because the first that fits is the one ripgrep reports."""
        return r"\b(?:" + "|".join(self._form(w) for w in sorted(self.weights, key=lambda w: (-len(w), w))) + ")"

    def credit(self, matched: str) -> frozenset[str]:
        """The query's words that a match stands for: "reporting" is also a match for "report"."""
        return frozenset(w for w in self.weights if re.match(self._form(w), matched))

    def words_in(self, text: str) -> frozenset[str]:
        """The query's words in a short text, by the same rule as the search itself."""
        hits = {m.group().lower() for m in re.finditer(self.pattern, text, re.IGNORECASE)}
        return frozenset().union(*(self.credit(h) for h in hits))


def topics_in(topics: Iterable[Topic], words: frozenset[str], typed: str | None = None, last: str | None = None) -> list[tuple[Topic, frozenset[str]]]:
    """Topics the query names in full, by name, id or synonym, with the words that name them; the longest names first.

    "covenants united kingdom" names Covenants and United Kingdom, and not United States.
    ``typed`` is a last word that may be unfinished, and ``last`` the query's word for it.
    """
    out = []
    for t in topics:
        best: frozenset[str] = frozenset()
        for name in (t.pref_label, t.slug, *t.alt_labels):
            for named in {frozenset(words_of(name)), frozenset(words_of(name.replace("-", " ")))}:
                used, left = named & words, named - words
                if typed and last and len(typed) > 1 and len(left) == 1 and next(iter(left)).startswith(typed):
                    used, left = used | {last}, frozenset()
                if not left and len(used) > len(best):
                    best = used
        if best:
            out.append((t, best))
    return sorted(out, key=lambda m: (-len(m[1]), m[0].pref_label.lower(), m[0].topic_id))


async def parse(store: StorePort, principal: Principal, text: str, listed: Sequence[Topic] | None = None, *, typing: bool = False) -> Query | None:
    """The query's words and the topics it names, or None if it has only stop words or punctuation.

    Topics come from the caller's own list (``listed``, with retired ones, if already read), and only pages the caller may read count as filed there, so a topic
    or a filing they may not see changes nothing.
    """
    written = words_of(without_filler(text) or text)
    if not written:
        return None
    words = frozenset(written)
    typed = text.split()[-1].lower()
    last = next(reversed(written)) if typing else None
    if last and not typed.startswith(last.split()[0]):
        last = None  # the text ends in a word that is not searched for

    if listed is None:
        listed = await store.list_topics(principal=principal, include_archived=True)
    found = topics_in([t for t in listed if t.status != "archived"], words, typed if last else None, last)
    topics: list[NamedTopic] = []
    if found:
        inside = {t.topic_id: subtree(in_use(listed, now), now.topic_id) for t, _ in found for now in [current(listed, t)]}
        wanted = set().union(*inside.values())
        links = [a for a in await store.list_topic_attachments(principal=principal) if a.topic_id in wanted]
        filed = await pages_by_topic(store, principal, links=links)
        slugs = {t.topic_id: t.slug for t in listed}
        topics = [
            NamedTopic(t, used, frozenset(slugs[i] for i in inside[t.topic_id] if i in slugs),
                       frozenset().union(*(filed.get(i, ()) for i in inside[t.topic_id])))
            for t, used in found
        ]

    units: list[frozenset[str]] = []
    left = set(words)
    for t in topics:
        if t.words <= left:
            units.append(t.words)
            left -= t.words
    units += [frozenset({w}) for w in left]
    weights = {w: 1 / len(units) / len(unit) for unit in units for w in unit}
    return Query(weights, written, last, typed, tuple(topics), text)
