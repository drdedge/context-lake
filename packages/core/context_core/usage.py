"""What gets read and what searches lead to, so stewards know what to look after, what to fix and what to retire (ADR-019).

Only daily totals are kept, by team. Who read a page is held in memory for as long as it takes to count it, and never
saved. Four rules decide what is kept and who sees it:

- **Counts, never content.** The words of a search are not kept: they can name a deal or a person.
- **A group is at least three people besides stewards.** Smaller ones are added to the unit above, and if that does not make three, or
  beyond the public side, they are not counted at all.
- **Subjects come from a list.** A public-side search is also counted under the topics of the organisation file that it
  names, as people by week and for the whole firm. Those names are open to everyone; whatever else was typed is dropped.
- **Activity beyond the public side stays in its team.** Only that team's stewards see it. A page opened often by a
  deal team would otherwise tell someone else that there is a deal.
"""

from __future__ import annotations

import asyncio
import logging
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from cachetools import TTLCache

from context_core.access import is_firm_steward
from context_core.compression import utc_now
from context_core.exceptions import AuthorizationError
from context_core.models import Principal, WallSide
from context_core.org import FIRM_UNIT_ID, OrgDirectory
from context_core.policy import wall_allows
from context_core.ports import UsagePort

log = logging.getLogger(__name__)

Via = Literal["people", "assistants"]
PageRow = tuple[str, str, str, str, str]  # day, page, unit, side, via
Access = tuple[str, frozenset[str]]  # a page's side and the groups that may read it
SearchRow = tuple[str, str, str, str, str]  # day, unit, side, via, outcome

MIN_PEOPLE = 3
KEEP_DAYS = 180
SAVE_EVERY = timedelta(seconds=60)
#: The same person opening a page again within this time is still the same reading.
SAME_READING = timedelta(minutes=30)
#: How long after a search opening one of its results counts as having found it.
OPEN_FOR = timedelta(minutes=10)
#: The search box searches as someone types. Until this long after, a longer or shorter version replaces the last.
STILL_TYPING = timedelta(seconds=30)
#: A day is shown once the last searches of the evening are over and saved.
DAY_SETTLES = timedelta(minutes=15)
#: Results below this place are not counted as having been seen.
SEEN_RESULTS = 10
MAX_QUERY = 300  # characters held to recognise the same search again
#: Saves that may fail in a row before what they hold is let go, so that a lasting fault cannot fill the memory.
MAX_FAILED_SAVES = 60

TopicRow = tuple[str, str, str]  # week (its Monday), topic, outcome
#: A topic's week is shown only when at least this many people searched for it.
MIN_ASKING = 5
MAX_TOPICS = 3  # counted for one search


@dataclass
class _Search:
    at: datetime
    user_id: str
    unit: str
    side: str
    steward: bool
    via: Via
    query: str  # in memory only, until the search is counted
    seen: tuple[str, ...]  # pages among the first results
    results: frozenset[str]  # everything it found: pages, topics and guides
    outcome: str  # nothing | partial | unopened | opened


class _Units:
    """Which unit someone's activity is counted under."""

    def __init__(self, org: OrgDirectory | None) -> None:
        self._org = org
        self._at: Counter[tuple[str, str]] = Counter()  # (home, side) -> people
        self._answers: dict[tuple[tuple[str, ...], WallSide], str | None] = {}
        #: who may read, by (the unit and side counted under, group); the public side counts as one place
        self._readers: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        self._label: dict[str, str | None] = {}  # home on the public side -> the unit it is counted under
        if org is None:
            return
        # Stewards see the counts and their own visits are left out of them, so they do not help to hide anyone else
        stewards = {org._email_for(p) for u in org.units.values() for p in u.stewards}
        people = [
            org.decorate(Principal(user_id=email, display_name=email, email=email)) for email in org.identities if email not in stewards
        ]
        for person in people:
            self._at[self._home(person.unit_ids), person.wall_side.value] += 1
        # Narrowest first. What counts is how many people end up under a name, not how many the unit has: if two of
        # its teams are named, "Elsewhere in" the unit could be one person.
        under = Counter({u: self._at[u, WallSide.public_side.value] for u in (*org.units, FIRM_UNIT_ID)})
        for unit in sorted(under, key=lambda u: -len(self._up(u))):
            if under[unit] >= MIN_PEOPLE:
                self._label[unit] = unit
            elif unit != FIRM_UNIT_ID:
                under[self._up(unit)[1]] += under[unit]
        for person in people:
            if (at := self.counted_under(person)) is not None:
                for group in person.groups:
                    self._readers[self._place(at, person.wall_side.value)][group].add(person.user_id)

    def _up(self, unit: str) -> list[str]:
        """The unit and everything above it, ending with the firm."""
        out = [unit]
        while self._org is not None and unit in self._org.units and (parent := self._org.units[unit].parent):
            out.append(unit := parent)
        return out if out[-1] == FIRM_UNIT_ID else [*out, FIRM_UNIT_ID]

    def together(self, units: Iterable[str]) -> str:
        """The narrowest unit that holds all of these."""
        chains = [self._up(u) for u in units]
        return next(u for u in chains[0] if all(u in c for c in chains))

    def _home(self, chain: Iterable[str]) -> str:
        """Someone's team, or for someone in several, the narrowest unit that holds them all."""
        units = [u for u in chain if self._org is not None and u in self._org.units]
        for kind in ("team", "bu"):
            if found := [u for u in units if self._org is not None and self._org.units[u].kind == kind]:
                return self.together(found)
        return FIRM_UNIT_ID

    def counted_under(self, principal: Principal) -> str | None:
        """The unit to count this person's activity under, or None if it is not counted."""
        key = (principal.unit_ids, principal.wall_side)
        if key not in self._answers:
            self._answers[key] = self._counted_under(*key)
        return self._answers[key]

    def is_group(self, unit: str, side: str) -> bool:
        """Whether this is a team with enough people on one side beyond the public one to be counted there."""
        is_team = self._org is not None and unit in self._org.units and self._org.units[unit].kind == "team"
        return is_team and self._at[unit, side] >= MIN_PEOPLE

    def countable(self, access: Access, unit: str, side: str) -> bool:
        """Whether at least three people counted here may read a page. If only one of them can, its count is about them."""
        page_side, groups = access
        by_group = self._readers.get(self._place(unit, side), {})
        return wall_allows(side, page_side) and len(set().union(*(by_group.get(g, ()) for g in groups))) >= MIN_PEOPLE

    @staticmethod
    def _place(unit: str, side: str) -> tuple[str, str]:
        return ("" if side == WallSide.public_side.value else unit), side

    def is_under(self, unit: str, units: frozenset[str]) -> bool:
        """Whether this is one of these units, or below one."""
        return not units.isdisjoint(self._up(unit))

    def _counted_under(self, chain: tuple[str, ...], wall: WallSide) -> str | None:
        home = self._home(chain)
        if wall is not WallSide.public_side:
            # Named exactly, never added to a wider unit: people outside the team must not learn of it
            return home if self.is_group(home, wall.value) else None
        return next((u for u in self._up(home) if u in self._label), None)


class Usage:
    """Counts reads and searches in memory and saves the totals about once a minute, so it never slows a read."""

    def __init__(
        self,
        store: UsagePort | None,
        *,
        org: OrgDirectory | None = None,
        topics_in: Callable[[str], list[str]] = lambda _: [],
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._store = store
        self._org = org
        self._units = _Units(org)
        self._topics_in = topics_in  # ids of the firm's topics that a search names
        self._clock = clock
        self._pages: dict[PageRow, list[int]] = defaultdict(lambda: [0, 0])  # reads, times seen in results
        self._searches: Counter[SearchRow] = Counter()
        self._topics: Counter[TopicRow] = Counter()
        self._asked: dict[str, set[tuple[str, str]]] = {}  # week -> who has been counted for which topic; never saved
        self._read_lately: TTLCache[tuple[str, str], bool] = TTLCache(50_000, SAME_READING.total_seconds(), timer=lambda: clock().timestamp())
        self._open: dict[str, deque[_Search]] = {}
        self._failed = 0
        self._cleared: str | None = None
        self._saving: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._writing: set[asyncio.Task[None]] = set()

    # -- recording: called while answering a request, so nothing here waits, and no fault here reaches the reader --

    def read(self, principal: Principal, page: str, via: Via) -> None:
        """Someone opened a page."""
        self._try(self._read, principal, page, via)

    def opened(self, principal: Principal, key: str) -> None:
        """Someone opened ``topic:<slug>`` or ``guide:<id>``. It is not counted, but the search that led there found something."""
        self._try(self._opened, principal, key)

    def searched(self, principal: Principal, query: str, results: Iterable[tuple[str, bool]], via: Via) -> None:
        """Someone searched. ``results`` are (key, whether it matched every word), best first: a page's key,
        ``topic:<slug>`` or ``guide:<id>``. Leave out the person's own notes: they are not in the shared wiki. Pass a
        generator, so that a fault in building it is caught here too.
        """
        self._try(self._searched, principal, query, results, via)

    @staticmethod
    def _try(count: Callable[..., Any], *what: Any) -> None:
        try:
            count(*what)
        except Exception as exc:
            log.warning("Something read or searched for was not counted (%s)", type(exc).__name__)

    def _read(self, principal: Principal, page: str, via: Via) -> None:
        if (unit := self._opened(principal, page)) is None:
            return
        if (principal.user_id, page) not in self._read_lately:
            self._pages[self._day(), page, unit, principal.wall_side.value, via][0] += 1
            self._read_lately[principal.user_id, page] = True

    def _searched(self, principal: Principal, query: str, results: Iterable[tuple[str, bool]], via: Via) -> None:
        unit = self._counted(principal)
        query = " ".join(query.split())[:MAX_QUERY].lower()
        if unit is None or not query:
            return
        found = list(results)
        now = self._clock()
        mine = self._open.setdefault(principal.user_id, deque())
        while mine and now - mine[0].at >= OPEN_FOR:
            self._count(mine.popleft())
        if any(s.via == via and s.query == query and s.outcome == "opened" for s in mine):
            return  # looked again for something they had found
        for old in list(mine):
            typing = via == "people" and now - old.at < STILL_TYPING and (old.query.startswith(query) or query.startswith(old.query))
            if old.via == via and (old.query == query or (typing and old.outcome != "opened")):
                mine.remove(old)
        mine.append(_Search(
            now, principal.user_id, unit, principal.wall_side.value, bool(steward_units(principal)), via, query,
            tuple(dict.fromkeys(k for k, _ in found[:SEEN_RESULTS] if not k.startswith(("topic:", "guide:")))),
            frozenset(k for k, _ in found),
            "nothing" if not found else "unopened" if any(whole for _, whole in found) else "partial",
        ))
        while len(mine) > 20:
            self._count(mine.popleft())
        self._save_soon()

    def _counted(self, principal: Principal) -> str | None:
        """A hosted agent reads everything it looks after, which would say nothing about what people need."""
        return None if self._store is None or principal.revoked or principal.agent_id is not None else self._units.counted_under(principal)

    def _opened(self, principal: Principal, key: str) -> str | None:
        unit = self._counted(principal)
        if unit is None:
            return None
        now = self._clock()
        for search in reversed(self._open.get(principal.user_id, ())):
            if key in search.results and now - search.at < OPEN_FOR:
                search.outcome = "opened"
                break
        self._save_soon()
        return unit

    def _day(self, at: datetime | None = None) -> str:
        return (at or self._clock()).date().isoformat()

    def _week(self, at: datetime) -> str:
        return self._day(at - timedelta(days=at.weekday()))

    # -- counting a search once it is over ------------------------------------------------------------

    def _count(self, s: _Search) -> None:
        day = self._day(s.at)
        for page in s.seen:
            self._pages[day, page, s.unit, s.side, s.via][1] += 1
        self._searches[day, s.unit, s.side, s.via, s.outcome] += 1
        # Stewards see these counts, so their own searches must not help a topic reach the number that is shown
        if s.side != WallSide.public_side.value or s.steward:
            return
        # Once a week for each person and topic, so that five is five people and not one who asked five times
        week = self._week(s.at)
        if week not in self._asked:
            self._asked = {w: who for w, who in self._asked.items() if w >= self._week(s.at - timedelta(days=7))} | {week: set()}
        for topic in self._topics_in(s.query)[:MAX_TOPICS]:
            if (s.user_id, topic) not in self._asked[week]:
                self._asked[week].add((s.user_id, topic))
                self._topics[week, topic, s.outcome] += 1

    def _finish(self, everything: bool = False) -> None:
        now = self._clock()
        for user_id, searches in list(self._open.items()):
            while searches and (everything or now - searches[0].at >= OPEN_FOR):
                self._count(searches.popleft())
            if not searches:
                del self._open[user_id]

    # -- saving ---------------------------------------------------------------------------------------

    def _save_soon(self) -> None:
        if self._saving is None or self._saving.done():
            self._saving = asyncio.get_running_loop().create_task(self._save_until_done())

    async def _save_until_done(self) -> None:
        """Runs while anything is unsaved, so a quiet evening leaves nothing waiting and no search in memory."""
        while self._pages or self._searches or self._topics or self._open:
            await asyncio.sleep(SAVE_EVERY.total_seconds())
            await self.save()

    async def save(self, *, everything: bool = False) -> None:
        """Add what was counted to the database. On an error the counts are kept for the next time.

        A request that saves on its way to the report can be cancelled. The save then goes on without it: half way,
        nobody could tell whether the counts were written or have to be kept.
        """
        task = asyncio.create_task(self._save(everything))
        self._writing.add(task)
        task.add_done_callback(self._writing.discard)
        await asyncio.shield(task)

    async def _save(self, everything: bool) -> None:
        if self._store is None:
            return
        async with self._lock:
            self._try(self._finish, everything)
            pages, self._pages = self._pages, defaultdict(lambda: [0, 0])
            searches, self._searches = self._searches, Counter()
            topics, self._topics = self._topics, Counter()
            open_week = self._week(self._clock() - DAY_SETTLES)  # a week that is on show does not change any more
            topics = Counter({k: n for k, n in topics.items() if k[0] >= open_week})
            day = self._day()
            try:
                if pages or searches or topics:
                    # Checked here and not only in the report, or sharing a page more widely later would uncover old reads
                    access = await self._store.page_access({k[1] for k in pages})
                    kept = {k: (r, s) for k, (r, s) in pages.items() if k[1] in access and self._units.countable(access[k[1]], k[2], k[3])}
                    await self._store.add_usage(kept, dict(searches), dict(topics))
                self._failed = 0
            except Exception as exc:
                self._failed += 1
                if self._failed >= MAX_FAILED_SAVES:
                    self._failed = 0
                    log.error("Usage counts could not be saved %d times in a row and were let go (%s)", MAX_FAILED_SAVES, type(exc).__name__)
                    return
                for key, (reads, seen) in pages.items():
                    self._pages[key][0] += reads
                    self._pages[key][1] += seen
                self._searches.update(searches)
                self._topics.update(topics)
                log.warning("Usage counts were not saved and will be tried again (%s)", type(exc).__name__)
                return
            if self._cleared != day:
                try:
                    await self._store.clear_usage(self._day(self._clock() - timedelta(days=KEEP_DAYS)))
                    self._cleared = day
                except Exception as exc:
                    log.warning("Old usage counts were not removed (%s)", type(exc).__name__)

    async def close(self) -> None:
        if self._saving is not None:
            async with self._lock:  # not in the middle of a save
                self._saving.cancel()
            await asyncio.gather(self._saving, return_exceptions=True)
        await self.save(everything=True)

    # -- reading back ---------------------------------------------------------------------------------

    async def rows_for(self, principal: Principal, days: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """(page rows, search rows) this steward may see: whole days only, up to yesterday. Watching today's numbers
        move would show who is reading what.
        """
        units = steward_units(principal)
        if not units:
            raise AuthorizationError("Only stewards can see how the wiki is used")
        if self._store is None:
            return [], []
        await self.save()

        def may_see(row: dict[str, Any]) -> bool:
            return row["wall_side"] == WallSide.public_side.value or (
                wall_allows(principal.wall_side, row["wall_side"]) and row["unit_id"] in units)

        end = self._clock() - DAY_SETTLES
        span = self._day(end - timedelta(days=days)), self._day(end)
        pages, searches = await self._store.page_usage(*span), await self._store.search_usage(*span)
        return [r for r in pages if may_see(r)], [r for r in searches if may_see(r)]

    async def reads_of_pages(self, unit: str, side: str, days: int = 90) -> Counter[str]:
        """How often each page was read, for putting a unit's own upkeep in order. Never shown to anyone."""
        out: Counter[str] = Counter()
        if self._store is None:
            return out
        for r in await self._store.page_usage(self._day(self._clock() - timedelta(days=days)), self._day()):
            if r["wall_side"] == side and (side == WallSide.public_side.value or r["unit_id"] == unit):
                out[r["page"]] += r["reads"]
        return out

    async def topics_for(self, principal: Principal, days: int) -> list[dict[str, Any]]:
        """How many people searched for each topic, for the whole firm, adding up only weeks that are over and had enough.

        Whole weeks, always the same ones: a window that moved each day would give single days away.
        """
        if self._store is None or not steward_units(principal):
            return []
        now = self._clock() - DAY_SETTLES
        weeks: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
        for r in await self._store.topic_usage(self._day(now - timedelta(days=days)), self._week(now)):
            weeks[r["topic_id"], r["week"]]["short" if r["outcome"] in ("nothing", "partial") else "found"] += r["people"]
        out: dict[str, Counter[str]] = defaultdict(Counter)
        for (topic, _), n in weeks.items():
            if n.total() >= MIN_ASKING:
                out[topic]["people"] += n.total()
                # Not when only a few did find something: taking one number from the other would say so
                out[topic]["missed"] += n["short"] if n["short"] >= MIN_ASKING and not 0 < n["found"] < MIN_ASKING else 0
        nodes = self._org.hierarchies.nodes if self._org is not None and self._org.hierarchies else {}
        rows = [{"id": t, "title": nodes[t].label, "people": n["people"], "missed": n["missed"]} for t, n in out.items() if t in nodes]
        return sorted(rows, key=lambda r: (-r["missed"], -r["people"], r["title"]))

    def countable(self, access: Access, unit: str, side: str) -> bool:
        return self._units.countable(access, unit, side)

    def judges(self, principal: Principal, access: Access) -> bool:
        """Whether this steward would see it if people read this page. If not, no reads says nothing."""
        return self.countable(access, FIRM_UNIT_ID, WallSide.public_side.value) or any(
            wall_allows(principal.wall_side, side) and self.countable(access, unit, side.value)
            for side in WallSide if side is not WallSide.public_side for unit in steward_units(principal))

    def unit_name(self, principal: Principal, unit_id: str) -> str:
        """How to name the unit that activity is counted under. Wider units hold what no single team can be named for.
        A team can be named after a project, so stewards read only the names of the units they look after.
        """
        if not self._units.is_under(unit_id, steward_units(principal)):
            return "Other teams"
        unit = self._org.units.get(unit_id) if self._org is not None else None
        if unit is None:
            return "Elsewhere in the firm" if unit_id == FIRM_UNIT_ID else "A former team"
        return unit.name if unit.kind == "team" else "Elsewhere in the firm" if unit.kind == "firm" else f"Elsewhere in {unit.name}"


def steward_units(principal: Principal) -> frozenset[str]:
    if principal.viewer_only or principal.revoked:
        return frozenset()
    return principal.steward_unit_ids | (frozenset({FIRM_UNIT_ID}) if is_firm_steward(principal) else frozenset())
