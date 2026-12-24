"""What the wiki's screens ask the server for: guides to read, changes a person sent, and where a figure is kept."""

from __future__ import annotations

from typing import Any

import json
import pytest
from curation_helpers import DAVID, DEVON, ELENA, MARCUS, RACHEL, install_org

from context_core.models import KnowledgeItem
from context_core.records import figures_named
from context_query.retrieval import without_filler

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def env(api_app: Any, api_client: Any) -> Any:
    await install_org(api_app)
    return api_app, api_client


async def _guide(app: Any, item_id: str, **more: Any) -> None:
    fields = {"knowledge_kind": "domain_knowledge", "display_name": "Zircon guide", "body_markdown": "# Zircon guide\n\nRead me.",
              "owner_group": "fund-stewards", "read_acl_groups": ["firm-all"], "write_acl_groups": ["fund-stewards"], "source_path": "test", **more}
    await app.state.runtime.registry.store._inner.upsert_knowledge_item(KnowledgeItem(item_id=item_id, slug=item_id.replace(":", "-"), **fields))


async def test_a_guide_opens_only_for_people_who_may_read_it(env: Any) -> None:
    app, client = env
    await _guide(app, "kf:zircon")
    await _guide(app, "kf:zircon-private", wall_side="private_side")
    await _guide(app, "kf:zircon-team", read_acl_groups=["unit:team-a2"])
    await _guide(app, "kf:zircon-template", knowledge_kind="page_template")
    r = await client.get("/api/v1/guides/kf:zircon", headers=ELENA)
    assert r.status_code == 200 and r.json()["guide"]["markdown"].endswith("Read me.")
    missing = await client.get("/api/v1/guides/kf:no-such-guide", headers=ELENA)
    assert missing.status_code == 404
    for hidden in ("kf:zircon-private", "kf:zircon-team", "kf:zircon-template"):
        r = await client.get(f"/api/v1/guides/{hidden}", headers=ELENA)
        assert (r.status_code, r.json()) == (404, missing.json()), hidden
    assert (await client.get("/api/v1/guides/kf:zircon-private", headers=DEVON)).status_code == 200
    assert (await client.get("/api/v1/guides/kf:zircon-team", headers=MARCUS)).status_code == 200


async def test_a_person_finds_what_they_sent_and_why_it_was_turned_down(env: Any) -> None:
    _, client = env
    body = {"title": "Zircon", "items": [{"record_type": "entity", "op": "upsert", "payload": {
        "entity_id": "ent:zircon", "entity_type": "issuer", "canonical_key": "issuer:zircon", "display_name": "Zircon",
        "read_acl_groups": ["unit:team-a1"]}}]}
    sent = (await client.post("/api/v1/change-sets", headers=ELENA, json=body)).json()["change_set"]
    url = "/api/v1/change-sets?mine=true&status=proposed,rejected"

    async def mine(who: dict[str, str]) -> list[dict[str, Any]]:
        return [c for c in (await client.get(url, headers=who)).json()["change_sets"] if c["change_id"] == sent["change_id"]]

    assert [c["status"] for c in await mine(ELENA)] == ["proposed"]
    assert await mine(RACHEL) == [], "someone else's change is not mine"
    r = await client.post(f"/api/v1/change-sets/{sent['change_id']}/reject", headers=RACHEL, json={"comment": "We have a page for this"})
    assert r.status_code == 200, r.text
    (row,) = await mine(ELENA)
    assert row["status"] == "rejected" and row["approvals"][0]["comment"] == "We have a page for this"


async def test_searching_for_a_figure_finds_where_it_is_kept_first(env: Any) -> None:
    app, client = env
    for query in ("AUM", "fund aum", "assets under management"):
        hits = (await client.get("/api/v1/search", headers=MARCUS, params={"q": query})).json()["hits"]
        assert hits[0]["canonical_key"] == "src:admin-feed", query
        assert hits[0]["subtitle"] == "Holds Fund AUM"
    page = await app.state.runtime.registry.store.get_entity_raw("ent:src-admin-feed")
    assert figures_named(page, " ") == figures_named(page, "zircon") == []


async def test_searching_never_offers_a_wiki_template(env: Any) -> None:
    app, client = env
    await _guide(app, "kf:page-template-zircon", knowledge_kind="page_template", display_name="Zircon template")
    for q in ("Zircon", "Zircon template"):  # the second may find other pages about templates
        hits = (await client.get("/api/v1/search", headers=DAVID, params={"q": q})).json()["hits"]
        assert "zircon" not in json.dumps([{**h, "matched": []} for h in hits]).lower()
    assert (await client.get("/api/v1/search", headers=DAVID, params={"q": "Zircon"})).json()["hits"] == []


@pytest.mark.parametrize(("asked", "about"), [("what is our AUM?", "AUM"), ("AUM", ""), ("covenant review", ""), ("what is it", ""), ("where", "")])
async def test_a_question_is_searched_by_what_it_is_about(asked: str, about: str) -> None:
    assert without_filler(asked) == about
