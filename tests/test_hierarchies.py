"""The firm's own hierarchies (ADR-018): the file, what a restart changes, filing pages, and finding them.

A page people can use must never vanish because of an edit to the file, and filing a page must not become a
way round the people who decide who reads it.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_auth_modes import ORG_FIXTURE, running_app
from test_mcp_curation import Mcp
from test_viewer_access import GUEST, GUEST_EMAIL, SAM, TESS, UMA, VIC, _assign

from context_api.hierarchies import main as check_command
from context_core.hierarchies import Hierarchies, HierarchyError
from context_core.models import Entity, KnowledgeItem, Topic, TopicAttachment
from context_core.org import OrgDirectory
from context_mcp.curation_tools import tool_search_lake
from context_mcp.wiki_tools import tool_wiki_structure

ROOT = Path(__file__).resolve().parents[1]

TREES: dict[str, Any] = {
    "topics": {
        "label": "Topics",
        "nodes": [
            {"id": "credit", "label": "Credit", "synonyms": ["default risk"], "children": [
                {"id": "covenants", "label": "Covenants", "description": "Promises a borrower makes"},
                {"id": "pricing", "label": "Pricing"},
            ]},
            {"id": "people", "label": "People"},
        ],
    },
    "regions": {"label": "Regions", "nodes": [{"id": "europe", "label": "Europe"}, {"id": "asia", "label": "Asia"}]},
}


def _org(tmp_path: Path, trees: Any = TREES, **extra: Any) -> str:
    data = yaml.safe_load(Path(ORG_FIXTURE).read_text(encoding="utf-8"))
    if trees is not None:
        data["hierarchies"] = trees
    dest = tmp_path / "org.yaml"
    dest.write_text(yaml.safe_dump({**data, **extra}, sort_keys=False), encoding="utf-8")
    return str(dest)


def _nodes(*nodes: dict[str, Any]) -> dict[str, Any]:
    return {"topics": {"nodes": list(nodes)}}


async def _approve(c: Any, by: dict[str, str], change_set: dict[str, Any]) -> Any:
    return await c.post(f"/api/v1/change-sets/{change_set['change_id']}/approve", headers=by, json={})


async def _page(c: Any, title: str, topics: list[str], unit: str = "firm", by: dict[str, str] = SAM, approver: dict[str, str] = SAM) -> str:
    """A page made and approved the way people do it. Returns its key."""
    r = await c.post("/api/v1/new-page", headers=by, json={
        "title": title, "summary": f"About {title.lower()}.", "kind": "concept", "unit_id": unit, "topics": topics})
    assert r.status_code == 202, r.text
    done = await _approve(c, approver, r.json()["change_set"])
    assert done.json()["change_set"]["status"] == "merged", done.text
    pages = (await c.get("/api/v1/entities?limit=500", headers=approver)).json()["items"]
    return next(p["canonical_key"] for p in pages if p["display_name"] == title)


async def _trees(c: Any, who: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Every topic the caller sees in the hierarchies, by id."""
    out: dict[str, dict[str, Any]] = {}

    def walk(topics: list[dict[str, Any]], hierarchy: str) -> None:
        for t in topics:
            out[t["id"]] = {**t, "hierarchy": hierarchy}
            walk(t["children"], hierarchy)

    for h in (await c.get("/api/v1/hierarchies", headers=who)).json()["hierarchies"]:
        walk(h["topics"], h["id"])
    return out


async def _found(c: Any, who: dict[str, str], topics: str) -> set[str]:
    r = await c.get("/api/v1/wiki/pages", headers=who, params={"topics": topics})
    assert r.status_code == 200, r.text
    return {p["title"] for g in r.json()["groups"] for p in g["pages"]}


# ---------------------------------------------------------------- the file


@pytest.mark.parametrize("name", ["org.example.yaml", "org.manufacturer.example.yaml"])
def test_example_files_are_valid(name: str) -> None:
    org = OrgDirectory.load(ROOT / "config" / name)
    assert org.hierarchies and len(org.hierarchies.trees) >= 4 and not org.hierarchies.warnings


@pytest.mark.parametrize(
    ("trees", "message"),
    [
        ([], "must map a name"),
        (_nodes({"id": "Credit Risk", "label": "x"}), "must be lower-case"),
        (_nodes({"id": "a"}), "needs a label"),
        (_nodes({"id": "a", "label": "A", "chidlren": []}), "unknown setting 'chidlren'"),
        (_nodes({"id": "a", "label": "A"}, {"id": "a", "label": "B"}), "used twice"),
        ({"x": {"nodes": [{"id": "a", "label": "A"}]}, "y": {"nodes": [{"id": "a", "label": "A"}]}}, "unique across all"),
        (_nodes({"id": "a", "label": "Same"}, {"id": "b", "label": "same"}), "holds 2 nodes called"),
        (_nodes({"id": "a", "label": "A", "related": ["b"]}), "not in the file"),
        (_nodes({"id": "a", "label": "A", "former_ids": ["b"]}, {"id": "b", "label": "B"}), "still in use"),
        (_nodes({"id": "a", "label": "A", "replaced_by": "b"}, {"id": "b", "label": "B"}), "status: retired"),
        (_nodes({"id": "a", "label": "A", "status": "retired", "replaced_by": "b"}, {"id": "b", "label": "B", "status": "retired"}), "retired itself"),
        (_nodes({"id": "a", "label": "A", "status": "retired", "children": [{"id": "b", "label": "B"}]}), "still holds b"),
        (_nodes({"id": "a", "label": "A", "description": "key AKIAIOSFODNN7EXAMPLE"}), "holds a secret"),
    ],
)
def test_mistakes_in_the_file_are_named(trees: Any, message: str) -> None:
    with pytest.raises(HierarchyError, match=message):
        Hierarchies.from_dict(trees)


def test_every_mistake_is_reported_at_once_and_shared_words_are_only_a_warning() -> None:
    with pytest.raises(HierarchyError) as err:
        Hierarchies.from_dict(_nodes({"id": "a"}, {"id": "B!", "label": "B"}))
    assert len(err.value.problems) == 2
    found = Hierarchies.from_dict(_nodes({"id": "a", "label": "A", "synonyms": ["both"]}, {"id": "b", "label": "B", "synonyms": ["Both"]}))
    assert found is not None and found.warnings == ["'both' means a, b, so a search for it finds them all"]


# ------------------------------------------------------- restarts with a new file


async def test_topics_follow_the_file(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        seen = await _trees(c, VIC)
        assert [t["id"] for t in seen["credit"]["children"]] == ["covenants", "pricing"]  # the file's order
        assert seen["europe"]["hierarchy"] == "regions" and seen["covenants"]["description"] == "Promises a borrower makes"
        key = await _page(c, "Maintenance tests", ["covenants"])

    moved = {
        "topics": {"nodes": [
            {"id": "documents", "label": "Documents", "children": [{"id": "covenants", "label": "Loan covenants"}]},
            {"id": "credit", "label": "Credit"},
            {"id": "staff", "label": "Staff", "former_ids": ["people"]},
        ]},
        "regions": TREES["regions"],
    }
    async with running_app(tmp_path, org_config=_org(tmp_path, moved)) as (app, c):
        seen = await _trees(c, VIC)
        assert seen["covenants"]["label"] == "Loan covenants" and seen["documents"]["pages"] == 1 and seen["credit"]["pages"] == 0
        assert "pricing" not in seen and "people" not in seen  # one had nothing in it, the other is a former id
        assert (await c.get("/api/v1/topics/covenants/items", headers=VIC)).json()["entities"][0]["canonical_key"] == key
        ledger = app.state.runtime.registry.ledger
        versions = len(ledger.list_versions("topic", "topic:covenants"))

    async with running_app(tmp_path, org_config=_org(tmp_path, moved)) as (app, c):
        assert len(app.state.runtime.registry.ledger.list_versions("topic", "topic:covenants")) == versions  # no change, no history


async def test_a_topic_in_use_cannot_vanish(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        await _page(c, "Price sheet", ["pricing"])
        await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:people")
    fewer = _nodes({"id": "credit", "label": "Credit"})
    with pytest.raises(HierarchyError) as err:
        async with running_app(tmp_path, org_config=_org(tmp_path, fewer)):
            pass
    assert "'pricing' (Pricing)" in str(err.value) and "1 pages or guides" in str(err.value)
    assert "'people' (People)" in str(err.value) and "given access" in str(err.value)

    said = _nodes(
        {"id": "credit", "label": "Credit"},
        {"id": "pricing", "label": "Pricing", "status": "retired", "replaced_by": "credit"},
        {"id": "people", "label": "People", "status": "retired"},
    )
    async with running_app(tmp_path, org_config=_org(tmp_path, said)) as (_, c):
        seen = await _trees(c, SAM)
        assert set(seen) == {"credit"} and seen["credit"]["pages"] == 1 and "Pricing" in seen["credit"]["synonyms"]
        assert await _found(c, VIC, "pricing") == {"Price sheet"}  # old links and filters still work


async def test_taking_over_topics_made_in_the_app(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path, None)) as (app, c):
        store = app.state.runtime.registry.store
        # A topic made through a change set has an ending on its internal id, but the same slug
        await store.upsert_topic(Topic(topic_id="topic:credit-0a1b2c3d", slug="credit", pref_label="credit stuff"))
        await store.upsert_topic(Topic(topic_id="topic:loose", slug="loose", pref_label="Loose ends"))
        key = await _page(c, "Loan memo", ["credit"])
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        seen = await _trees(c, SAM)
        assert (seen["credit"]["label"], seen["credit"]["topic_id"], seen["credit"]["pages"]) == ("Credit", "topic:credit-0a1b2c3d", 1)
        assert [t["id"] for t in seen["credit"]["children"]] == ["covenants", "pricing"]
        assert seen["loose"]["hierarchy"] == "other" and not seen["loose"]["from_file"]
        assert (await c.get(f"/api/v1/entities/{key}", headers=SAM)).json()["topics"][0]["slug"] == "credit"
        # The app cannot change what the file decides, or add to it
        for r in (
            await c.patch("/api/v1/topics/topic:credit-0a1b2c3d", headers=SAM, json={"pref_label": "Mine"}),
            await c.post("/api/v1/topics", headers=SAM, json={"slug": "credit", "pref_label": "Mine"}),
            await c.post("/api/v1/topics", headers=SAM, json={"slug": "extra", "pref_label": "Extra"}),
        ):
            assert r.status_code == 422 and "organisation file" in r.text, r.text
        assert (await c.patch("/api/v1/topics/topic:loose", headers=SAM, json={"status": "archived"})).status_code == 200
    # Without the section, the topics go back to being edited in the app
    async with running_app(tmp_path, org_config=_org(tmp_path, None)) as (_, c):
        assert (await c.patch("/api/v1/topics/topic:people", headers=SAM, json={"pref_label": "Colleagues"})).status_code == 200


def _older(path: Path) -> None:
    """Put a database back to how version 6 left it."""
    con = sqlite3.connect(path)
    for column in ("description", "hierarchy", "position", "managed"):
        con.execute(f"ALTER TABLE topics DROP COLUMN {column}")
    con.execute("PRAGMA user_version = 6")
    con.commit()
    con.close()


async def test_a_database_from_before_hierarchies_is_upgraded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ECL_TEST_POSTGRES_URL", raising=False)
    from context_storage import open_sqlite

    db = tmp_path / "old.sqlite3"
    for _ in range(2):
        storage = open_sqlite(db)
        await storage.store.initialize()
        if not (await storage.store.topics_in_use())[0]:
            await storage.store.upsert_topic(Topic(topic_id="topic:a", slug="a", pref_label="A"))
            await storage.store.close()
            storage.ledger.close()
            _older(db)
            continue
        (topic,), _ = await storage.store.topics_in_use()
        assert (topic.slug, topic.hierarchy, topic.managed, topic.position) == ("a", "topics", False, 0)
        await storage.store.close()
        storage.ledger.close()


# ------------------------------------------------------------------- filing


async def test_filing_is_an_ordinary_edit_with_history_and_undo(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        key = await _page(c, "Alpha guide", [], unit="team-a1", by=TESS, approver=TESS)
        r = await c.put(f"/api/v1/filing/{key}", headers=UMA, json={"topics": ["credit"]})
        assert r.status_code == 202 and r.json()["change_set"]["status"] == "proposed"  # Uma works on the private side
        r = await c.put(f"/api/v1/filing/{key}", headers=VIC, json={"topics": ["credit"]})
        assert r.status_code == 404  # another team's page
        r = await c.put(f"/api/v1/filing/{key}", headers=TESS, json={"topics": ["topic:Covenants", "europe", "covenants"]})
        assert r.status_code == 201, r.text  # her own team's page
        assert await _found(c, TESS, "credit") == {"Alpha guide"}
        assert await _found(c, VIC, "credit") == set() and (await _trees(c, VIC))["credit"]["pages"] == 0
        for bad, why in (["nowhere"], "no topic 'nowhere'"), (["x"] * 31, ""):
            r2 = await c.put(f"/api/v1/filing/{key}", headers=TESS, json={"topics": bad})
            assert r2.status_code == 422 and why in r2.text
        undone = await c.post(f"/api/v1/change-sets/{r.json()['change_set']['change_id']}/revert", headers=TESS, json={})
        assert undone.status_code in (200, 201), undone.text
        assert await _found(c, TESS, "credit") == set()


async def test_filing_a_firm_page_needs_a_firm_steward_even_if_a_team_owns_it(tmp_path: Path) -> None:
    """A topic can be shared with people outside the firm, so filing a firm-wide page can show it to them."""
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (app, c):
        await app.state.runtime.registry.store.upsert_entity(Entity(
            entity_id="ent-owned", entity_type="concept", canonical_key="concept:owned", display_name="Owned page",
            read_acl_groups=["firm-all"], write_acl_groups=["unit:team-a1:stewards"], attributes={"colour": "blue"},
        ))
        await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:credit")
        r = await c.put("/api/v1/filing/concept:owned", headers=TESS, json={"topics": ["pricing"]})
        assert r.status_code == 202
        assert (await _approve(c, TESS, r.json()["change_set"])).status_code == 403
        assert await _found(c, GUEST, "credit") == set()
        assert (await _approve(c, SAM, r.json()["change_set"])).json()["change_set"]["status"] == "merged"
        assert await _found(c, GUEST, "credit") == {"Owned page"}
        page = (await c.get("/api/v1/entities/concept:owned", headers=TESS)).json()["entity"]
        assert page["attributes"] == {"colour": "blue", "topics": ["pricing"]}
        # An edit to something else leaves the topics alone; undoing the filing ends what it opened
        r2 = await c.post("/api/v1/change-sets", headers=TESS, json={"title": "Recolour", "items": [
            {"record_type": "entity", "op": "upsert", "record_id": "ent-owned", "payload": {"attributes": {"colour": "red"}}}]})
        assert r2.json()["change_set"]["status"] == "merged", r2.text
        page = (await c.get("/api/v1/entities/concept:owned", headers=TESS)).json()["entity"]
        assert page["attributes"] == {"colour": "red", "topics": ["pricing"]}
        assert (await c.post(f"/api/v1/change-sets/{r2.json()['change_set']['change_id']}/revert", headers=TESS, json={})).status_code in (200, 201)
        assert await _found(c, GUEST, "credit") == {"Owned page"}
        r3 = await c.post("/api/v1/change-sets", headers=TESS, json={"title": "First version", "items": [
            {"record_type": "entity", "op": "upsert", "record_id": "ent-owned", "payload": {"attributes": {"colour": "blue", "topics": []}}}]})
        assert r3.json()["change_set"]["status"] == "merged", r3.text
        assert await _found(c, GUEST, "credit") == set()
        back = await c.post(f"/api/v1/change-sets/{r3.json()['change_set']['change_id']}/revert", headers=TESS, json={})
        assert back.json()["change_set"]["status"] == "proposed"  # undo would file it again, so it waits for the firm
        assert await _found(c, GUEST, "credit") == set()
        assert (await _approve(c, SAM, back.json()["change_set"])).json()["change_set"]["status"] == "merged"
        # Taking it out again needs only the page's own steward
        assert (await c.put("/api/v1/filing/concept:owned", headers=TESS, json={"topics": []})).status_code == 201
        assert await _found(c, GUEST, "credit") == set()


async def test_undoing_the_first_filing_closes_what_it_opened(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (app, c):
        await app.state.runtime.registry.store.upsert_entity(Entity(
            entity_id="ent-plain", entity_type="concept", canonical_key="concept:plain", display_name="Plain page"))
        await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:credit")
        done = (await c.put("/api/v1/filing/concept:plain", headers=SAM, json={"topics": ["pricing"]})).json()["change_set"]
        if done["status"] == "proposed":
            await _approve(c, SAM, done)
        assert await _found(c, GUEST, "credit") == {"Plain page"}
        undone = (await c.post(f"/api/v1/change-sets/{done['change_id']}/revert", headers=SAM, json={})).json()["change_set"]
        if undone["status"] == "proposed":
            await _approve(c, SAM, undone)
        assert await _found(c, GUEST, "credit") == set()


async def test_a_new_id_keeps_the_access_people_were_given(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        await _page(c, "Rate card", ["pricing"])
        await _page(c, "Loan basics", ["credit"])
        await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:credit")
    renamed = {**TREES, "topics": {"nodes": [
        {**TREES["topics"]["nodes"][0], "id": "lending", "former_ids": ["credit"]}, TREES["topics"]["nodes"][1]]}}
    async with running_app(tmp_path, org_config=_org(tmp_path, renamed)) as (_, c):
        assert await _found(c, GUEST, "lending") == {"Rate card", "Loan basics"}
        assert set(await _trees(c, GUEST)) == {"lending", "covenants", "pricing"}
    # Replaced by another topic, on the other hand, opens nothing new
    merged = {**TREES, "topics": {"nodes": [
        {"id": "lending", "label": "Credit", "former_ids": ["credit"], "status": "retired", "replaced_by": "everything"},
        {"id": "everything", "label": "Everything", "children": [{"id": "pricing", "label": "Pricing"}]}, TREES["topics"]["nodes"][1]]}}
    async with running_app(tmp_path, org_config=_org(tmp_path, merged)) as (_, c):
        assert "pricing" not in await _trees(c, GUEST)
        assert await _found(c, VIC, "credit") == {"Rate card", "Loan basics"}  # two steps on, still found


async def test_viewers_learn_nothing_about_other_topics(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        key = await _page(c, "Shared page", ["pricing", "asia"])
        await _page(c, "Private notes on staff policy", ["people"])
        await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:credit")
        assert set(await _trees(c, GUEST)) == {"credit", "covenants", "pricing"}
        for path in (f"/api/v1/entities/{key}", f"/api/v1/wiki/pages/{key}", "/api/v1/entities", "/api/v1/hierarchies", "/api/v1/search?q=shared"):
            text = (await c.get(path, headers=GUEST)).text
            assert "asia" not in text.lower() and "people" not in text.lower(), path
        assert (await c.get("/api/v1/wiki/pages?topics=asia", headers=GUEST)).text == (
            await c.get("/api/v1/wiki/pages?topics=nowhere", headers=GUEST)).text.replace("nowhere", "asia")

    retired = {**TREES, "topics": {"nodes": [{"id": "credit", "label": "Credit", "status": "retired", "children": [
        {"id": i, "label": i, "status": "retired"} for i in ("covenants", "pricing")]}, {"id": "people", "label": "People"}]}}
    async with running_app(tmp_path, org_config=_org(tmp_path, retired)) as (_, c):
        assert (await c.get(f"/api/v1/entities/{key}", headers=GUEST)).status_code in (403, 404)  # retiring ends the sharing
        assert (await c.get(f"/api/v1/entities/{key}", headers=SAM)).status_code == 200
        left = (await c.get("/api/v1/hierarchies", headers=SAM)).json()["retired"]
        assert left == [{"id": "pricing", "label": "pricing", "pages": 1}]
        assert (await c.get("/api/v1/hierarchies", headers=VIC)).json()["retired"] == []
        assert (await c.put(f"/api/v1/filing/{key}", headers=SAM, json={"topics": ["covenants"]})).status_code == 422


async def test_topic_ids_are_not_mistaken_for_sensitive_text(tmp_path: Path) -> None:
    trees = _nodes({"id": "redundancies", "label": "Redundancies process"})
    async with running_app(tmp_path, org_config=_org(tmp_path, trees)) as (_, c):
        await _page(c, "Consultation steps", ["redundancies"])


# ------------------------------------------------------------------ finding


async def test_filters_combine_and_counts_do_not_double(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        await _page(c, "Loans in Europe", ["covenants", "pricing", "europe"])
        await _page(c, "Loans in Asia", ["credit", "asia"])
        await _page(c, "Offices in Europe", ["europe"])
        seen = await _trees(c, VIC)
        assert (seen["credit"]["pages"], seen["pricing"]["pages"], seen["europe"]["pages"]) == (2, 1, 2)
        assert await _found(c, VIC, "credit") == {"Loans in Europe", "Loans in Asia"}
        assert await _found(c, VIC, "credit,europe") == {"Loans in Europe"}
        assert await _found(c, VIC, "pricing,credit,europe,asia") == {"Loans in Europe", "Loans in Asia"}

        async def search(q: str, topics: str | None = None) -> set[str]:
            r = await c.get("/api/v1/search", headers=VIC, params={"q": q, **({"topics": topics} if topics else {})})
            return {h["title"] for h in r.json()["hits"]}

        assert "Credit" in await search("default risk")  # by a synonym
        assert await search("Europe", "credit") == {"Loans in Europe"}
        assert await search("", "asia") == {"Loans in Asia"}
        assert (await c.get("/api/v1/search?q=x&topics=nowhere", headers=VIC)).status_code == 422


async def test_assistants_find_topics_and_their_ids(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        await _page(c, "Loans in Europe", ["pricing", "europe"])
        await _page(c, "Offices in Europe", ["europe"])
        token = (await c.post("/api/v1/tokens", headers=VIC, json={"name": "laptop"})).json()["token"]
        mcp = Mcp(c, token)
        top = await mcp.call("read_wiki_structure")
        assert [h["id"] for h in top["hierarchies"]] == ["topics", "regions"]
        tree = (await mcp.call("read_wiki_structure", hierarchy="topics"))["hierarchy"]
        assert [t["id"] for t in tree["topics"][0]["children"]] == ["covenants", "pricing"]
        named = (await mcp.call("search", query="default risk"))["topics"]
        assert [(t["id"], t["pages"]) for t in named] == [("topic:credit", 1)]
        res = await mcp.call("search", query="europe", topics=["credit"])
        assert [r["title"] for r in res["results"]] == ["Loans in Europe"]
        res = await mcp.call("read_wiki_structure", topics=["credit", "europe"])
        assert [p["title"] for g in res["groups"] for p in g["pages"]] == ["Loans in Europe"]


# -------------------------------------------------------------- page kinds, command


async def test_a_firm_chooses_its_kinds_of_page(tmp_path: Path) -> None:
    kinds = {"hide": ["issuer"], "add": [{"id": "ward", "label": "Hospital ward", "under": "place"}]}
    async with running_app(tmp_path, org_config=_org(tmp_path, page_kinds=kinds)) as (_, c):
        offered = (await c.get("/api/v1/new-page", headers=SAM)).json()["kinds"]
        assert "ward" in offered and "issuer" not in offered and "concept" in offered
    with pytest.raises(HierarchyError, match="not a kind of page"):
        async with running_app(tmp_path, org_config=_org(tmp_path, page_kinds={"add": [{"id": "x", "label": "X", "under": "nope"}]})):
            pass


async def test_check_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from context_api import hierarchies as command
    from context_storage import open_sqlite

    good = _org(tmp_path)
    assert check_command(["check", good]) == 0
    said = capsys.readouterr().out
    assert "Topics (topics): 4 topics" in said and "public side included" in said
    lake = tmp_path / "lake.sqlite3"
    storage = open_sqlite(lake)
    await storage.store.initialize()
    await storage.store.upsert_topic(Topic(topic_id="topic:gone", slug="gone", pref_label="Gone", managed=True))
    await storage.store.upsert_entity(Entity(entity_id="p", entity_type="concept", canonical_key="concept:p", display_name="P", attributes={"topics": ["gone"]}))
    org = OrgDirectory.load(good)
    assert org.hierarchies is not None
    plan = await command.plan_for(org.hierarchies, lake)  # while the lake is open
    await storage.store.close()
    storage.ledger.close()
    assert "add 'credit' (Credit)" in plan.changes and len(plan.problems) == 1 and "'gone'" in plan.problems[0]
    bad = tmp_path / "bad.yaml"
    bad.write_text("firm: {id: firm}\nhierarchies: {topics: {nodes: [{id: a}]}}\n", encoding="utf-8")
    assert check_command(["check", str(bad)]) == 1
    assert "needs a label" in capsys.readouterr().err


async def test_an_approver_sees_the_topics_that_change(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        key = await _page(c, "Price sheet", ["pricing"])
        sent = await c.put(f"/api/v1/filing/{key}", headers=VIC, json={"topics": ["pricing", "europe"]})
        assert sent.status_code == 202, sent.text
        item = sent.json()["change_set"]["items"][0]
        assert {"op": "insert", "text": "europe, "} in item["redline"]


async def test_a_shared_record_is_filed_by_the_names_people_use(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        async def save(topics: list[str], **over: Any) -> dict[str, Any]:
            record = {"name": "Loan ledger", "summary": "Where loans are kept.", "topics": topics}
            r = await c.post("/api/v1/records", headers=TESS, json={"kind": "system", "layer": "team-a1", "record": record, **over})
            assert r.status_code in (201, 202), r.text
            if r.status_code == 202:
                assert (await _approve(c, TESS, {"change_id": r.json()["change_set_id"]})).status_code == 200
            return r.json()

        made = await save(["Default Risk", "Space travel"])
        assert any("Space travel" in n for n in made["notes"])
        assert await _found(c, TESS, "credit") == {"Loan ledger"}
        # An update adds topics and never takes the page out of the ones it has
        await save(["europe"], id=made["id"])
        assert await _found(c, TESS, "credit,europe") == {"Loan ledger"}


# ----------------------------------------- names of topics made in the app


async def test_a_topic_leading_only_to_hidden_pages_is_hidden_everywhere(tmp_path: Path) -> None:
    """VIC must not learn of 'quiet-deal'. SAM looks after topics and UMA can read the page filed there."""
    async with running_app(tmp_path, org_config=_org(tmp_path, None)) as (app, c):
        runtime = app.state.runtime
        store = runtime.registry.store
        await store.upsert_topic(Topic(topic_id="topic:deals", slug="deals", pref_label="Deals"))
        await store.upsert_topic(Topic(
            topic_id="topic:quiet-deal", slug="quiet-deal", pref_label="Quiet Deal", alt_labels=["Hush"],
            broader_topic_id="topic:deals", related_topic_ids=["topic:deals"]))
        await store.upsert_topic(Topic(topic_id="topic:empty", slug="empty", pref_label="Empty"))
        memo = await _page(c, "Loan memo", ["deals"])
        await store.upsert_entity(Entity(
            entity_id="hush", entity_type="concept", canonical_key="concept:hush", display_name="Secret page",
            wall_side="private_side", read_acl_groups=["unit:team-a1"], attributes={"topics": ["quiet-deal"]}))
        lake = runtime.mcp_runtime
        vic, uma = [await runtime.auth.resolve_principal(h, store=lake.store) for h in (VIC, UMA)]

        async def everything(who: dict[str, str]) -> str:
            urls = (
                "topics", "topics?include_archived=true", "topics/deals/items", "topics/deals/contents", "hierarchies", "search?q=hush",
                "entities", f"entities/{memo}", "graph?lens=topic", "wiki/pages", "viewers", "change-sets?include_direct=true",
                "history/topic/topic:deals", "history/topic/topic:deals/diff", "history/topic/topic:deals/versions/1",
            )
            return "\n".join([(await c.get(f"/api/v1/{u}", headers=who)).text for u in urls]).lower()

        async def assistant(who: Any) -> str:
            tree = await tool_wiki_structure(lake, who)
            found = [await tool_search_lake(lake, who, query=q) for q in ("quiet deal", "hush")]
            return json.dumps([tree, [f["results"] for f in found], [f["topics"] for f in found]], default=str).lower()

        for seen in (await everything(VIC), await assistant(vic)):
            leaks = [seen[max(0, m.start() - 150) : m.end() + 40] for m in re.finditer("quiet|topic:empty", seen)]
            assert leaks == []
        assert "quiet" in await everything(UMA) and "quiet" in await assistant(uma)
        # Its stewards see it as they would an empty one: listed, with nothing in it
        steward = {t["slug"]: t for t in (await c.get("/api/v1/topics", headers=SAM)).json()["topics"]}
        assert {"quiet-deal", "empty"} <= set(steward) and steward["quiet-deal"]["item_count"] == steward["empty"]["item_count"] == 0

        # Asking for it by name answers the same as asking for one that does not exist
        async def answers(slug: str) -> list[tuple[int, str]]:
            ident = f"topic:{slug}"
            replies = [
                await c.get(f"/api/v1/topics/{slug}/items", headers=VIC),
                await c.get(f"/api/v1/topics/{slug}/contents", headers=VIC),
                await c.get(f"/api/v1/history/topic/{ident}", headers=VIC),
                await c.get(f"/api/v1/history/topic/{ident}/versions/1", headers=VIC),
                await c.get(f"/api/v1/history/topic/{ident}/diff", headers=VIC),
                await c.get("/api/v1/wiki/pages", headers=VIC, params={"topics": slug}),
                await c.get("/api/v1/wiki/pages", headers=VIC, params={"topic": slug}),
                await c.get("/api/v1/search", headers=VIC, params={"q": "memo", "topics": slug}),
                await c.put(f"/api/v1/filing/{memo}", headers=VIC, json={"topics": [slug]}),
                await c.patch(f"/api/v1/topics/{ident}", headers=VIC, json={"pref_label": "Mine"}),
            ]
            return [(r.status_code, r.text.replace(slug, "SLUG")) for r in replies]

        assert await answers("quiet-deal") == await answers("never-was")

        # It shows as soon as they can read something there
        await _page(c, "Open note", ["quiet-deal"])
        assert "quiet deal" in await everything(VIC)


async def test_whoever_proposed_a_topic_keeps_seeing_it(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path, None)) as (_, c):
        sent = await c.post("/api/v1/topics", headers=VIC, json={"slug": "loans", "pref_label": "Loans"})
        assert sent.status_code == 202, sent.text
        assert "Loans" not in (await c.get("/api/v1/change-sets", headers=TESS)).text
        assert (await _approve(c, SAM, sent.json()["pending_approval"])).status_code == 200
        names = {who: (await c.get("/api/v1/topics", headers=h)).text for who, h in (("vic", VIC), ("uma", UMA), ("tess", TESS))}
        assert "Loans" in names["vic"] and "Loans" not in names["uma"]
        # A team's steward on the same side sees it too, and can file the first page there
        assert "Loans" in names["tess"]
        await _page(c, "First loan", ["loans"], unit="team-a1", by=TESS, approver=TESS)


async def test_asking_for_a_hidden_topic_does_not_show_it(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path, None)) as (app, c):
        store = app.state.runtime.registry.store
        await store.upsert_topic(Topic(topic_id="topic:quiet-deal", slug="quiet-deal", pref_label="Hush Hush", description="Secret"))
        asked = []
        for ident in ("topic:quiet-deal", "topic:other"):
            r = await c.post("/api/v1/change-sets", headers=VIC, json={"title": "New", "items": [{
                "record_type": "topic", "op": "upsert", "record_id": ident, "payload": {"slug": "quiet-deal", "pref_label": "Mine"}}]})
            assert r.status_code == 201, r.text
            asked.append(r.json()["change_set"])
        for who in (VIC, TESS):
            for url in ("topics", "hierarchies", "change-sets", "history/topic/topic:quiet-deal", f"change-sets/{asked[0]['change_id']}"):
                seen = (await c.get(f"/api/v1/{url}", headers=who)).text
                assert "Hush" not in seen and "Secret" not in seen, url
        # Neither can be approved over the one that is there
        for cs in asked:
            assert (await _approve(c, SAM, cs)).status_code == 409
        assert (await store.all_topics())[0].pref_label != "Mine" and "Hush" not in (await c.get("/api/v1/topics", headers=VIC)).text


async def test_archiving_a_topic_in_the_app_ends_what_was_shared_through_it(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path, None)) as (app, c):
        await app.state.runtime.registry.store.upsert_topic(Topic(topic_id="topic:loans", slug="loans", pref_label="Loans"))
        await _page(c, "Loan memo", ["loans"])
        await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:loans")
        assert "Loan memo" in (await c.get("/api/v1/entities", headers=GUEST)).text
        for status in ("archived", "active"):
            r = await c.patch("/api/v1/topics/topic:loans", headers=SAM, json={"status": status})
            if r.status_code == 202:
                r = await _approve(c, SAM, r.json()["pending_approval"])
            assert r.status_code == 200, r.text
            assert (await c.get("/api/v1/entities", headers=GUEST)).status_code == 403


async def test_a_topic_that_joins_another_does_not_open_the_other(tmp_path: Path) -> None:
    joined = _nodes({"id": "credit", "label": "Credit", "former_ids": ["pricing", "covenants"]}, {"id": "people", "label": "People"})
    both = _nodes({"id": "terms", "label": "Terms", "former_ids": ["pricing", "covenants"]}, *TREES["topics"]["nodes"][1:], {"id": "credit", "label": "Credit"})
    for n, trees in enumerate((joined, both)):
        home = tmp_path / str(n)
        home.mkdir()
        async with running_app(home, org_config=_org(home)) as (_, c):
            await _page(c, "Price sheet", ["pricing"])
            await _page(c, "Loan memo", ["credit"])
            await _page(c, "Covenant note", ["covenants"])
            await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:pricing")
            assert (await c.get("/api/v1/entities", headers=GUEST)).status_code == 200
        async with running_app(home, org_config=_org(home, trees)) as (_, c):
            assert (await c.get("/api/v1/entities", headers=GUEST)).status_code == 403
            assert "Price sheet" in await _found(c, SAM, "credit" if n == 0 else "terms")


async def test_filing_a_firm_wide_guide_needs_a_firm_steward(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (app, c):
        await app.state.runtime.registry.store.upsert_knowledge_item(KnowledgeItem(
            item_id="g", slug="how-to", display_name="How to", knowledge_kind="skill_procedure", source_path="g.md", body_markdown="Steps", read_acl_groups=["firm-all"],
            write_acl_groups=["unit:team-a1:stewards"], owner_group="unit:team-a1:stewards"))
        out = []
        for payload in ({"body_markdown": "Better steps"}, {"topics": ["pricing"]}):
            r = await c.post("/api/v1/change-sets", headers=TESS, json={"title": "Edit", "items": [{
                "record_type": "knowledge_item", "op": "upsert", "record_id": "g", "payload": payload}]})
            assert r.status_code == 201, r.text
            out.append(r.json()["change_set"])
        assert out[0]["status"] == "merged" and out[1]["status"] == "proposed"
        assert (await _approve(c, TESS, out[1])).status_code == 403


# ----------------------------------------------- found by the access review


async def test_a_topic_name_written_before_the_topic_existed_is_not_a_filing(tmp_path: Path) -> None:
    """An old page can list a topic it was never filed under. Editing the page must not file it."""
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (app, c):
        store = app.state.runtime.registry.store
        await store.upsert_entity(Entity(
            entity_id="old", entity_type="concept", canonical_key="concept:old", display_name="Old page", read_acl_groups=["firm-all"],
            write_acl_groups=["unit:team-a1:stewards"], attributes={"topics": ["later", "nowhere"], "note": "x"}))
        await store.upsert_topic(Topic(topic_id="topic:later", slug="later", pref_label="Later", managed=True))
        await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:later")

        async def edit(**attributes: Any) -> dict[str, Any]:
            r = await c.post("/api/v1/change-sets", headers=TESS, json={"title": "Edit", "items": [{
                "record_type": "entity", "op": "upsert", "record_id": "old",
                "payload": {"description": f"Now {len(attributes)}", **({"attributes": attributes} if attributes else {})}}]})
            assert r.status_code == 201, r.text
            return r.json()["change_set"]

        # Sent back whole, or left out: a harmless edit goes through and files nothing
        for sent in ({"topics": ["later", "nowhere"], "note": "y"}, {}):
            assert (await edit(**sent))["status"] == "merged"
            assert (await c.get("/api/v1/entities/concept:old", headers=GUEST)).status_code == 404
        # Really filing it is for a firm steward
        asked = await edit(topics=["later"])
        assert asked["status"] == "proposed" and (await _approve(c, TESS, asked)).status_code == 403
        assert (await _approve(c, SAM, asked)).status_code == 200
        assert (await c.get("/api/v1/entities/concept:old", headers=GUEST)).status_code == 200


async def test_the_first_filing_shows_what_it_takes_the_page_out_of(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (app, c):
        store = app.state.runtime.registry.store
        key = await _page(c, "Loan memo", [])
        page = await store.get_entity_raw(key)
        await store.upsert_entity(page.model_copy(update={"attributes": {k: v for k, v in page.attributes.items() if k != "topics"}}))
        await store.attach_topic(TopicAttachment(attachment_id="a", topic_id="topic:pricing", target_type="entity", target_id=page.entity_id))
        r = await c.put(f"/api/v1/filing/{key}", headers=VIC, json={"topics": ["credit"]})
        assert {"op": "delete", "text": "pricing"} in r.json()["change_set"]["items"][0]["redline"]


async def test_pages_and_viewers_under_an_old_id_still_hold_a_topic(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        await _page(c, "Price sheet", ["pricing"])
    renamed = _nodes({"id": "credit", "label": "Credit"}, {"id": "people", "label": "People"}, {"id": "rates", "label": "Rates", "former_ids": ["pricing"]})
    async with running_app(tmp_path, org_config=_org(tmp_path, renamed)):
        pass
    with pytest.raises(HierarchyError, match="'rates' .* 1 pages or guides"):
        async with running_app(tmp_path, org_config=_org(tmp_path, _nodes({"id": "credit", "label": "Credit"}))):
            pass


async def test_retiring_a_topic_ends_what_was_shared_through_it(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        await _page(c, "Price sheet", ["pricing"])
        await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:pricing")
        assert "Price sheet" in (await c.get("/api/v1/entities", headers=GUEST)).text
    gone = _nodes({"id": "credit", "label": "Credit"}, {"id": "pricing", "label": "Pricing", "status": "retired"})
    async with running_app(tmp_path, org_config=_org(tmp_path, gone)) as (_, c):
        viewers = (await c.get("/api/v1/viewers", headers=SAM)).json()
        assert viewers["assignments"] == [] and "topic:pricing" not in json.dumps(viewers)
        assert (await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:pricing")).status_code == 422
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        assert (await c.get("/api/v1/entities", headers=GUEST)).status_code == 403


async def test_removing_the_section_keeps_every_topic_in_view(tmp_path: Path) -> None:
    async with running_app(tmp_path, org_config=_org(tmp_path)) as (_, c):
        await _page(c, "Loan memo", ["credit", "europe"])
    async with running_app(tmp_path, org_config=_org(tmp_path, None)) as (_, c):
        seen = await _trees(c, SAM)
        assert {"credit", "europe", "asia"} <= set(seen) and {t["hierarchy"] for t in seen.values()} == {"topics"}


def test_reserved_names_depth_and_line_breaks() -> None:
    with pytest.raises(HierarchyError, match="kept for topics made in the app"):
        Hierarchies.from_dict({"other": {"nodes": [{"id": "a", "label": "A"}]}})
    deep: dict[str, Any] = {"id": "n0", "label": "N"}
    for n in range(1, 400):
        deep = {"id": f"n{n}", "label": "N", "children": [deep]}
    with pytest.raises(HierarchyError, match="10 levels deep"):
        Hierarchies.from_dict(_nodes(deep))
    assert Topic(topic_id="topic:a", slug="a", pref_label="A\n- topic:b: B").pref_label == "A - topic:b: B"
