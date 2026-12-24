"""Searches that combine topics: every word anywhere on a page first, partial matches after, and nothing a reader may not see."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import mock_headers
from test_auth_modes import running_app
from test_hierarchies import _org, _page
from test_navigation import ANALYST, CANARY, DEAL, analyst, deal, plant, rt, web_search  # noqa: F401  (rt is a fixture)
from test_viewer_access import SAM, UMA, VIC

from context_core.models import Entity, Topic
from context_mcp.curation_tools import tool_search_lake
from context_mcp.plain_text import search_text
from context_query.query_words import Query, topics_in, words_of

TREES: dict[str, Any] = {
    "subjects": {"nodes": [{"id": "covenants", "label": "Covenants"}, {"id": "pricing", "label": "Pricing"}]},
    "places": {"nodes": [
        {"id": "united-kingdom", "label": "United Kingdom", "synonyms": ["UK"], "children": [{"id": "leeds", "label": "Leeds"}]},
        {"id": "united-states", "label": "United States"},
    ]},
}


async def _titles(c: Any, who: dict[str, str], q: str) -> list[tuple[str, list[str]]]:
    hits = (await c.get("/api/v1/search", headers=who, params={"q": q})).json()["hits"]
    return [(h["title"], h["matched"]) for h in hits if h["kind"] == "entity"]


async def test_topics_from_the_firms_hierarchies_count(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path, TREES)) as (app, c):
        await _page(c, "Leverage tests", ["covenants", "leeds"])
        await _page(c, "Covenant basics", [])
        await _page(c, "Lender list", ["united-kingdom"])
        await _page(c, "Ohio covenants", ["united-states"])
        lake = app.state.runtime.mcp_runtime
        vic = await app.state.runtime.auth.resolve_principal(VIC, store=lake.store)

        for q in ("covenants United Kingdom", "united kingdom covenant", "what are the covenants in the UK?", "covenants united king"):
            found = await _titles(c, VIC, q)
            assert found[0] == ("Leverage tests", []), q
            assert {t for t, matched in found if matched} == {"Covenant basics", "Lender list", "Ohio covenants"}, q

        res = await tool_search_lake(lake, vic, query="covenants United Kingdom")
        first, *rest = res["results"]
        assert (first["title"], first.get("matched"), set(first["topics"])) == ("Leverage tests", None, {"Covenants", "United Kingdom"})
        assert {r["title"]: r["matched"] for r in rest} == {
            "Covenant basics": ["covenants"], "Ohio covenants": ["covenants"], "Lender list": ["United", "Kingdom"]}
        assert {t["title"] for t in res["topics"]} == {"Covenants", "United Kingdom"}
        text = search_text(res)
        assert text.index("Leverage tests") < text.index("Only some of the words") < text.index("Covenant basics")
        # The topic filter still keeps to its pages
        res = await tool_search_lake(lake, vic, query="covenants United Kingdom", topics=["united-states"])
        assert [r["title"] for r in res["results"]] == ["Ohio covenants"]


async def test_words_in_different_statements_find_the_page(rt: Any, api_client: Any) -> None:  # noqa: F811
    await plant(api_client, "Wombat ratio tested monthly", predicate="ratio_note")
    await plant(api_client, "Agent sits in Zanzibar", predicate="agent_note")
    res = await tool_search_lake(rt, analyst, query="wombat zanzibar")
    assert res["results"][0]["kind"] == "page" and not any("matched" in r for r in res["results"]) and len(res["results"]) == 3
    assert {r["snippet"] for r in res["results"][1:]} == {"Wombat ratio tested monthly", "Agent sits in Zanzibar"}
    hits = await web_search(api_client, ANALYST, "wombat zanzibar")
    assert hits[0]["kind"] == "entity" and not any(h["matched"] for h in hits)
    filtered = await api_client.get(
        "/api/v1/search", headers=mock_headers(ANALYST), params={"q": "wombat zanzibar", "entity_type": hits[0]["entity_type"]})
    assert [(h["id"], h["matched"]) for h in filtered.json()["hits"]][0] == (hits[0]["id"], [])


async def test_hidden_statements_do_not_help_a_page_match(
    rt: Any, api_client: Any, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """A page with one open and one private word must look the same as if the private statement did not exist."""
    await plant(api_client, "Wombat ratio tested monthly", predicate="ratio_note")

    async def answers() -> tuple[Any, Any]:
        found = [await tool_search_lake(rt, analyst, query="wombat zanzibar", kind=k) for k in (None, "page", "claim")]
        web = await web_search(api_client, ANALYST, "wombat zanzibar")
        return found, [{k: v for k, v in h.items()} for h in web]

    before = await answers()
    assert before[0][0]["results"] and all(r["matched"] == ["wombat"] for f in before[0] for r in f["results"])
    await plant(api_client, f"Zanzibar rescue {CANARY}", private=True)
    assert await answers() == before
    assert (await tool_search_lake(rt, deal, query="wombat zanzibar"))["results"][0].get("matched") is None

    # Even if the first check let the private text through, the store's own answer decides what a page matches
    readable = await rt.store.readable_acl_sets(deal)

    async def too_generous(_principal: Any) -> Any:
        return readable

    monkeypatch.setattr(rt.store._inner, "readable_acl_sets", too_generous)
    leaky = await tool_search_lake(rt, analyst, query="wombat zanzibar", kind="page")
    assert all(r["matched"] == ["wombat"] for r in leaky["results"]) and CANARY not in json.dumps(leaky)


async def test_a_hidden_topic_or_filing_changes_nothing(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path, None)) as (app, c):
        store = app.state.runtime.registry.store
        await _page(c, "Loan memo", [])

        async def answer(who: dict[str, str]) -> str:
            lake = app.state.runtime.mcp_runtime
            person = await app.state.runtime.auth.resolve_principal(who, store=lake.store)
            return json.dumps([await _titles(c, who, "memo falcon"), await tool_search_lake(lake, person, query="memo falcon")], default=str)

        before = await answer(VIC)
        await store.upsert_topic(Topic(topic_id="topic:falcon", slug="falcon", pref_label="Falcon"))
        await store.upsert_entity(Entity(
            entity_id="hush", entity_type="concept", canonical_key="concept:hush", display_name="Hidden memo",
            wall_side="private_side", read_acl_groups=["unit:team-a1"], attributes={"topics": ["falcon"]}))
        assert await answer(VIC) == before
        assert "Hidden memo" in await answer(UMA)
        assert SAM  # stewards make the pages above


@pytest.mark.parametrize("query", ["-", "a", "+", "c++ (", "a_b_ c", "\\", "x" * 500, "東京 covenants", "what is", "covenants, ,/ ;", "[", "covenant's"])
async def test_odd_queries_are_answered(rt: Any, api_client: Any, query: str) -> None:  # noqa: F811
    await tool_search_lake(rt, analyst, query=query)
    await web_search(api_client, ANALYST, query)


async def test_one_long_page_does_not_fill_the_list(rt: Any, api_client: Any) -> None:  # noqa: F811
    for n in range(8):
        await plant(api_client, f"Wombat point {n}", predicate=f"point_{n}")
    other = (await rt.store.get_entity_raw("issuer:cinder-logistics")).entity_id
    await plant(api_client, "Wombat elsewhere", predicate="point", subject_id=other)
    found = (await tool_search_lake(rt, analyst, query="wombat zyzzyva"))["results"]
    assert "Wombat elsewhere" in [r["snippet"] for r in found[:4]]


def test_word_forms() -> None:
    q = Query({"cent": 0.25, "fee": 0.25, "covenant": 0.25, "sofr 575": 0.25}, {})
    assert Query({"rate": 0.5, "debt": 0.5}, {}).words_in("rating of a debtor") == {"rate", "debt"}
    assert q.words_in("the data center") == frozenset() and q.words_in("two cents, fees, covenants") == {"cent", "fee", "covenant"}
    assert q.words_in("SOFR+525, 575 bps") == frozenset() and q.words_in("at SOFR + 575") == {"sofr 575"}
    assert list(words_of("What's São Paulo's a_b, SOFR+575 & loans?")) == ["what", "são", "paulo", "a b", "sofr 575", "loan"]
    uk, us = (Topic(topic_id=f"topic:{s}", slug=s, pref_label=n) for s, n in (("uk", "United Kingdom"), ("us", "United States")))
    assert [t.slug for t, _ in topics_in([uk, us], frozenset({"united", "kingdom", "loan"}))] == ["uk"]


async def test_a_page_the_query_names_comes_before_other_partial_matches(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path, TREES)) as (app, c):
        await _page(c, "Wombat Partners", [])
        await _page(c, "Late payment cut-off times for an agent bank", [])
        lake = app.state.runtime.mcp_runtime
        vic = await app.state.runtime.auth.resolve_principal(VIC, store=lake.store)
        query = "Wombat Partners late payment cut-off time agent bank"
        assert [r["title"] for r in (await tool_search_lake(lake, vic, query=query))["results"]] == ["Wombat Partners", "Late payment cut-off times for an agent bank"]
        # but after a page that has everything
        await _page(c, "Late payment cut-off time at the agent bank of Wombat and its partners", [])
        res = await tool_search_lake(lake, vic, query=query)
        assert "matched" not in res["results"][0] and res["results"][1]["title"] == "Wombat Partners"
        assert res["complete"] and "Every page with all the words is here" in search_text(res)
        assert "complete" not in await tool_search_lake(lake, vic, query="wombat zyzzyva")


async def test_a_name_out_of_reach_changes_nothing(rt: Any) -> None:  # noqa: F811
    query = "quokka holdings covenant ratio agent"
    before = await tool_search_lake(rt, analyst, query=query)
    await rt.store._inner.upsert_entity(Entity(
        entity_id="ent-quokka", entity_type="issuer", canonical_key="issuer:quokka", display_name="Quokka Holdings", description=CANARY,
        wall_side="private_side", read_acl_groups=["private-credit-deal-team"]))
    assert await tool_search_lake(rt, analyst, query=query) == before
    assert (await tool_search_lake(rt, deal, query=query))["results"][0]["title"] == "Quokka Holdings"


async def test_naming_a_page_costs_the_others_nothing(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path, TREES)) as (app, c):
        await _page(c, "Potoroo quokka diary", [])
        lake = app.state.runtime.mcp_runtime
        vic = await app.state.runtime.auth.resolve_principal(VIC, store=lake.store)

        async def titles(query: str, **kw: Any) -> list[str]:
            return [r["title"] for r in (await tool_search_lake(lake, vic, query=query, **kw))["results"]]

        query = "Bank of Wombat zyzzyva potoroo quokka numbat"
        assert await titles(query) == ["Potoroo quokka diary"]
        await _page(c, "Bank of Wombat", [])
        await _page(c, "Numbat", [])  # one word may be meant as a word, so it earns no place
        assert await titles(query) == ["Bank of Wombat", "Potoroo quokka diary"]
        # A filtered list or another kind of match cannot say that no other page fits
        assert "complete" not in await tool_search_lake(lake, vic, query="potoroo", kind="page")
        assert "complete" not in await tool_search_lake(lake, vic, query="potoroo", match="regex")
