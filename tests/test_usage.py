"""What usage counts keep, and who may see them (ADR-019)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from context_api.bootstrap import _topics_in
from context_core.exceptions import AuthorizationError
from context_core.models import Claim, ClaimACL, Entity, Principal, Topic, TopicAttachment, WallSide
from context_core.org import OrgDirectory
from context_core.usage import KEEP_DAYS, MAX_FAILED_SAVES, Usage
from context_core.usage_report import usage_report
from context_mcp.curation_tools import tool_find_data
from context_storage import open_sqlite
from test_auth_modes import portal, running_app
from test_mcp_curation import Mcp

# Besides stewards: Loans (4 public, 3 private), Rates (3 public) and Tiny (1 public) in one business unit; Deals (3 private,
# 1 above) in another
LOANS = [f"loans{i}@x.example" for i in range(5)]
LOANS_PRIVATE = [f"lp{i}@x.example" for i in range(4)]
RATES = [f"rates{i}@x.example" for i in range(4)]
DEALS = [f"deals{i}@x.example" for i in range(4)]
ORG = {
    "firm": {"id": "firm", "name": "X", "stewards": ["boss@x.example", "chief@x.example"]},
    "units": [
        {"id": "bu-credit", "kind": "bu", "parent": "firm", "name": "Credit", "stewards": ["head@x.example"]},
        {"id": "bu-markets", "kind": "bu", "parent": "firm", "name": "Markets"},
        {"id": "loans", "kind": "team", "parent": "bu-credit", "name": "Loans", "stewards": [LOANS[0], LOANS_PRIVATE[0]], "members": LOANS + LOANS_PRIVATE},
        {"id": "rates", "kind": "team", "parent": "bu-credit", "name": "Rates", "stewards": [RATES[0]], "members": RATES},
        {"id": "tiny", "kind": "team", "parent": "bu-credit", "name": "Tiny", "members": ["tim@x.example"]},
        {"id": "deals", "kind": "team", "parent": "bu-markets", "name": "Deals", "stewards": [DEALS[0]], "members": [*DEALS, "over@x.example"]},
    ],
    "identities": [
        *({"email": e, "wall_side": "public_side"} for e in (*LOANS, *RATES, "tim@x.example", "head@x.example", "boss@x.example")),
        *({"email": e, "wall_side": "private_side"} for e in (*LOANS_PRIVATE, *DEALS)),
        {"email": "over@x.example", "wall_side": "above_the_wall"},
        {"email": "chief@x.example", "wall_side": "above_the_wall", "groups": ["compliance-oversight"]},
    ],
}
org = OrgDirectory.from_dict(ORG)


def who(email: str) -> Principal:
    return org.decorate(Principal(user_id=email, display_name=email, email=email))


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def on(self, **by: float) -> None:
        self.now += timedelta(**by)


@pytest.fixture
async def lake(tmp_path: Path) -> Any:
    storage = open_sqlite(tmp_path / "lake.sqlite3")
    await storage.store.initialize()
    for key in ("fund:a", "fund:b", "fund:c", "fund:d", "issuer:target", "issuer:other"):
        await _page(storage.store, key, write="nobody")
    clock = Clock()

    def usage() -> Usage:
        return Usage(storage.usage, org=org, clock=clock)

    yield SimpleNamespace(storage=storage, clock=clock, usage=usage(), again=usage, db=tmp_path / "lake.sqlite3")
    await storage.store.close()
    storage.ledger.close()


async def seen_by(lake: Any, email: str, days: int = 30) -> tuple[dict[tuple[str, str], int], dict[str, int]]:
    """({(page, unit): reads}, {unit: searches}) as this steward sees them the next day."""
    lake.clock.on(days=1)
    await lake.usage.save()
    pages, searches = await lake.usage.rows_for(who(email), days)
    reads: Counter[tuple[str, str]] = Counter()
    found: Counter[str] = Counter()
    for r in pages:
        reads[r["page"], r["unit_id"]] += r["reads"]
    for r in searches:
        found[r["unit_id"]] += r["searches"]
    return dict(reads), dict(found)


ALL = ("", "9999")


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


async def test_reads_are_counted_by_team_and_nobody_is_named(lake: Any) -> None:
    for person in LOANS[:2]:
        lake.usage.read(who(person), "fund:a", "people")
        lake.usage.read(who(person), "fund:a", "assistants")  # the same reading
    lake.clock.on(minutes=31)
    lake.usage.read(who(LOANS[0]), "fund:a", "assistants")
    reads, _ = await seen_by(lake, "boss@x.example")
    assert reads == {("fund:a", "loans"): 3}
    con = sqlite3.connect(lake.db)
    try:
        kept = str([con.execute(f"SELECT * FROM {t}").fetchall() for t in ("usage_pages", "usage_searches", "usage_topics")])
    finally:
        con.close()
    assert "fund:a" in kept and "@" not in kept


def with_people(home: str, *emails: str) -> OrgDirectory:
    """The same firm with more public-side people in one unit."""
    units = [u | ({"members": [*u.get("members", []), *emails]} if u["id"] == home else {}) for u in ORG["units"]]
    return OrgDirectory.from_dict(ORG | {"units": units, "identities": [*ORG["identities"], *({"email": e, "wall_side": "public_side"} for e in emails)]})


async def test_a_group_under_three_is_never_shown_under_any_name(lake: Any) -> None:
    """Tim's team is one person. Loans and Rates have names of their own, so "Elsewhere in Credit" would be only Tim."""
    guest = Principal(user_id="g@else.example", display_name="g", email="g@else.example", viewer_only=True)
    for one in (who("tim@x.example"), who("head@x.example"), who("boss@x.example"), guest):
        lake.usage.read(one, "fund:a", "people")
        lake.usage.searched(one, "rates", [], "people")
    assert await seen_by(lake, "boss@x.example") == ({}, {})
    with pytest.raises(AuthorizationError):
        await lake.usage.rows_for(guest, 30)

    # With two more people in the unit they make three, and that is the name they get
    more = with_people("bu-credit", "ann@x.example", "ben@x.example")
    usage = Usage(lake.storage.usage, org=more, clock=lake.clock)
    for one in ("tim@x.example", "ann@x.example"):
        usage.read(more.decorate(Principal(user_id=one, display_name=one, email=one)), "fund:a", "people")
    usage.read(guest, "fund:a", "people")
    assert [(k[2], n[0]) for k, n in usage._pages.items()] == [("bu-credit", 2)]
    assert [usage.unit_name(who("boss@x.example"), u) for u in ("bu-credit", "firm")] == ["Elsewhere in Credit", "Elsewhere in the firm"]


async def test_stewards_do_not_make_up_the_three(lake: Any) -> None:
    """Their own visits are left out, so in a team of two stewards and one other person the count would be that person."""
    duo = {"id": "duo", "kind": "team", "parent": "bu-markets", "name": "Duo", "stewards": ["s1@x.example", "s2@x.example"], "members": ["m@x.example"]}
    people = [{"email": e, "wall_side": "private_side"} for e in ("s1@x.example", "s2@x.example", "m@x.example")]
    small = OrgDirectory.from_dict(ORG | {"units": [*ORG["units"], duo], "identities": [*ORG["identities"], *people]})
    usage = Usage(lake.storage.usage, org=small, clock=lake.clock)
    usage.read(small.decorate(Principal(user_id="m@x.example", display_name="m", email="m@x.example")), "fund:a", "people")
    assert not usage._pages


async def test_a_page_with_under_three_possible_readers_is_not_counted(lake: Any) -> None:
    """The unit's name covers three people, but only Tim can open this page."""
    store = lake.storage.store
    extra = {"ann@x.example", "ben@x.example", "tina@x.example"}
    small = OrgDirectory.from_dict(ORG | {
        "units": [
            *(u | ({"stewards": ["tina@x.example"]} if u["id"] == "tiny" else {}) for u in ORG["units"]),
            {"id": "pair", "kind": "team", "parent": "bu-credit", "name": "Pair", "stewards": [], "members": ["ann@x.example", "ben@x.example"]},
        ],
        "identities": [*ORG["identities"], *({"email": e, "wall_side": "public_side"} for e in sorted(extra))],
    })

    def person(email: str) -> Principal:
        return small.decorate(Principal(user_id=email, display_name=email, email=email))

    usage = Usage(lake.storage.usage, org=small, clock=lake.clock)
    await _page(store, "note:tiny", read=("unit:tiny",), write="unit:tiny:stewards")
    await _page(store, "note:shared", read=("unit:tiny", "unit:pair"), write="unit:tiny:stewards")
    for key in ("note:tiny", "note:shared", "fund:a"):
        usage.read(person("tim@x.example"), key, "people")
    lake.clock.on(days=1)
    got = (await usage_report(store, usage, person("tina@x.example"), days=30, now=lake.clock()))["pages"]
    assert (got["total"], got["not_counted"], got["reads_by_people"]) == (1, 1, 1)
    assert [p["key"] for p in got["used"]] == ["note:shared"]  # two small teams that make three together
    assert "note:tiny" not in json.dumps(got)

    # Sharing it later does not bring Tim's visit back
    await _page(store, "note:tiny", write="unit:tiny:stewards")
    got = (await usage_report(store, usage, person("tina@x.example"), days=30, now=lake.clock()))["pages"]
    assert (got["total"], got["not_counted"]) == (2, 0) and [p["key"] for p in got["used"]] == ["note:shared"]
    # and a page that fewer people may read from now on shows none of what was counted before
    await _page(store, "note:shared", read=("unit:tiny",), write="unit:tiny:stewards")
    got = (await usage_report(store, usage, person("tina@x.example"), days=30, now=lake.clock()))["pages"]
    assert (got["total"], got["opened"], got["reads_by_people"], got["not_counted"]) == (1, 0, 0, 1)


async def test_today_is_not_shown_until_it_is_over(lake: Any) -> None:
    lake.usage.read(who(LOANS[1]), "fund:a", "people")
    await lake.usage.save()
    assert await lake.usage.rows_for(who(LOANS[0]), 30) == ([], [])
    assert (await seen_by(lake, LOANS[0]))[0] == {("fund:a", "loans"): 1}


async def test_yesterday_no_longer_changes_once_it_is_shown(lake: Any) -> None:
    """A search just before midnight is counted ten minutes later, and nobody should see it arrive."""
    lake.clock.now = datetime(2026, 12, 1, 23, 55, tzinfo=timezone.utc)
    lake.usage.searched(who(LOANS[1]), "headroom", [], "people")
    lake.clock.on(minutes=6)
    assert await lake.usage.rows_for(who(LOANS[0]), 30) == ([], [])
    lake.clock.on(minutes=6)
    assert await lake.usage.rows_for(who(LOANS[0]), 30) == ([], [])
    lake.clock.on(minutes=8)
    assert len((await lake.usage.rows_for(who(LOANS[0]), 30))[1]) == 1


async def test_a_page_kept_open_all_day_is_read_again_every_half_hour(lake: Any) -> None:
    for _ in range(5):
        lake.usage.read(who(LOANS[1]), "fund:a", "people")
        lake.clock.on(minutes=20)
    assert [n[0] for n in lake.usage._pages.values()] == [3]


async def test_a_steward_reads_only_the_names_of_teams_they_look_after(lake: Any) -> None:
    for person in (LOANS[1], RATES[1]):
        lake.usage.searched(who(person), "headroom", [], "people")
    lake.clock.on(days=1)

    async def names(email: str) -> list[str]:
        return [t["name"] for t in (await usage_report(lake.storage.store, lake.usage, who(email), days=30, now=lake.clock()))["teams"]]

    assert await names(LOANS[0]) == ["Loans", "Other teams"]
    assert await names("head@x.example") == await names("boss@x.example") == ["Loans", "Rates"]
    assert await names(DEALS[0]) == ["Other teams"]


async def test_private_side_use_is_seen_only_by_that_teams_private_side_stewards(lake: Any) -> None:
    for person in DEALS:
        lake.usage.read(who(person), "issuer:target", "people")
        lake.usage.searched(who(person), "project falcon", [], "people")
    for person in LOANS_PRIVATE:
        lake.usage.read(who(person), "issuer:other", "people")
    lake.usage.read(who(LOANS[1]), "issuer:other", "people")

    reads, found = await seen_by(lake, DEALS[0])
    assert reads == {("issuer:target", "deals"): 4, ("issuer:other", "loans"): 1}
    assert found == {"deals": 4}
    assert (await seen_by(lake, LOANS_PRIVATE[0]))[0] == {("issuer:other", "loans"): 5}
    # Everyone else, the public side of the same team and the firm's stewards above the wall included
    for other in (LOANS[0], RATES[0], "head@x.example", "boss@x.example", "chief@x.example"):
        assert await seen_by(lake, other) == ({("issuer:other", "loans"): 1}, {}), other


async def test_too_few_people_beyond_the_public_side_are_not_counted_at_all(lake: Any) -> None:
    for person in ("over@x.example", "chief@x.example"):
        lake.usage.read(who(person), "issuer:target", "people")
        lake.usage.searched(who(person), "project falcon", [], "people")
    await lake.usage.close()
    assert await lake.storage.usage.page_usage(*ALL) == await lake.storage.usage.search_usage(*ALL) == []


# ---------------------------------------------------------------------------
# Searches
# ---------------------------------------------------------------------------


async def test_the_words_of_a_search_are_never_saved(lake: Any, caplog: Any) -> None:
    for person in LOANS:
        lake.usage.searched(who(person), "Covenant headroom", [], "people")
    assert (await seen_by(lake, LOANS[0]))[1] == {"loans": 5}
    await lake.usage.close()
    assert not any(b"headroom" in f.read_bytes() for f in lake.db.parent.glob("lake.sqlite3*"))  # its log included
    assert "headroom" not in caplog.text and not lake.usage._open


async def test_what_a_search_led_to(lake: Any) -> None:
    def outcomes() -> dict[str, int]:
        return {k[4]: n for k, n in lake.usage._searches.items()}

    reader = who(LOANS[0])
    lake.usage.searched(reader, "nothing here", [], "assistants")
    lake.usage.searched(reader, "half a match", [("fund:a", False)], "assistants")
    lake.usage.searched(reader, "found but left", [("fund:b", True)], "assistants")
    lake.usage.searched(reader, "found it", [("fund:c", True), ("fund:d", True)], "assistants")
    lake.usage.read(reader, "fund:d", "assistants")
    lake.usage.searched(reader, "a topic", [("topic:rates", True)], "assistants")
    lake.usage.opened(reader, "topic:rates")
    lake.usage.searched(reader, "found it", [("fund:c", True), ("fund:d", True)], "assistants")  # once is enough
    lake.usage._finish(True)
    assert outcomes() == {"nothing": 1, "partial": 1, "unopened": 1, "opened": 2}
    assert {k[1]: v for k, v in lake.usage._pages.items()} == {"fund:a": [0, 1], "fund:b": [0, 1], "fund:c": [0, 1], "fund:d": [1, 1]}


async def test_typing_a_search_is_one_search(lake: Any) -> None:
    for typed in ("cov", "covenan", "covennat", "coven", "covenant headroom"):
        lake.usage.searched(who(LOANS[0]), typed, [("fund:a", True)], "people")
        lake.clock.on(seconds=1)
    # A slip is replaced as soon as part of it is deleted
    assert [s.query for s in lake.usage._open[LOANS[0]]] == ["covenant headroom"]


TOPICS = {"topics": {"label": "Topics", "nodes": [
    {"id": "covenants", "label": "Covenants", "synonyms": ["maintenance tests"]}, {"id": "fees", "label": "Fees"}]}}


async def test_subjects_are_the_firms_own_topics_in_whole_weeks_with_enough_searches(lake: Any) -> None:
    named = OrgDirectory.from_dict(ORG | {"hierarchies": TOPICS})
    usage = Usage(lake.storage.usage, org=named, topics_in=_topics_in(named), clock=lake.clock)  # it is a Tuesday

    async def shown(email: str = "boss@x.example") -> list[tuple[str, int, int]]:
        await usage.save(everything=True)
        return [(t["title"], t["people"], t["missed"]) for t in await usage.topics_for(named.decorate(who(email)), 30)]

    for person in LOANS[1:]:
        usage.searched(who(person), "acme covenants breach", [], "people")
    usage.searched(who(RATES[1]), "maintenance tests", [("fund:a", True)], "assistants")
    for person in (*DEALS, *LOANS_PRIVATE, LOANS[0], "boss@x.example"):  # the private side, and stewards
        usage.searched(who(person), "covenants", [], "people")
    for person in LOANS[1:]:
        usage.searched(who(person), "fees", [("fund:a", True)], "people")
    for _ in range(6):  # one person asking all week is one person
        lake.clock.on(hours=11)
        usage.searched(who(LOANS[1]), "fees", [], "people")
    assert await shown() == []  # the week is not over
    con = sqlite3.connect(lake.db)
    try:
        rows = con.execute("SELECT * FROM usage_topics ORDER BY 2, 3").fetchall()
    finally:
        con.close()
    assert rows == [("2026-11-30", "covenants", "nothing", 4), ("2026-11-30", "covenants", "unopened", 1), ("2026-11-30", "fees", "unopened", 4)]

    lake.clock.now = datetime(2026, 12, 7, 0, 14, tzinfo=timezone.utc)
    assert await shown() == []  # Sunday's last searches may not be saved yet
    lake.clock.on(minutes=1)
    assert await shown() == [("Covenants", 5, 0)]  # four that found nothing are too few to say so
    assert await shown(LOANS[0]) == await shown()  # the same for every steward
    assert await shown(LOANS[1]) == []
    for person in LOANS[1:]:
        usage.searched(who(person), "covenants", [], "people")
    lake.clock.on(days=7)
    assert await shown() == [("Covenants", 5, 0)]  # four more in another week do not add up


async def test_a_week_on_show_does_not_change_after_a_failed_save(lake: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    named = OrgDirectory.from_dict(ORG | {"hierarchies": TOPICS})
    usage = Usage(lake.storage.usage, org=named, topics_in=_topics_in(named), clock=lake.clock)

    async def broken(*_: Any) -> None:
        raise OSError

    usage.searched(who(LOANS[1]), "covenants", [], "people")
    with monkeypatch.context() as m:
        m.setattr(lake.storage.usage, "add_usage", broken)
        await usage.save(everything=True)
    assert usage._topics
    lake.clock.on(days=7)
    await usage.save()
    assert await lake.storage.usage.topic_usage(*ALL) == [] and not usage._topics


async def test_how_many_came_up_short_does_not_give_away_the_few_who_did_not(lake: Any) -> None:
    usage = Usage(lake.storage.usage, org=org, clock=lake.clock)
    named = OrgDirectory.from_dict(ORG | {"hierarchies": TOPICS})
    usage._org = named
    for topic, found in (("covenants", 1), ("fees", 0)):
        await lake.storage.usage.add_usage({}, {}, {("2026-11-30", topic, "nothing"): 5, ("2026-11-30", topic, "opened"): found})
    lake.clock.on(days=7)
    assert {t["id"]: (t["people"], t["missed"]) for t in await usage.topics_for(who("boss@x.example"), 30)} == {"covenants": (6, 0), "fees": (5, 5)}


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------


async def test_a_failed_save_loses_nothing_and_stops_nobody(lake: Any, monkeypatch: pytest.MonkeyPatch, caplog: Any) -> None:
    async def broken(*_: Any) -> None:
        raise OSError("disk full near fund:a")

    lake.usage.read(who(LOANS[0]), "fund:a", "people")
    with monkeypatch.context() as m:
        m.setattr(lake.storage.usage, "add_usage", broken)
        await lake.usage.save()
    assert "fund:a" not in caplog.text and "OSError" in caplog.text
    lake.usage.read(who(LOANS[1]), "fund:a", "people")
    assert (await seen_by(lake, LOANS[0]))[0] == {("fund:a", "loans"): 2}


async def test_a_cancelled_save_loses_and_repeats_nothing(lake: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    started, go_on, add = asyncio.Event(), asyncio.Event(), lake.storage.usage.add_usage

    async def slow(*what: Any) -> None:
        await add(*what)
        started.set()
        await go_on.wait()

    lake.usage.read(who(LOANS[1]), "fund:a", "people")
    monkeypatch.setattr(lake.storage.usage, "add_usage", slow)
    saving = asyncio.create_task(lake.usage.save())
    await started.wait()
    saving.cancel()
    with pytest.raises(asyncio.CancelledError):
        await saving
    go_on.set()
    assert (await seen_by(lake, LOANS[0]))[0] == {("fund:a", "loans"): 1}


async def test_a_lasting_fault_does_not_fill_the_memory(lake: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    async def broken(*_: Any) -> None:
        raise OSError

    monkeypatch.setattr(lake.storage.usage, "add_usage", broken)
    lake.usage.read(who(LOANS[0]), "fund:a", "people")
    for _ in range(MAX_FAILED_SAVES - 1):
        await lake.usage.save()
    assert lake.usage._pages
    await lake.usage.save()
    assert not lake.usage._pages


async def test_a_fault_in_counting_never_reaches_the_reader(lake: Any, monkeypatch: pytest.MonkeyPatch, caplog: Any) -> None:
    def broken(_: Any) -> None:
        raise RuntimeError("about fund:a")

    monkeypatch.setattr(lake.usage, "_counted", broken)
    lake.usage.read(who(LOANS[0]), "fund:a", "people")
    lake.usage.opened(who(LOANS[0]), "topic:a")
    lake.usage.searched(who(LOANS[0]), "headroom", [], "people")
    monkeypatch.undo()
    lake.usage.searched(who(LOANS[0]), "headroom", (broken(k) for k in "a"), "people")
    assert caplog.text.count("not counted") == 4
    assert "RuntimeError" in caplog.text and "fund:a" not in caplog.text


async def test_counts_are_saved_soon_after_and_kept_for_180_days(lake: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("context_core.usage.SAVE_EVERY", timedelta(milliseconds=5))
    lake.usage.read(who(LOANS[0]), "fund:a", "people")
    lake.usage.searched(who(LOANS[0]), "headroom", [], "people")
    lake.clock.on(minutes=11)
    await asyncio.wait_for(lake.usage._saving, 5)  # nobody does anything more
    assert not lake.usage._open
    assert len(await lake.storage.usage.page_usage(*ALL)) == len(await lake.storage.usage.search_usage(*ALL)) == 1
    lake.clock.on(days=KEEP_DAYS + 1)
    lake.usage.read(who(LOANS[1]), "fund:b", "people")
    await lake.usage.close()
    assert [r["page"] for r in await lake.storage.usage.page_usage(*ALL)] == ["fund:b"]


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------


async def _page(
    store: Any, key: str, *, wall: str = "public_side", read: tuple[str, ...] = ("firm-all",), write: str = "fund-stewards", age: int = 100, text: str = ""
) -> None:
    at = datetime(2026, 12, 1, tzinfo=timezone.utc) - timedelta(days=age)
    await store.upsert_entity(Entity(
        entity_id=f"e-{key}", entity_type="concept", canonical_key=key if ":" in key else f"concept:{key}", display_name=key.title(), description=text,
        wall_side=wall, read_acl_groups=list(read), write_acl_groups=[write], created_at=at, updated_at=at,
    ))


async def test_the_report_says_what_to_look_after_fix_and_retire(lake: Any) -> None:
    store = lake.storage.store
    await _page(store, "used", age=400, text="See [[concept:linked]].")
    for key in ("linked", "filed", "lost", "passed", "teams"):
        await _page(store, key, write="unit:rates:stewards" if key == "teams" else "fund-stewards")
    await _page(store, "new", age=3)
    await _page(store, "secret", wall="private_side")
    await store.upsert_topic(Topic(topic_id="topic:t", slug="t", pref_label="T"))
    await store.attach_topic(TopicAttachment(attachment_id="a", topic_id="topic:t", target_type="entity", target_id="e-filed"))
    await store.seed_claim_raw(Claim(
        claim_id="c", subject_id="e-lost", predicate="note", object_value="itself [[concept:lost]]", epistemic_status="approved_fact",
        acl=ClaimACL(wall_side=WallSide.private_side, read_acl_groups=["firm-all"]),
        recorded_at=datetime(2026, 11, 30, tzinfo=timezone.utc), valid_from=datetime(2026, 11, 30, tzinfo=timezone.utc),
    ))
    for person in LOANS[:2]:
        lake.usage.read(who(person), "concept:used", "people")
    lake.usage.searched(who(LOANS[0]), "something", [("concept:passed", True)], "people")
    lake.clock.on(days=1)
    await lake.usage.save()

    got = await usage_report(store, lake.usage, who("boss@x.example"), days=30, now=lake.clock())
    pages = got["pages"]
    assert (pages["total"], pages["opened"], pages["too_new"]) == (6, 1, 1)
    (used,) = pages["used"]
    assert (used["key"], used["reads"], used["old"]) == ("concept:used", 2, True)
    assert got["teams"] == [{"name": "Loans", "searches": 1, "missed": 0}]
    assert [(p["key"], p["why"]) for p in pages["hard_to_find"]] == [("concept:passed", "passed_over"), ("concept:lost", "no_way_in")]
    assert [p["key"] for p in pages["not_needed"]] == ["concept:filed", "concept:linked"]
    # The date of a private-side change would say that something happened there
    assert pages["hard_to_find"][1]["changed"].startswith("2026-08")
    assert "secret" not in json.dumps(got).lower()
    assert got["searches"]["total"] == got["searches"]["unopened"] == 1
    assert [p["key"] for p in (await usage_report(store, lake.usage, who(RATES[0]), days=30, now=lake.clock()))["pages"]["not_needed"]] == []
    assert (await usage_report(store, lake.usage, who(RATES[0]), days=30, now=lake.clock()))["pages"]["total"] == 1


async def test_a_page_whose_reads_the_steward_cannot_see_is_not_called_unused(lake: Any) -> None:
    await _page(lake.storage.store, "deal", wall="private_side", write="unit:deals:stewards")
    await _page(lake.storage.store, "firmdeal", wall="private_side")

    async def total(email: str) -> int:
        return (await usage_report(lake.storage.store, lake.usage, who(email), days=30, now=lake.clock()))["pages"]["total"]

    assert await total(DEALS[0]) == 1  # their own team's reads would show
    assert await total("chief@x.example") == 0  # looks after firmdeal, but private-side reads never show above the team


# ---------------------------------------------------------------------------
# Through the app
# ---------------------------------------------------------------------------


@pytest.fixture
def usage_org(tmp_path: Path) -> str:
    path = tmp_path / "org.json"
    path.write_text(json.dumps(ORG), encoding="utf-8")  # JSON is YAML
    return str(path)


async def test_the_wiki_and_assistants_are_both_counted(tmp_path: Path, usage_org: str) -> None:
    async with running_app(tmp_path, org_config=usage_org) as (app, c):
        store = app.state.runtime.registry.store
        await _page(store, "leverage")
        await _page(store, "unknown")
        web, boss = portal(LOANS[0]), portal("boss@x.example")
        assert (await c.get("/api/v1/search", params={"q": "leverage"}, headers=web)).json()["hits"]
        assert (await c.get("/api/v1/wiki/pages/e-leverage", headers=web)).status_code == 200
        token = (await c.post("/api/v1/tokens", headers=portal(LOANS[1]), json={"name": "laptop"})).json()["token"]
        mcp = Mcp(c, token)
        assert (await mcp.call("search", query="leverage"))["results"]
        await mcp.call("read", id="concept:leverage")
        await mcp.call("search", query="zzyzx")
        agent = {"Authorization": f"Bearer {token}"}
        await c.get("/agent/v1/search", params={"query": "quokka"}, headers=agent)
        await c.get("/agent/v1/search", params={"query": "wombat", "kind": "memory"}, headers=agent)  # their own notes
        assert (await c.get("/api/v1/wiki/pages/e-unknown", headers=boss)).status_code == 200  # they look after it, so it is not use
        usage = app.state.runtime.registry.usage
        # An assistant on the same machine signs in without the organisation file, which puts this person on the private side
        bare = Principal(user_id=DEALS[1], display_name="d", email=DEALS[1])
        await tool_find_data(app.state.runtime.mcp_runtime, bare, what="quokka price")
        assert usage._open.pop(DEALS[1])[0].side == "private_side"
        await usage.save(everything=True)
        assert (await c.get("/api/v1/usage", headers=boss)).json()["searches"]["total"] == 0  # not until tomorrow
        usage._clock = lambda: datetime.now(timezone.utc) + timedelta(days=1)

        r = await c.get("/api/v1/usage", headers=boss)
        assert r.status_code == 200, r.text
        got = r.json()
        (page,) = got["pages"]["used"]
        assert (page["key"], page["by_people"], page["by_assistants"], page["seen"]) == ("concept:leverage", 1, 1, 2)
        s = got["searches"]
        assert (s["total"], s["by_people"], s["opened"], s["nothing"]) == (4, 1, 2, 2)
        assert "zzyzx" not in r.text and "quokka" not in r.text and "@" not in r.text

        for reader in (LOANS[1], DEALS[1]):
            assert (await c.get("/api/v1/usage", headers=portal(reader))).status_code == 403
        assert (await c.get("/api/v1/usage", headers=agent)).status_code == 401  # an assistant's token
