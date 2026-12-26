"""Text search with ripgrep over exactly what the caller may read.

The access rules hold twice:

1. **Before the search.** Text is grouped by the access sets a reader needs (the page's, the claim's
   and, for a relationship, the other page's). Only groups the caller holds in full are handed to
   ripgrep, so hidden text is never searched and cannot show up in results, counts or timing. For
   someone viewing a topic, only the records filed under it are added.
2. **After the search.** Every match is read again from the store as the caller, and its text comes
   from that read. A match the store will not return is dropped, whatever the first step decided.

The text is kept in memory and piped to ripgrep. It is never written to disk, so there is no second
copy of private-side material to protect or back up. Personal notes are not in it at all: they are
read for their owner on each search and searched on their own.

ripgrep's patterns run in linear time, so a caller's pattern cannot stall the server the way a
backtracking engine can.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import threading
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from itertools import accumulate, islice
from typing import Any, Literal

from context_core.exceptions import ContextLakeError, ValidationError
from context_core.models import Claim, Entity, MemoryRecord, Principal, Topic
from context_core.records import record_of, search_text, texts
from context_core.wiki import predicate_label

from context_query.query_words import Query, parse

Match = Literal["words", "exact", "regex"]
Kind = Literal["page", "claim", "memory"]

MAX_PATTERN = 500
TIMEOUT_SECONDS = 5.0
_READ_BATCH = 50
HALF, THIRD = 0.5, 0.333
_NAMED = 0.999  # the rank of a page the query names, just below one with every word
ORDER = {"page": 0, "claim": 1, "memory": 2}


@dataclass(frozen=True, slots=True)
class Row:
    """What one line of searchable text stands for."""

    kind: Kind
    id: str
    entity_id: str = ""
    scope_type: str = ""
    other_id: str = ""  # the page a relationship points at
    names: frozenset[str] = frozenset()  # a page's exact names, lower case


@dataclass(slots=True)
class _Group:
    """Lines that need the same access sets."""

    rows: list[Row] = field(default_factory=list)
    plain: list[str] = field(default_factory=list)
    titled: list[str] = field(default_factory=list)  # with the page title, for word search
    plain_bytes: bytes = b""
    titled_bytes: bytes = b""

    def add(self, row: Row, text: str, title: str = "") -> None:
        line = _one_line(text)
        self.rows.append(row)
        self.plain.append(line)
        self.titled.append(f"{line}\t{_one_line(title)}" if title else line)

    def seal(self) -> _Group:
        self.plain_bytes = _encode(self.plain)
        self.titled_bytes = _encode(self.titled)
        return self

    def only(self, record_ids: frozenset[str]) -> _Group:
        """The lines about these records: the page itself, and claims whose pages are all among them."""
        part = _Group()
        for row, plain, titled in zip(self.rows, self.plain, self.titled, strict=True):
            if row.entity_id in record_ids and (not row.other_id or row.other_id in record_ids):
                part.rows.append(row)
                part.plain.append(plain)
                part.titled.append(titled)
        return part.seal()


@dataclass(frozen=True, slots=True)
class Found:
    """One match, as read back from the store for the caller."""

    kind: Kind
    id: str
    score: float
    entity: Entity | None = None
    claim: Claim | None = None
    memory: MemoryRecord | None = None
    line: int | None = None  # the best line of a note's content, from 1
    matched: tuple[str, ...] = ()  # for a partial match, the words of the query it has
    topics: tuple[str, ...] = ()  # topics the query names that the page is filed under
    named: bool = False  # the query says the page's name
    hits: tuple[str, ...] = ()  # the words that matched, as they are written there
    order: tuple[Any, ...] = ()


def _record_words(entity: Any) -> str:
    raw = entity.attributes_json
    return search_text(json.loads(raw)) if raw and '"record"' in raw else ""


_HITS_KEPT = 12


def page_lines(entity: Entity) -> list[str]:
    """What a page itself says, its summary first: then the lines of its record, if it holds one."""
    held = record_of(entity)
    return [entity.description, *(texts(held[1]) if held else ())]


def _shown_text(f: Found) -> str:
    if f.kind == "memory":
        return f.memory.content  # type: ignore[union-attr]
    return str(f.claim.object_value) if f.claim is not None else "\n".join(page_lines(f.entity))  # type: ignore[arg-type]


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _encode(lines: Iterable[str]) -> bytes:
    return "".join(f"{line}\n" for line in lines).encode("utf-8", "replace")


#: One short output line per matching line. Without it, a pattern such as "." would return every character.
_LINES_ONLY = ("--max-columns=1",)
#: One output line per match, for patterns built here from the query's words.
_EACH_MATCH = ("--only-matching",)


def _run(cmd: Sequence[str], text: bytes) -> tuple[int, bytes, bytes]:
    """(exit code, output, errors). ``subprocess.run`` would send the text 512 bytes at a time.

    That is tens of thousands of steps per search, during which no other request runs. One write from a
    thread of its own leaves the interpreter free.
    """
    late = threading.Event()

    def feed() -> None:
        try:
            with proc.stdin:  # type: ignore[union-attr]
                proc.stdin.write(text)  # type: ignore[union-attr]
        except OSError:
            pass  # it stopped reading: a bad pattern, or the time limit

    def stop() -> None:
        late.set()
        proc.kill()

    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        timer = threading.Timer(TIMEOUT_SECONDS, stop)
        feeder = threading.Thread(target=feed, daemon=True)
        timer.start()
        feeder.start()
        try:
            printed = proc.stdout.read()  # type: ignore[union-attr]
            errors = proc.stderr.read()  # type: ignore[union-attr]
            feeder.join()
        finally:
            timer.cancel()
    if late.is_set():
        raise ValidationError("That search took too long; use a more specific pattern")
    return proc.returncode, printed, errors


def _ripgrep(args: Sequence[str], text: bytes) -> list[tuple[int, str]]:
    """(line number from 1, what ripgrep printed) for every line of output."""
    exe = shutil.which("rg")
    if exe is None:
        raise ContextLakeError("Search needs ripgrep (rg) on the server", code="search_unavailable", status_code=503)
    if any("\0" in arg for arg in args):
        raise ValidationError("Search text cannot contain a NUL character")
    cmd = [exe, "--no-config", "--text", "--line-number", "--no-heading", "--color=never", *args, "-"]
    code, printed, errors = _run(cmd, text)
    if code not in (0, 1):
        detail = errors.decode("utf-8", "replace").strip().splitlines()
        raise ValidationError(f"The pattern is not valid: {detail[-1] if detail else 'unknown error'}")
    out = []
    for line in printed.decode("utf-8", "replace").splitlines():
        number, _, matched = line.partition(":")
        if number.isdigit():
            out.append((int(number), matched))
    return out


def _lines_with(query: str, match: Match, ignore_case: bool, text: bytes) -> dict[int, float]:
    """The lines that hold this exact text or pattern, each with a score of 1."""
    args = ["--fixed-strings"] if match == "exact" else []
    if ignore_case:
        args.append("--ignore-case")
    return {n: 1.0 for n, _ in _ripgrep([*_LINES_ONLY, *args, "-e", query], text)}


def _words_by_line(query: Query, text: bytes) -> dict[int, frozenset[str]]:
    """Line number to the query's words on that line."""
    credit: dict[str, frozenset[str]] = {}
    found: dict[int, frozenset[str]] = {}
    for n, matched in _ripgrep([*_EACH_MATCH, "--ignore-case", "-e", query.pattern], text):
        words = credit.get(matched)
        if words is None:
            words = credit[matched] = query.credit(matched.lower())
        have = found.get(n)
        found[n] = words if have is None else have if words <= have else have | words
    return found


def least(shares: Iterable[float]) -> float:
    """The smallest share of a query worth showing: half, or a third if nothing has half. Less says too little."""
    return HALF if max(shares, default=0.0) >= HALF else THIRD


def _worth_showing(found: list[Found], share: Callable[[Found], float]) -> list[Found]:
    """What is close enough to show, by the share of the query it covers."""
    floor = least(map(share, found))
    return [f for f in found if f.named or share(f) >= floor]


class TextSearch:
    """Searches pages, shared claims and the caller's own notes."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self._groups: dict[frozenset[int], _Group] = {}
        self._version: tuple[int, ...] | None = None
        self._lock = asyncio.Lock()

    async def _current_groups(self) -> dict[frozenset[int], _Group]:
        """The searchable text, rebuilt on the first search after a change."""
        async with self._lock:
            version = await self.store.search_version()
            if version != self._version:
                rows = await self.store.search_rows()
                self._groups = await asyncio.to_thread(self._build, *rows)
                # A write that landed while the text was being read makes the next search rebuild it.
                self._version = version if await self.store.search_version() == version else None
            return self._groups

    @staticmethod
    def _build(entities: list[Any], claims: list[Any], identifiers: dict[str, list[str]]) -> dict[frozenset[int], _Group]:
        groups: dict[frozenset[int], _Group] = defaultdict(_Group)
        by_id = {e.entity_id: e for e in entities}
        for e in entities:
            if e.acl_set_id is None:
                continue  # no access set means nobody may read it
            names = [e.display_name, e.canonical_key, *json.loads(e.aliases_json), *identifiers.get(e.entity_id, ()), e.description]
            exact = frozenset(n.lower() for n in names[:-1] if n)
            groups[frozenset({e.acl_set_id})].add(
                Row("page", e.entity_id, e.entity_id, names=exact), " · ".join(n for n in (*names, _record_words(e)) if n)
            )
        for c in claims:
            subject = by_id.get(c.subject_id)
            needed = {c.acl_set_id, subject.acl_set_id if subject is not None else None}
            value = c.object_value
            if c.object_entity_id:
                other = by_id.get(c.object_entity_id)
                needed.add(other.acl_set_id if other is not None else None)
                value = other.display_name if other is not None else value
            if subject is None or None in needed:
                continue
            groups[frozenset(needed)].add(
                Row("claim", c.claim_id, c.subject_id, c.scope_type, c.object_entity_id or ""), f"{predicate_label(c.predicate)}: {value}", subject.display_name
            )
        return {needed: group.seal() for needed, group in groups.items()}

    async def find(
        self,
        query: str,
        *,
        principal: Principal,
        match: Match = "words",
        ignore_case: bool = True,
        kinds: Sequence[Kind] = ("page", "claim", "memory"),
        layer: str | None = None,
        limit: int = 20,
        within: set[str] | None = None,
        topics: Sequence[Topic] | None = None,
    ) -> tuple[list[Found], bool]:
        """The best matches the caller may read, and whether there are more.

        ``topics`` are the caller's own, retired ones too, if already read. ``within`` keeps to these
        pages (by entity id), which leaves the caller's notes out.
        No total is given: it would have to be counted before the second access check.
        """
        query = query.strip()
        if not query:
            raise ValidationError("Search needs some text to look for")
        if len(query) > MAX_PATTERN or "\n" in query:
            raise ValidationError(f"Search text must be one line of at most {MAX_PATTERN} characters")
        words = await parse(self.store, principal, query, topics) if match == "words" else None
        if match == "words" and words is None:
            match = "exact"  # only stop words or punctuation

        found: list[Found] = []
        if "memory" in kinds and layer in (None, "user") and within is None:
            found += await self._find_notes(query, match, ignore_case, words, principal)
        if layer != "user" and ("page" in kinds or "claim" in kinds):

            def wanted(row: Row) -> bool:
                return row.kind in kinds and (layer is None or row.scope_type == layer) and (within is None or row.entity_id in within)

            if words is not None:
                found += await self.by_page(words, principal=principal, need=limit + 1, names=(query,), wanted=wanted, within=within)
            else:
                found += await self._find_lines(
                    principal, lambda text: _lines_with(query, match, ignore_case, text),
                    lambda row, score: score + (1.0 if query.lower() in row.names else 0.0), limit + 1, wanted,
                )
        if words is not None:
            found = _worth_showing(found, lambda f: f.score)
            found.sort(key=lambda f: f.order)
        else:
            found.sort(key=lambda f: (-f.score, ORDER[f.kind], f.id))
        shown = await asyncio.to_thread(self._with_hits, found[:limit], query, match, ignore_case, words)
        return shown, len(found) > limit

    @staticmethod
    def _with_hits(found: list[Found], query: str, match: Match, ignore_case: bool, words: Query | None) -> list[Found]:
        """Each match with the words that matched, looked for in the text the store has just returned to the caller.

        ripgrep does the looking, so a caller's pattern runs here in linear time too.
        """
        if not found:
            return found
        lines = [_one_line(_shown_text(f)) for f in found]
        hits: dict[int, dict[str, None]] = defaultdict(dict)
        if words is not None:
            for n, hit in _ripgrep([*_EACH_MATCH, "--ignore-case", "-e", words.pattern], _encode(lines)):
                if len(hits[n]) < _HITS_KEPT:
                    hits[n][hit] = None
        else:
            args = ["--column", *(["--fixed-strings"] if match == "exact" else []), *(["--ignore-case"] if ignore_case else [])]
            for n, said in _ripgrep([*_LINES_ONLY, *args, "-e", query], _encode(lines)):
                at = int(said.partition(":")[0]) - 1  # in bytes, where the first match starts
                start = lines[n - 1].encode("utf-8", "replace")[at:].decode("utf-8", "ignore")[:40]
                if start.strip():
                    hits[n][start] = None
        return [replace(f, hits=tuple(hits[n])) if n in hits else f for n, f in enumerate(found, 1)]

    async def lookup(
        self, query: str, *, words: Query | None, principal: Principal, limit: int, within: set[str] | None = None
    ) -> list[Found]:
        """For a search box: names first, matched anywhere in a word because people are still typing.

        A match for the whole query scores 2 or more, and one for part of it scores the part, under 1.
        """
        query = _one_line(query)[:MAX_PATTERN]
        if not query:
            return []
        name = query.lower()

        def rank(row: Row, score: float) -> float:
            if name in row.names:
                return 10.0
            return 6.0 if any(name in n for n in row.names) else 4.0 * score

        def wanted(row: Row) -> bool:
            return within is None or row.entity_id in within

        found = (await self._find_lines(principal, lambda text: _lines_with(query, "exact", True, text), rank, limit, wanted))[:limit]
        # Several words may sit apart on a page. A name such as a_b_c is one word.
        apart: list[Found] = []
        if words is not None and len(found) < limit and (len(words.weights) > 1 or words.topics):
            apart = await self.by_page(words, principal=principal, need=limit, wanted=wanted, within=within)
        # Scores fall a little down the list, so that sorting them with other kinds of result keeps its order
        ordered = [replace(f, score=(f.score if f.matched else 2.4) - n / 10_000) for n, f in enumerate(apart)]
        seen = {f.id for f in found}
        found += [f for f in ordered if f.id not in seen and not f.matched]
        if len(found) < limit:
            # The shared text leaves out where a claim came from, because evidence can have its own access groups.
            seen = {f.id for f in found}
            claims = await self.store.claims_mentioning(query, principal=principal, limit=limit)
            pages = await self.store.get_entities(sorted({c.subject_id for c in claims}), principal=principal)
            found += [Found("claim", c.claim_id, 2.0, entity=pages[c.subject_id], claim=c)
                      for c in claims if c.claim_id not in seen and c.subject_id in pages and (within is None or c.subject_id in within)]
            seen = {f.id for f in found}
            found += [f for f in ordered if f.matched and f.id not in seen]
        return found[:limit]

    async def by_page(
        self,
        query: Query,
        *,
        principal: Principal,
        need: int,
        names: Sequence[str] = (),
        wanted: Callable[[Row], bool] = lambda row: True,
        within: set[str] | None = None,
    ) -> list[Found]:
        """Word search by page: the words may be in different statements, or name a topic the page is filed under.

        Pages with every word come first, then pages the query names ("Alpha Credit payment terms" names Alpha Credit),
        then those with the most words. Each brings the statements that hold the words.
        """
        groups = await self._readable_groups(principal)
        if not groups:
            return []
        hits = await asyncio.to_thread(_words_by_line, query, b"".join(g.titled_bytes for g in groups))
        ends = list(accumulate(len(g.rows) for g in groups))
        filed: dict[str, frozenset[str]] = defaultdict(frozenset)
        filed_under: dict[str, tuple[str, ...]] = defaultdict(tuple)
        for t in query.topics:
            for page in t.pages:
                filed[page] |= t.words
                filed_under[page] += (t.topic.pref_label,)
        lines: dict[str, list[tuple[frozenset[str], Row]]] = defaultdict(list)
        on_page: dict[str, frozenset[str]] = dict(filed)
        for n, words in hits.items():
            g = bisect_right(ends, n - 1)
            row = groups[g].rows[n - 1 - (ends[g - 1] if g else 0)]
            if within is None or row.entity_id in within:
                lines[row.entity_id].append((words, row))
                have = on_page.get(row.entity_id, frozenset())
                if not words <= have:
                    on_page[row.entity_id] = have | words
        worth: dict[frozenset[str], float] = {}

        def share_of(words: frozenset[str]) -> float:
            if words not in worth:
                worth[words] = query.share(words)
            return worth[words]

        named = {row.entity_id for found in lines.values() for _, row in found if row.kind == "page" and query.names(row.names)}

        def tier(page: str, share: float) -> float:
            """Where it is listed: by share, except that a page the query names comes right after those with every word."""
            return _NAMED if page in named and share < _NAMED else share

        by_share: dict[float, list[str]] = defaultdict(list)
        for page, words in on_page.items():
            if within is None or page in within:
                by_share[tier(page, share_of(words))].append(page)
        floor = least(share_of(words) for page, words in on_page.items() if within is None or page in within)
        exact = {n.lower() for n in names}

        def place(page: str) -> tuple[bool, float, bool, str]:
            """Among pages with the same words: the exact name, then words close together, then words in the title."""
            also, title = filed.get(page, frozenset()), next((row for _, row in lines[page] if row.kind == "page"), None)
            closest = max((share_of(own | also) for own, _ in lines[page]), default=share_of(also))
            return title is None or exact.isdisjoint(title.names), -closest, title is None, page

        def rows_of(page: str) -> tuple[Row | None, list[Row], list[tuple[frozenset[str], Row]]]:
            """The page if it should be listed itself, the statements to list, and the lines that together hold its words."""
            words, title = on_page[page], next((m for m in lines[page] if m[1].kind == "page"), None)
            here = sorted(lines[page], key=lambda m: (-share_of(m[0]), m[1].kind != "page", m[1].id))
            left, proof = words - filed.get(page, frozenset()), []
            for own, row in here:
                if own & left:
                    proof.append((own, row))
                    left -= own
            # The page itself, if its own text or topics match, or if only the page as a whole holds the words
            itself = title[1] if title else Row("page", page, page) if page in filed or here[0][0] != words else None
            # A statement about something else, on a page whose title matches, is not a match
            claims = [row for own, row in here if row.kind == "claim" and wanted(row) and (own == words or title is None or own - title[0])]
            return itself if itself and wanted(itself) else None, claims, proof

        out: list[Found] = []
        for page_share in sorted(by_share, reverse=True):
            if page_share < floor or len(out) >= need:
                break
            places = sorted(map(place, by_share[page_share]))
            rows: dict[str, tuple[Row | None, list[Row], list[tuple[frozenset[str], Row]]]] = {}

            def listing() -> Iterator[tuple[tuple[Any, ...], Row]]:
                """Each page with its three best statements, then the next three from each: a long page cannot fill the list."""
                part, more = 0, True
                while more:
                    more = False
                    for at in places:
                        page = at[-1]
                        if page not in rows:
                            rows[page] = rows_of(page)
                        itself, claims, _ = rows[page]
                        if itself and part == 0:
                            yield (part, at, 0), itself
                        for n, row in enumerate(claims[part * 3 : part * 3 + 3], 1):
                            yield (part, at, n), row
                        more = more or len(claims) > part * 3 + 3
                    part += 1

            queue = listing()
            while len(out) < need and (batch := list(islice(queue, _READ_BATCH))):
                asked = {row.id: row for _, row in batch} | {row.id: row for _, r in batch for _, row in rows[r.entity_id][2]}
                read = {f.id: f for f in await self._read_back([(0.0, row) for row in asked.values()], principal)}
                for (part, at, n), row in batch:
                    if (f := read.get(row.id)) is None:
                        continue
                    # Only words the store has just confirmed count, so a statement it holds back cannot raise a page
                    sure = filed.get(row.entity_id, frozenset()).union(*(own for own, p in rows[row.entity_id][2] if p.id in read))
                    share = share_of(sure)
                    if tier(row.entity_id, share) >= floor:
                        out.append(replace(f, score=share, named=row.entity_id in named, matched=query.matched(sure), topics=filed_under[row.entity_id],
                                           order=(at[0], -tier(row.entity_id, share), part, *at[1:], n)))
        out.sort(key=lambda f: f.order)
        return out

    async def _find_notes(
        self, query: str, match: Match, ignore_case: bool, words: Query | None, principal: Principal
    ) -> list[Found]:
        notes = await self.store.list_memories(principal=principal)  # the caller's own, or none on a shared surface
        if not notes:
            return []
        whole = [_one_line(f"{n.key} {n.description} {n.content}") for n in notes]
        by_line = [(note, None, text) for note in notes for text in (note.key, note.description)]
        by_line += [(note, i, text) for note in notes for i, text in enumerate(note.content.split("\n"), 1)]
        single = _encode(_one_line(text) for _, _, text in by_line)
        if words is None:
            scores = await asyncio.to_thread(_lines_with, query, match, ignore_case, single)
            best: dict[str, Found] = {}
            for n in sorted(scores, key=lambda n: (by_line[n - 1][1] is None, n)):
                note, line, _ = by_line[n - 1]
                best.setdefault(note.memory_id, Found("memory", note.memory_id, scores[n], memory=note, line=line))
            return list(best.values())
        # Word search takes a note as a whole, then points at the line that shares most with the query.
        out = []
        for n, have in (await asyncio.to_thread(_words_by_line, words, _encode(whole))).items():
            note = notes[n - 1]
            shared = [words.share(words.words_in(text)) for text in note.content.split("\n")]
            line = shared.index(max(shared)) + 1 if max(shared) else None
            share = words.share(have)
            out.append(Found("memory", note.memory_id, share, memory=note, line=line, matched=words.matched(have),
                             order=(True, -share, 0, -share, True, note.memory_id, 0)))
        return out

    async def _readable_groups(self, principal: Principal) -> list[_Group]:
        """The text this caller holds every access set for, and for a topic's viewer the records filed there."""
        readable, by_topic = await self.store.readable_acl_sets(principal)
        current = await self._current_groups()
        groups = [g for needed, g in current.items() if needed <= readable]
        if by_topic:
            groups += [
                g.only(principal.viewer_record_ids)
                for needed, g in current.items()
                if needed <= readable | by_topic and not needed <= readable
            ]
        return groups

    async def _find_lines(
        self,
        principal: Principal,
        scores_of: Callable[[bytes], dict[int, float]],
        rank: Callable[[Row, float], float],
        need: int,
        wanted: Callable[[Row], bool] = lambda row: True,
    ) -> list[Found]:
        """The best ``need`` matches."""
        groups = await self._readable_groups(principal)
        if not groups:
            return []
        scores = await asyncio.to_thread(scores_of, b"".join(g.plain_bytes for g in groups))
        ends = list(accumulate(len(g.rows) for g in groups))

        ranked: list[tuple[float, Row]] = []
        for n, score in scores.items():
            g = bisect_right(ends, n - 1)
            row = groups[g].rows[n - 1 - (ends[g - 1] if g else 0)]
            if wanted(row):
                ranked.append((rank(row, score), row))
        ranked.sort(key=lambda r: (-r[0], r[1].kind != "page", r[1].id))

        out: list[Found] = []
        for n in range(0, len(ranked), _READ_BATCH):
            out += await self._read_back(ranked[n : n + _READ_BATCH], principal)
            if len(out) >= need:
                break
        return out

    async def _read_back(self, ranked: list[tuple[float, Row]], principal: Principal) -> list[Found]:
        """The second access check: read each match as the caller and drop what the store refuses."""
        claims = await self.store.get_claims([r.id for _, r in ranked if r.kind == "claim"], principal=principal)
        ids = {r.entity_id for _, r in ranked} | {c.object_entity_id for c in claims.values() if c.object_entity_id}
        entities = await self.store.get_entities(sorted(ids), principal=principal)
        out: list[Found] = []
        for score, row in ranked:
            entity = entities.get(row.entity_id)
            if entity is None:
                continue
            if row.kind == "page":
                out.append(Found("page", entity.entity_id, score, entity=entity))
                continue
            claim = claims.get(row.id)
            if claim is None or (claim.object_entity_id and claim.object_entity_id not in entities):
                continue
            out.append(Found("claim", claim.claim_id, score, entity=entity, claim=claim))
        return out
