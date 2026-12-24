"""The firm's terms: what assistants are told about them, and what a reader must not learn from them."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_auth_modes import running_app
from test_hierarchies import _org, _page
from test_navigation import CANARY, analyst, deal, rt  # noqa: F401  (rt is a fixture)
from test_viewer_access import VIC

from context_core.exceptions import NotFoundError
from context_core.models import Entity, Principal, Topic, TopicAttachment, WallSide
from context_mcp.curation_tools import tool_read_lake, tool_search_lake
from context_mcp.plain_text import read_text, search_text, structure_text
from context_mcp.wiki_tools import tool_wiki_structure

TREES: dict[str, Any] = {
    "subjects": {"label": "Subjects", "nodes": [
        {"id": "credit", "label": "Credit", "children": [
            {"id": "covenants", "label": "Covenants", "description": "Promises a borrower makes.", "synonyms": ["Maintenance tests"], "related": ["the-tape"]},
        ]},
    ]},
    "terms": {"label": "Terms", "nodes": [
        {"id": "the-tape", "label": "The tape", "description": "The loan balances data", "synonyms": ["Loan tape", "LT"]},
        {"id": "bare", "label": "Bare"},
    ]},
}


async def test_terms_are_explained_where_an_assistant_meets_them(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path, TREES)) as (app, c):
        await _page(c, "Leverage tests", ["covenants"])
        lake = app.state.runtime.mcp_runtime
        vic = await app.state.runtime.auth.resolve_principal(VIC, store=lake.store)

        # In a search that uses the term, even with no page filed under it
        res = await tool_search_lake(lake, vic, query="when does the tape settle?")
        assert res["topics"] == [{
            "id": "topic:the-tape", "title": "The tape", "hierarchy": "terms", "pages": 0, "about": "The loan balances data",
            "also_called": ["Loan tape", "LT"], "path": ["Terms"]}]
        assert "Topic topic:the-tape: The tape (0 pages, in Terms): The loan balances data. Also called Loan tape, LT." in search_text(res)
        found = (await tool_search_lake(lake, vic, query="maintenance tests"))["topics"][0]
        assert (found["title"], found["path"], found["pages"]) == ("Covenants", ["Subjects", "Credit"], 1)
        # A name with nothing to explain is no help
        assert (await tool_search_lake(lake, vic, query="bare"))["topics"] == []

        # On the topic itself
        text = read_text(await tool_read_lake(lake, vic, id="topic:covenants"))
        assert "_topic in Subjects > Credit_" in text and "Promises a borrower makes. Also called Maintenance tests. See also The tape [topic:the-tape]." in text
        assert "Leverage tests" in text
        empty = (await tool_read_lake(lake, vic, id="topic:the-tape"))["markdown"]
        assert "The loan balances data. Also called Loan tape, LT. Nothing you can read is filed here." in empty
        with pytest.raises(NotFoundError):
            await tool_read_lake(lake, vic, id="topic:no-such-term")

        # All together, and when browsing one hierarchy
        glossary = await tool_read_lake(lake, vic, id="glossary")
        assert "- Credit [topic:credit] (1 page)\n  - Covenants [topic:covenants] (1 page): Promises a borrower makes. Also called Maintenance tests.\n" in glossary["markdown"]
        assert "- The tape [topic:the-tape]: The loan balances data. Also called Loan tape, LT.\n" in glossary["markdown"]
        assert [s["title"] for s in glossary["contents"]][:2] == ["Subjects", "Terms"]
        assert "Also called Loan tape, LT." in structure_text(await tool_wiki_structure(lake, vic, hierarchy="terms"))


async def test_a_page_shows_its_other_names(rt: Any) -> None:  # noqa: F811
    await rt.store.upsert_entity(Entity(
        entity_id="ent-amber", entity_type="concept", canonical_key="concept:amber", display_name="Amber list", aliases=["Early warning list"],
        description="Borrowers we watch. More detail.", read_acl_groups=["firm-all"]))
    hit = (await tool_search_lake(rt, analyst, query="early warning list"))["results"][0]
    assert (hit["title"], hit["also_called"]) == ("Amber list", ["Early warning list"])
    page = await tool_read_lake(rt, analyst, id="concept:amber")
    assert "also called Early warning list" in page["markdown"].splitlines()[2]
    assert "- Amber list [concept:amber]: Borrowers we watch. Also called Early warning list.\n" in (await tool_read_lake(rt, analyst, id="glossary"))["markdown"]


async def test_the_glossary_holds_the_information_barrier(rt: Any) -> None:  # noqa: F811
    """A private-side page or an app-made topic never shows, and an open topic does not show that it holds something hidden."""
    open_term = Topic(topic_id="topic:numbat", slug="numbat", pref_label="Numbat", description="An open word", managed=True, hierarchy="topics", owner_group="fund-stewards")
    await rt.store._inner.upsert_topic(open_term)

    async def seen(who: Principal) -> str:
        answers = [await tool_read_lake(rt, who, id=i) for i in ("glossary", "topic:numbat")]
        answers += [await tool_search_lake(rt, who, query=q) for q in ("numbat", "quokka rescue", "secret plan")]
        return json.dumps(answers)

    before = await seen(analyst)
    assert "An open word" in before
    await rt.store._inner.upsert_entity(Entity(
        entity_id="ent-hidden", entity_type="concept", canonical_key="concept:hidden", display_name=f"Quokka rescue {CANARY}", aliases=["Secret plan"],
        description="A private word", wall_side=WallSide.private_side, read_acl_groups=["private-credit-deal-team"]))
    await rt.store._inner.upsert_topic(Topic(
        topic_id="topic:hidden-word", slug="hidden-word", pref_label="Quokka rescue", alt_labels=["Secret plan"], description=CANARY, owner_group="nobody"))
    for topic in ("topic:numbat", "topic:hidden-word"):
        await rt.store._inner.attach_topic(TopicAttachment(
            attachment_id=f"att-{topic}", topic_id=topic, target_type="entity", target_id="ent-hidden", attachment_source="page",
            wall_side=WallSide.private_side, read_acl_groups=["private-credit-deal-team"]))
    assert await seen(analyst) == before
    with pytest.raises(NotFoundError):
        await tool_read_lake(rt, analyst, id="topic:hidden-word")
    inside = await seen(deal)
    assert CANARY in inside and "Secret plan" in inside


async def test_someone_from_outside_sees_only_terms_that_lead_somewhere(rt: Any) -> None:  # noqa: F811
    await rt.store._inner.upsert_topic(Topic(topic_id="topic:numbat", slug="numbat", pref_label="Numbat", description="An open word", managed=True, hierarchy="topics", owner_group="fund-stewards"))
    guest = analyst.model_copy(update={"viewer_only": True})
    assert (await tool_search_lake(rt, guest, query="numbat"))["topics"] == []
    assert "Numbat" not in (await tool_read_lake(rt, guest, id="glossary"))["markdown"]
    with pytest.raises(NotFoundError):
        await tool_read_lake(rt, guest, id="topic:numbat")
