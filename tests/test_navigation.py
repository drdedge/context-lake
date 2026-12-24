"""Search and line references for assistants: results point at exact lines, and access rules hold on every path.

Runs against the seeded app. The barrier tests look at the results, at the text handed to ripgrep and at
line numbers, because any of them could give hidden material away.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from conftest import build_principal_from_fixture, mock_headers
from layers_helpers import ELENA, install_org
from test_auth_modes import org_yaml, running_app  # noqa: F401  (org_yaml is a fixture)
from test_viewer_access import GUEST, GUEST_EMAIL, SAM, _assign, _seed

from context_query import text_search
from context_core.contents import MAX_ENTRIES, short
from context_core.exceptions import NotFoundError, ValidationError
from context_core.models import Entity, Topic, TopicAttachment
from context_core.page_refs import MAX_LINES, PageText, excerpt, format_ref, parse_range, parse_ref
from context_mcp.curation_tools import tool_read_lake, tool_remember, tool_search_lake
from context_mcp.plain_text import read_text, search_text, structure_text
from context_mcp.wiki_tools import tool_wiki_structure

STEWARD = "user:fund-steward"
ANALYST = "user:public-analyst"
DEAL = "user:private-deal-team"
PM = "user:pm-credit"
VEH = "veh:alpha-credit-offshore-lp"
VEH_ID = "ent:veh-alpha-offshore"
CANARY = "CANARY_NAV_PRIVATE_5520"
NOTE_CANARY = "CANARY_PERSONAL_PM_THESIS_8826"

analyst = build_principal_from_fixture(ANALYST)
deal = build_principal_from_fixture(DEAL)


@pytest.fixture
def rt(api_app: Any) -> Any:
    return api_app.state.runtime.mcp_runtime


@pytest.fixture
def searched(monkeypatch: pytest.MonkeyPatch) -> list[bytes]:
    """Every text handed to ripgrep during the test."""
    seen: list[bytes] = []
    real = text_search._ripgrep

    def spy(args: Any, text: bytes) -> Any:
        seen.append(text)
        return real(args, text)

    monkeypatch.setattr(text_search, "_ripgrep", spy)
    return seen


async def plant(client: Any, value: str, *, private: bool = False, predicate: str = "servicing_note", by: str = STEWARD, **extra: Any) -> str:
    payload = {
        "subject_id": VEH_ID, "predicate": predicate, "object_value": value,
        "epistemic_status": "approved_fact", "source_system": "test",
        "wall_side": "private_side" if private else "public_side",
        "read_acl_groups": ["private-credit-deal-team", "fund-stewards"] if private else ["firm-all"],
        **extra,
    }
    r = await client.post(
        "/api/v1/change-sets", headers=mock_headers(by),
        json={"title": "Test claim", "items": [{"record_type": "claim", "op": "claim_create", "payload": payload}]},
    )
    assert r.status_code == 201, r.text
    assert r.json()["change_set"]["status"] == "merged"
    return r.json()["change_set"]["change_id"]


async def find(rt: Any, who: Any, query: str, **kw: Any) -> list[dict[str, Any]]:
    return (await tool_search_lake(rt, who, query=query, limit=100, **kw))["results"]


def line_of(got: dict[str, Any], words: str) -> int:
    """The page's line number of the first line with these words, in what `read` returned."""
    return next(n for n, line in enumerate(got["markdown"].splitlines(), got["lines"]["start"]) if words in line)


# ---------------------------------------------------------------------------
# References
# ---------------------------------------------------------------------------


def test_reference_forms() -> None:
    assert format_ref("issuer:a", "0a1b2c3d", 4, 4) == "issuer:a@0a1b2c3d#L4"
    ref = parse_ref("issuer:a@0a1b2c3d#L4-L9")
    assert ref is not None and (ref.id, ref.version, ref.start, ref.end) == ("issuer:a", "0a1b2c3d", 4, 9)
    link = parse_ref("issuer:a#clm-1")
    assert link is not None and link.claim_id == "clm-1" and link.start is None
    assert parse_ref("issuer:a") is None and parse_ref("cs-0123") is None
    assert parse_range("20-60") == (20, 60) and parse_range("L7") == (7, 7) and parse_range("seven") is None


def test_excerpt_is_clamped() -> None:
    page = PageText(lines=[str(n) for n in range(1, 1001)])
    assert excerpt(page, 1, 1000)["lines"] == {"start": 1, "end": MAX_LINES, "total": 1000}
    assert excerpt(page, 999, 5000)["markdown"] == "999\n1000\n"
    assert excerpt(page, 2, 2, context=3)["lines"]["start"] == 1


async def test_search_result_opens_at_the_exact_lines(rt: Any, api_client: Any) -> None:
    await plant(api_client, "Trustee reports arrive by 09:15 London time")
    for match, query in (("words", "trustee reports arrive"), ("exact", "by 09:15 London"), ("regex", r"\b\d{2}:15 London\b")):
        hit = next(h for h in await find(rt, analyst, query, match=match) if h["kind"] == "claim")
        assert hit["page"] == VEH and hit["ref"] == f"{VEH}#{hit['id']}"
        got = await tool_read_lake(rt, analyst, id=hit["ref"])
        assert "09:15 London" in got["markdown"]
        assert got["lines"]["end"] - got["lines"]["start"] <= 6
        # `read` names the exact lines, with the statement in the middle of the context it adds
        shown = parse_ref(got["ref"])
        assert shown is not None and (shown.start, shown.end) == (got["lines"]["start"], got["lines"]["end"])
        exact = await tool_read_lake(rt, analyst, id=VEH, lines=str(line_of(got, "Trustee reports")))
        assert exact["markdown"].startswith("- Servicing note: Trustee reports arrive by 09:15")
        assert exact["ref"].endswith(f"#L{line_of(got, 'Trustee reports')}")


async def test_contents_lines_match_the_page(rt: Any) -> None:
    page = await tool_read_lake(rt, analyst, id=VEH)
    # The list of sources comes last and is left for a second read, which the note explains
    shown, sources = page["markdown"].splitlines(), page["contents"][-1]
    assert sources["title"] == "Sources" and f"lines {sources['lines']}" in page["note"]
    assert page["lines"]["end"] == len(shown) == int(sources["lines"].split("-")[0]) - 2
    lines = [*shown, "", *(await tool_read_lake(rt, analyst, id=VEH, lines=sources["lines"]))["markdown"].splitlines()]
    assert page["lines"]["total"] == len(lines)
    assert [o["title"] for o in page["contents"]] == [ln[3:] for ln in lines if ln.startswith("## ")]
    for o in page["contents"]:
        part = await tool_read_lake(rt, analyst, id=VEH, lines=o["lines"])
        assert part["markdown"].startswith(f"## {o['title']}\n")


async def test_multi_line_values_keep_line_numbers_right(rt: Any, api_client: Any) -> None:
    await plant(api_client, "First step\nSecond step\nThird step", predicate="a_procedure")
    await plant(api_client, "Zebra follows the procedure", predicate="b_after")
    hit = next(h for h in await find(rt, analyst, "Zebra follows") if h["kind"] == "claim")
    line = line_of(await tool_read_lake(rt, analyst, id=hit["ref"]), "Zebra")
    assert (await tool_read_lake(rt, analyst, id=VEH, lines=str(line)))["markdown"].startswith("- B after: Zebra")


async def test_changed_page_is_reported(rt: Any, api_client: Any) -> None:
    await plant(api_client, "Quokka ledger closes monthly")
    found = (await find(rt, analyst, "quokka ledger", kind="claim"))[0]["ref"]
    ref = (await tool_read_lake(rt, analyst, id=found))["ref"]
    assert "note" not in await tool_read_lake(rt, analyst, id=ref)
    await plant(api_client, "Another statement", predicate="aa_first")
    assert "changed since" in (await tool_read_lake(rt, analyst, id=ref))["note"]
    # A search result's own reference names the statement, so it still opens at the right place
    again = await tool_read_lake(rt, analyst, id=found)
    assert "note" not in again and "Quokka ledger" in again["markdown"]


async def test_a_fact_the_page_has_no_room_for_is_still_found_and_opened(rt: Any, api_client: Any) -> None:
    for n in range(26):
        await plant(api_client, f"Filler number {n}", predicate=f"a_filler_{n:02d}")
    await plant(api_client, "Numbat rights lapse in June", predicate="z_last")
    for n in range(11):  # and enough later ones to push it off the recent changes
        await plant(api_client, f"Later number {n}", predicate=f"b_later_{n:02d}")
    page = await tool_read_lake(rt, analyst, id=VEH)
    facts = next(c for c in page["contents"] if c["title"] == "Key facts")
    assert facts["count"] == 25  # the line about the rest is not a fact
    assert "[lines 1-6 of" in read_text(await tool_read_lake(rt, analyst, id=VEH, lines="1-6"))
    to_the_end = await tool_read_lake(rt, analyst, id=VEH, lines=f"5-{page['lines']['total'] + 50}")
    assert "note" not in to_the_end
    with pytest.raises(NotFoundError):
        await tool_read_lake(rt, analyst, id=f"{VEH}#glossary")
    assert "Numbat" not in page["markdown"] and re.search(r"\d+ more not shown\. Search for ", page["markdown"])
    hit = (await find(rt, analyst, "numbat rights", kind="claim"))[0]
    got = await tool_read_lake(rt, analyst, id=hit["ref"])
    assert got["kind"] == "claim" and "Numbat rights lapse in June" in got["markdown"]


async def test_a_statement_out_of_reach_stays_so_by_its_reference(rt: Any, api_client: Any) -> None:
    await plant(api_client, f"Numbat rescue {CANARY}", private=True)
    ref = (await find(rt, deal, "numbat rescue", kind="claim"))[0]["ref"]
    assert CANARY in (await tool_read_lake(rt, deal, id=ref))["markdown"]
    with pytest.raises(NotFoundError):
        await tool_read_lake(rt, analyst, id=ref)


async def test_partial_matches_are_few_unless_asked_for(rt: Any, api_client: Any) -> None:
    for n in range(14):
        await plant(api_client, f"Potoroo item {n}", predicate=f"potoroo_{n:02d}")
    # Nothing holds both words
    short = await tool_search_lake(rt, analyst, query="potoroo zyzzyva")
    assert len(short["results"]) == 10 and short["more"]
    assert len((await tool_search_lake(rt, analyst, query="potoroo zyzzyva", limit=50))["results"]) >= 14


async def test_links_point_at_the_statement_on_the_other_page(rt: Any) -> None:
    page = await tool_read_lake(rt, analyst, id=VEH)
    refs = [link for side in ("links", "backlinks") for link in page[side] if "ref" in link]
    assert refs
    opened = 0
    for link in refs:
        try:
            got = await tool_read_lake(rt, analyst, id=link["ref"])
        except NotFoundError:
            continue  # that page's template leaves the statement out
        opened += 1
        assert got["lines"]["end"] - got["lines"]["start"] <= 6
        assert "Alpha Credit" in got["markdown"]
    assert opened


async def test_page_links_match_the_graph(rt: Any) -> None:
    """Links read only what touches the page; they must agree with the full graph projection."""
    for who in (analyst, deal, build_principal_from_fixture(STEWARD)):
        for e in await rt.store.list_entities(principal=who, limit=None):
            page = await tool_read_lake(rt, who, id=e.canonical_key)
            for direction, side in (("out", "links"), ("in", "backlinks")):
                graph = await rt.retrieval.neighbours(e.canonical_key, principal=who, depth=1, direction=direction)
                expected = {n.canonical_key for n in graph.nodes} - {e.canonical_key}
                assert {link["id"] for link in page[side]} == expected, (e.canonical_key, side)


async def test_long_items_come_back_in_parts(rt: Any) -> None:
    pm = build_principal_from_fixture(PM)
    body = "\n".join(f"step {n}" for n in range(1, 401))
    await tool_remember(rt, pm, key="long-note", content=body, memory_type="note")
    hit = next(h for h in await find(rt, pm, "step 377", match="exact") if h["title"] == "long-note")
    assert hit["snippet"] == "step 377" and hit["of_lines"] == 404
    assert "step 377\n" in (await tool_read_lake(rt, pm, id=hit["ref"]))["markdown"]
    whole = await tool_read_lake(rt, pm, id=hit["id"])
    assert whole["lines"] == {"start": 1, "end": MAX_LINES, "total": 404} and "Showing lines 1-200 of 404" in whole["note"]
    assert "[lines 1-200 of 404" in read_text(whole)


async def test_bad_requests_are_explained(rt: Any) -> None:
    for args in ({"id": VEH, "lines": "ten"}, {"id": VEH, "lines": "9-2"}, {"id": VEH, "lines": "99999"}):
        with pytest.raises(ValidationError):
            await tool_read_lake(rt, analyst, **args)
    with pytest.raises(NotFoundError):
        await tool_read_lake(rt, analyst, id=f"{VEH}#clm-no-such-claim")
    for query in ("(unclosed", "x" * 501, "two\nlines", "  ", "fund\0"):
        with pytest.raises(ValidationError):
            await find(rt, analyst, query, match="regex")
    with pytest.raises(ValidationError, match="NUL"):
        await find(rt, analyst, "fund\0", match="exact")


async def test_a_query_is_never_an_option_or_a_path(rt: Any) -> None:
    for query in ("--files", "--pre=cat", "-f/etc/passwd", "--help"):
        for match in ("exact", "regex", "words"):
            assert "root:" not in json.dumps(await find(rt, analyst, query, match=match))


# ---------------------------------------------------------------------------
# The information barrier
# ---------------------------------------------------------------------------


async def test_private_text_is_never_searched_for_a_public_reader(rt: Any, api_client: Any, searched: list[bytes]) -> None:
    before = await tool_read_lake(rt, analyst, id=VEH)
    await plant(api_client, f"Lender group exploring a waiver {CANARY}", private=True)

    for match, query in (("exact", CANARY), ("regex", "CANARY_NAV.*"), ("words", "lender group exploring waiver")):
        res = await tool_search_lake(rt, analyst, query=query, match=match, limit=1)
        assert res["results"] == [] and res["more"] is False
    everything = await tool_search_lake(rt, analyst, query=".", match="regex", limit=100)
    assert everything["results"] and CANARY not in json.dumps(everything)
    assert searched and not any(CANARY.encode() in text for text in searched)

    # Line numbers, length and version are the same as before the private claim existed
    after = await tool_read_lake(rt, analyst, id=VEH)
    assert [after[k] for k in ("lines", "version", "contents", "links", "backlinks")] == [
        before[k] for k in ("lines", "version", "contents", "links", "backlinks")
    ]

    hit = (await find(rt, deal, CANARY, match="exact"))[0]
    assert CANARY in (await tool_read_lake(rt, deal, id=hit["ref"]))["markdown"]
    # A private-side reference tells a public reader nothing, by claim or by line
    with pytest.raises(NotFoundError):
        await tool_read_lake(rt, analyst, id=f"{VEH}#{hit['id']}")
    assert CANARY not in json.dumps(await tool_read_lake(rt, analyst, id=hit["ref"].split("#")[0] + "#L1-L200"))


async def test_a_link_to_a_hidden_page_is_not_searchable(rt: Any, api_client: Any, searched: list[bytes]) -> None:
    """A public-side statement that names a private-side page stays hidden from public readers."""
    secret = await rt.store.get_entity_raw("proj:project-cobalt-lme")
    await plant(api_client, "see project", predicate="linked_deal", object_entity_id=secret.entity_id)
    for query in (secret.display_name, "Linked deal"):
        assert await find(rt, analyst, query, match="exact") == []
    assert not any(secret.display_name.encode() in text for text in searched)


async def test_the_store_has_the_last_word(rt: Any, api_client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """If the first check let too much through, the read as the caller still drops it, with no count."""
    await plant(api_client, f"Waiver talks {CANARY}", private=True)
    readable = await rt.store.readable_acl_sets(build_principal_from_fixture(STEWARD))

    async def too_generous(_principal: Any) -> Any:
        return readable

    monkeypatch.setattr(rt.store._inner, "readable_acl_sets", too_generous)
    res = await tool_search_lake(rt, analyst, query=CANARY, match="exact", limit=1)
    assert res["results"] == [] and res["more"] is False


async def test_revoked_people_find_nothing(rt: Any) -> None:
    assert (await rt.store.readable_acl_sets(analyst))[0]
    await rt.store.revoke_principal(ANALYST, reason="left", actor="test")
    assert await rt.store.readable_acl_sets(analyst) == (frozenset(), frozenset())
    assert await rt.store.get_claims(["clm-admin-code-custodian"], principal=analyst) == {}
    assert await rt.store.get_entities([VEH_ID], principal=analyst) == {}


async def test_topic_viewers_search_only_their_topic(tmp_path: Path, org_yaml: str, searched: list[bytes]) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        await _seed(app.state.runtime.registry.store)
        assert (await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:rates")).status_code == 201
        guest = await app.state.runtime.auth.resolve_principal(GUEST, store=app.state.runtime.registry.store)
        for match, query in (("words", "visible claim"), ("exact", "Visible"), ("regex", "Vis.*")):
            hits = await find(app.state.runtime.mcp_runtime, guest, query, match=match)
            assert {h["id"] for h in hits} >= {"c-rates-1", "c-swaps-1"}
            assert await find(app.state.runtime.mcp_runtime, guest, "CANARY", match=match) == []
        assert searched and not any(b"CANARY" in text or b"Alpha" in text for text in searched)


async def test_personal_notes_are_found_only_by_their_owner(rt: Any, searched: list[bytes]) -> None:
    owner = build_principal_from_fixture(PM)
    assert [h["kind"] for h in await find(rt, owner, NOTE_CANARY, match="exact")] == ["memory"]
    searched.clear()
    others = [analyst, deal, build_principal_from_fixture(STEWARD), build_principal_from_fixture(PM, channel_mode="shared")]
    for who in others:
        for match in ("exact", "regex", "words"):
            assert await find(rt, who, NOTE_CANARY, match=match) == []
    assert searched and not any(NOTE_CANARY.encode() in text for text in searched)
    for group in rt.retrieval.text._groups.values():
        assert NOTE_CANARY.encode() not in group.plain_bytes + group.titled_bytes


async def test_changes_show_up_at_once(rt: Any, api_client: Any) -> None:
    change = await plant(api_client, "Wombat custody file is final")
    assert await find(rt, analyst, "wombat custody")
    r = await api_client.post(f"/api/v1/change-sets/{change}/revert", headers=mock_headers(STEWARD), json={"reason": "undo"})
    assert r.status_code < 300, r.text
    assert await find(rt, analyst, "wombat custody") == []


# ---------------------------------------------------------------------------
# Browsing
# ---------------------------------------------------------------------------


async def test_team_statements_are_on_the_team_page(api_app: Any, api_client: Any, rt: Any) -> None:
    org = await install_org(api_app)
    unit = await rt.store.get_entity_raw("unit:team-a1")
    await plant(
        api_client, "Echidna runs close at noon", subject_id=unit.entity_id, scope_type="team", scope_id="team-a1",
        read_acl_groups=["unit:team-a1"], by="user:product-lead",
    )
    member, outsider = org.decorate(analyst), org.decorate(build_principal_from_fixture("user:rp-ir"))
    hit = (await find(rt, member, "echidna runs", layer="team"))[0]
    assert "Echidna" in (await tool_read_lake(rt, member, id=hit["ref"]))["markdown"]
    assert await find(rt, outsider, "echidna runs") == []
    web = await api_client.get("/api/v1/wiki/pages/unit:team-a1", headers=ELENA)
    assert "Echidna" in web.text


async def test_a_topic_lists_what_is_filed_there(rt: Any, api_client: Any) -> None:
    topic = await tool_read_lake(rt, analyst, id="topic:financial")
    assert [c["title"] for c in topic["contents"]][:3] == ["Meaning", "Topics inside", "Guides"]
    assert "[[topic:cashflows-liquidity]] Cashflows & Liquidity: 1 page, 2 guides" in topic["markdown"]
    # Every page and guide it names opens, and one part can be read alone
    for ident in re.findall(r"\[\[(\S+?)\]\]", topic["markdown"]):
        assert (await tool_read_lake(rt, analyst, id=ident))["markdown"]
    guides = await tool_read_lake(rt, analyst, id="topic:financial", lines=topic["contents"][2]["lines"])
    assert guides["markdown"].startswith("## Guides\n") and guides["markdown"].count("- [[") == topic["contents"][2]["count"]
    top = structure_text(await tool_wiki_structure(rt, analyst))
    assert "- topic:financial: Financial, " in top
    web = (await api_client.get("/api/v1/topics/financial/contents", headers=mock_headers(ANALYST))).json()
    assert [s["title"] for s in web["sections"]] == [c["title"] for c in topic["contents"]][1:]
    # A topic folded into another opens the one that replaced it
    merged = await tool_read_lake(rt, analyst, id="topic:lme-uptier-emergent")
    assert merged["markdown"].startswith("# Liability Management & Restructuring")


async def test_long_lists_say_how_to_get_the_rest(rt: Any) -> None:
    for n in range(MAX_ENTRIES + 3):
        await rt.store.upsert_entity(Entity(
            entity_id=f"ent-many-{n}", entity_type="issuer", canonical_key=f"issuer:many-{n}", display_name=f"Many {n:02}",
            description="Invented issuer", read_acl_groups=["firm-all"]))
        await rt.store.attach_topic(TopicAttachment(
            attachment_id=f"att-many-{n}", topic_id="topic:fees-terms", target_type="issuer", target_id=f"ent-many-{n}"))
    topic = await tool_read_lake(rt, analyst, id="topic:fees-terms")
    assert '- 3 more: read_wiki_structure(entity_types=["issuer"], topic_slug="fees-terms")' in topic["markdown"]
    rest = await tool_wiki_structure(rt, analyst, entity_types=["issuer"], topic_slug="fees-terms")
    assert rest["total"] == MAX_ENTRIES + 3


async def test_topic_contents_keep_to_the_barrier(rt: Any) -> None:
    """The private deal is filed under this topic: a public reader sees neither its name nor a count of it."""
    public, private = [await tool_read_lake(rt, who, id="topic:lme-restructuring") for who in (analyst, deal)]
    assert "proj:project-cobalt-lme" in private["markdown"]
    assert "obalt" not in json.dumps(public)
    counts = [{t["id"]: t["about"] for t in (await tool_wiki_structure(rt, who))["topics"]} for who in (analyst, deal)]
    assert [c["topic:financial"].split(",")[0] for c in counts] == ["4 pages", "5 pages"]


async def test_a_topic_with_nothing_readable_looks_missing(rt: Any) -> None:
    await rt.store.upsert_topic(Topic(topic_id="topic:quiet-deal", slug="quiet-deal", pref_label="Quiet deal"))
    secret = await rt.store.get_entity_raw("proj:project-cobalt-lme")
    await rt.store.attach_topic(TopicAttachment(
        attachment_id="att-quiet", topic_id="topic:quiet-deal", target_type="entity", target_id=secret.entity_id))
    assert "Quiet deal" in (await tool_read_lake(rt, deal, id="topic:quiet-deal"))["markdown"]
    with pytest.raises(NotFoundError):
        await tool_read_lake(rt, analyst, id="topic:quiet-deal")
    assert "quiet" not in json.dumps(await tool_wiki_structure(rt, analyst)).lower()


def test_one_line_descriptions() -> None:
    assert short("Lists exceptions, e.g. late files. Kept by Ops.") == "Lists exceptions, e.g. late files"
    assert short("word " * 60).endswith("word…") and len(short("word " * 60)) <= 121


async def test_topic_viewers_get_contents_for_their_topic_only(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        await _seed(app.state.runtime.registry.store)
        assert (await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:rates")).status_code == 201
        lake = app.state.runtime.mcp_runtime
        guest = await app.state.runtime.auth.resolve_principal(GUEST, store=lake.store)
        topic = await tool_read_lake(lake, guest, id="topic:rates")
        assert all(x in topic["markdown"] for x in ("topic:swaps", "concept:rates-1", "[[k-1]]"))
        guide = await tool_read_lake(lake, guest, id="k-1")
        assert "CANARY" not in json.dumps([topic, guide, await tool_wiki_structure(lake, guest)])
        for hidden in ("topic:canary-topic", "k-2"):
            with pytest.raises(NotFoundError):
                await tool_read_lake(lake, guest, id=hidden)
        assert (await c.get("/api/v1/topics/rates/contents", headers=GUEST)).status_code == 200
        assert (await c.get("/api/v1/topics/canary-topic/contents", headers=GUEST)).status_code == 404


async def test_units_list_what_is_inside_them(api_app: Any, rt: Any) -> None:
    org = await install_org(api_app)
    await rt.store.upsert_entity(Entity(
        entity_id="ent-kept", entity_type="concept", canonical_key="concept:kept", display_name="Close checklist",
        description="Steps for the monthly close. More detail.", read_acl_groups=["unit:team-a1"]))
    member, outsider = org.decorate(analyst), org.decorate(build_principal_from_fixture("user:rp-ir"))
    team = await tool_read_lake(rt, member, id="unit:team-a1")
    assert "- [[concept:kept]] Close checklist: Steps for the monthly close\n" in team["markdown"]
    assert "[[unit:team-a1]]" in (await tool_read_lake(rt, member, id="unit:bu-a"))["markdown"]
    with pytest.raises(NotFoundError):
        await tool_read_lake(rt, outsider, id="unit:team-a1")
    assert "team-a1" not in (await tool_read_lake(rt, outsider, id="unit:firm"))["markdown"]


async def test_long_pages_open_with_their_contents(rt: Any) -> None:
    text = read_text(await tool_read_lake(rt, analyst, id=VEH))
    assert text.startswith("Contents") and "- Key facts [lines " in text


async def test_large_lakes_start_with_counts(rt: Any) -> None:
    full = await tool_wiki_structure(rt, analyst)
    assert sum(t["pages"] for t in full["types"]) == full["total"] and full["next_offset"] is None
    small = await tool_wiki_structure(rt, analyst, limit=3)
    assert small["groups"] == [] and small["types"] == full["types"]
    assert "Pass entity_types" in structure_text(small)
    kind = max(full["types"], key=lambda t: t["pages"])["entity_type"]
    page = await tool_wiki_structure(rt, analyst, entity_types=[kind], limit=1)
    assert page["next_offset"] == 1 and "offset=1" in structure_text(page)


async def test_server_instructions_are_short_and_cover_navigation() -> None:
    from context_mcp.server import SERVER_INSTRUCTIONS

    assert len(SERVER_INSTRUCTIONS.split()) <= 260
    for word in ("get_context", "search", "read", "ref", "contents", "Never promote sensitive"):
        assert word in SERVER_INSTRUCTIONS


async def test_plain_text_answers_carry_the_references(rt: Any) -> None:
    res = await tool_search_lake(rt, analyst, query="alpha credit", limit=2)
    text = search_text(res)
    assert res["more"] and "more available" in text and all(r["ref"] in text for r in res["results"])
    assert "No results" in search_text(await tool_search_lake(rt, analyst, query="zzqqxx"))
    page = read_text(await tool_read_lake(rt, analyst, id=VEH))
    assert "\nLinks to:\n" in page and "#clm-" in page


# ---------------------------------------------------------------------------
# The web search box
# ---------------------------------------------------------------------------


async def web_search(client: Any, who: str, query: str) -> list[dict[str, Any]]:
    r = await client.get("/api/v1/search", headers=mock_headers(who), params={"q": query})
    assert r.status_code == 200, r.text
    return r.json()["hits"]


async def test_the_web_search_box_finds_names_while_typing(api_client: Any) -> None:
    hits = await web_search(api_client, ANALYST, "harbourl")
    assert hits[0]["title"].startswith("Harbourline") and hits[0]["kind"] == "entity"
    await plant(api_client, "Bandicoot covenant tested each quarter")
    hit = (await web_search(api_client, ANALYST, "quarter bandicoot"))[0]
    assert (hit["kind"], hit["canonical_key"]) == ("claim", VEH)
    part = await web_search(api_client, ANALYST, "bandicoot zyzzyva")
    assert [h["matched"] for h in part] == [["bandicoot"]] and await web_search(api_client, ANALYST, "zyzzyva") == []


async def test_the_web_search_box_keeps_to_the_barrier(api_client: Any, searched: list[bytes]) -> None:
    await plant(api_client, f"Numbat {CANARY}", private=True)
    assert await web_search(api_client, DEAL, "numbat")
    searched.clear()
    assert await web_search(api_client, ANALYST, "numbat") == []
    assert searched and not any(CANARY.encode() in text for text in searched)


async def test_restricted_evidence_cannot_be_found_by_searching_for_it(api_client: Any) -> None:
    """The claim is open to the firm but its evidence is not: only people who can see the excerpt can find it."""
    await plant(
        api_client, "Potoroo clause applies", evidence_acl_groups=["fund-stewards"],
        excerpt="Quokka schedule, page nine", evidence_uri="s3://demo/potoroo.pdf",
    )
    assert await web_search(api_client, ANALYST, "potoroo")
    assert await web_search(api_client, ANALYST, "quokka") == []
    assert await web_search(api_client, STEWARD, "quokka")


# ---------------------------------------------------------------------------
# Limits and freshness
# ---------------------------------------------------------------------------


async def test_a_broad_pattern_returns_lines_not_every_character(rt: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    printed: list[int] = []
    real = text_search._ripgrep

    def spy(args: Any, text: bytes) -> Any:
        out = real(args, text)
        printed.append(len(out) - text.count(b"\n"))
        return out

    monkeypatch.setattr(text_search, "_ripgrep", spy)
    assert await find(rt, analyst, ".", match="regex")
    assert printed and max(printed) <= 0


async def test_a_new_identifier_is_searchable_at_once(rt: Any) -> None:
    assert await find(rt, analyst, "PADEMELON77", match="exact") == []
    before = (await rt.store.list_identifiers(VEH_ID))[0]
    await rt.store.upsert_identifier(before.model_copy(update={"id": "idn-new", "scheme": "internal", "identifier_value": "PADEMELON77"}))
    assert await find(rt, analyst, "PADEMELON77", match="exact")


async def test_topic_contents_do_not_name_linked_topics(rt: Any, api_client: Any) -> None:
    """A topic record links to others by id, and one of those may hold nothing the caller can read."""
    await rt.store.upsert_topic(Topic(topic_id="topic:quiet-deal", slug="quiet-deal", pref_label="Quiet deal"))
    shown = next(t for t in await rt.store.list_topics(principal=analyst) if t.topic_id == "topic:financial")
    await rt.store.upsert_topic(shown.model_copy(update={"related_topic_ids": ["topic:quiet-deal"]}))
    r = await api_client.get("/api/v1/topics/financial/contents", headers=mock_headers(ANALYST))
    assert r.status_code == 200 and "quiet-deal" not in r.text


async def test_the_public_view_does_not_count_private_statements(api_app: Any, api_client: Any, rt: Any) -> None:
    """Someone who reads both sides and asks for the public one is not told about the private one."""
    await plant(api_client, "Bilby sale agreed", private=True)
    claim = next(c for c in await rt.store.query_claims(principal=deal, subject_ids=[VEH_ID]) if "Bilby" in c.object_value)
    await rt.store.upsert_topic(Topic(topic_id="topic:bilby", slug="bilby", pref_label="Bilby"))
    await rt.store.attach_topic(TopicAttachment(
        attachment_id="att-bilby", topic_id="topic:bilby", target_type="claim", target_id=claim.claim_id))
    wiki = api_app.state.runtime.wiki
    assert (await wiki.topic_contents("bilby", deal, side="private_side"))[1]
    with pytest.raises(NotFoundError):
        await wiki.topic_contents("bilby", deal, side="public_side")
