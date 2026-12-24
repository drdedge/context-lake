"""What someone who looks after a team or topic is shown, how they answer it, and the page an assistant is sent to first."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest
from context_core.exceptions import NotFoundError, ValidationError
from context_core.domain_work import domain_work
from context_core.models import Entity, TopicAttachment
from curation_helpers import CLAIRE, DEVON, ELENA, MARCUS, RACHEL, principal, seed_claim
from test_mcp_curation import JORDAN, RILEY, TEAM, fb, pat, running
from test_proposals import approve as approve_proposal
from test_proposals import change_set, file, see, states
from test_records import SOP, SOURCE, env, save, share  # noqa: F401  (env is a fixture)

pytestmark = pytest.mark.asyncio


async def work(app: Any, who: dict[str, str], about: str, **args: Any) -> dict[str, Any]:
    return await domain_work(app.state.runtime.mcp_runtime, await principal(app, who), about=about, **args)


def words(found: dict[str, Any]) -> str:
    return json.dumps(found, default=str)


async def test_a_team_sees_its_gaps_and_contradictions(env: Any) -> None:  # noqa: F811
    app, client = env
    await share(client, ELENA, RACHEL, "sop", {k: v for k, v in SOP.items() if k != "questions"}, layer="team-a1")
    await seed_claim(app, "team-a1", "Always send the draft to compliance before the desk")
    await seed_claim(app, "team-a1", "Never send the draft to compliance before the desk")
    await seed_claim(app, "team-a1", "The steps are on [[system:gone-away|the old tool]]")
    found = await work(app, CLAIRE, "team-a1")
    assert found["about"] == {"id": "team-a1", "is": "team", "name": "Team Alpha"}
    assert {"contradiction", "broken_link", "missing_page"} <= set(found["counts"]) and found["total"] == sum(found["counts"].values())
    assert "Administrator NAV pack" in words([i for i in found["items"] if i["kind"] == "missing_page"])
    clash = next(i for i in found["items"] if i["kind"] == "contradiction")
    assert len(clash["evidence"]) == 2 and clash["page"]["is"] == "fact"
    few = await work(app, CLAIRE, "unit:team-a1", limit=3)
    assert len({i["kind"] for i in few["items"]}) == 3 and few["total"] == found["total"]  # a mix, not three of one kind


async def test_a_later_round_passes_over_what_was_seen(env: Any) -> None:  # noqa: F811
    app, _ = env
    for n, w in enumerate(("Alpha tape", "Weekly note", "Desk rota", "Fee table", "Holiday list")):
        await seed_claim(app, "team-a1", f"{w} is described in [[system:gone-{n}]]")
    first, second = await work(app, ELENA, "team-a1", limit=2), await work(app, ELENA, "team-a1", limit=2, offset=2)
    ids = [(i["kind"], i["summary"], str(i.get("related"))) for i in first["items"] + second["items"]]
    assert len(set(ids)) == 4 and first["total"] == second["total"]


async def test_adding_replaces_nothing_in_the_persons_records_or_the_teams(tmp_path: Path) -> None:
    full = {"name": "Ledgerline", "summary": "Loan records", "owner": "Fund Operations", "access": "Ask the service desk"}
    async with running(tmp_path) as (_, c):
        async def saved(who: str, to: str) -> dict[str, Any]:
            rows = (await c.get("/api/v1/records", headers=fb(who))).json()["items"]
            return next(r["record"] for r in rows if (r["layer"] == "me") == (to == "personal"))

        for to in ("personal", TEAM):
            def item(fields: dict[str, Any], **more: Any) -> dict[str, Any]:
                return {"key": "l", "kind": "system", "to": to, "fields": fields, **more}

            async def through(it: dict[str, Any], edited: dict[str, Any] | None = None) -> None:
                filed = await file(c, RILEY, it, skill=f"s-{to}")
                assert states(filed) == {"l": "ready"}, filed
                seen = await see(c, RILEY, filed["proposal_id"])
                body = {"version": seen["version"], "items": [{"key": "l", "include": True} | ({"fields": seen["items"][0]["fields"] | edited} if edited else {})]}
                r = await c.post(f"/api/v1/proposals/{filed['proposal_id']}/approve", headers=fb(RILEY), json=body)
                assert r.status_code == 200, r.text
                if cid := (await see(c, RILEY, filed["proposal_id"]))["items"][0].get("change_set_id"):
                    await c.post(f"/api/v1/change-sets/{cid}/approve", headers=fb(JORDAN), json={})

            await through(item(full))
            await through(item({"name": "Ledgerline", "summary": "Other words", "url": "https://ledgerline.example"}, add=True))
            now = await saved(RILEY, to)
            assert (now["summary"], now["owner"], now["url"]) == ("Loan records", "Fund Operations", "https://ledgerline.example")
            again = await file(c, RILEY, item({"name": "Ledgerline", "summary": "More"}, add=True), skill=f"s-{to}")
            assert states(again) == {"l": "refused"}  # it says nothing new
            # What the person writes on the page is what is saved
            await through(item({"name": "Ledgerline", "also_called": ["LL"]}, add=True), {"summary": "My own words"})
            assert (await saved(RILEY, to))["summary"] == "My own words"


async def test_adding_never_touches_a_procedure(tmp_path: Path) -> None:
    sop = {"key": "s", "kind": "sop", "fields": {"name": "Monthly report", "summary": "Tells investors", "steps": [{"do": "Fill in the template"}]}}
    async with running(tmp_path) as (_, c):
        filed = await file(c, RILEY, sop | {"add": True})
        assert (await approve_proposal(c, RILEY, filed["proposal_id"])).status_code == 200
        again = await file(c, RILEY, sop | {"add": True, "fields": sop["fields"] | {"steps": [{"do": "Something else"}]}})
        assert states(again) == {"s": "refused"} and "page=" in str(again["items"][0]["reasons"])


async def test_other_teams_and_the_other_side_stay_out(env: Any) -> None:  # noqa: F811
    app, _ = env
    await seed_claim(app, "team-a2", "CANARY the other team links to [[system:gone-away]]")
    store = app.state.runtime.registry.store
    await store.upsert_entity(Entity(
        entity_id="ent-canary", entity_type="concept", canonical_key="concept:canary", display_name="CANARY deal",
        description="See [[system:gone-away]]", wall_side="private_side", read_acl_groups=["unit:team-a1"],
    ))
    assert "CANARY" not in words(await work(app, ELENA, "team-a1"))
    assert "CANARY" in words(await work(app, DEVON, "team-a1"))  # the same team, on the private side
    assert "CANARY" in words(await work(app, MARCUS, "team-a2"))
    said = []
    for about in ("team-a2", "no-such-team", "topic:no-such-topic"):
        with pytest.raises(NotFoundError) as refused:
            await work(app, ELENA, about)
        said.append(str(refused.value))
    assert len(set(said)) == 1  # nobody learns that another team is there
    with pytest.raises(ValidationError):
        await work(app, ELENA, " ")


async def test_a_topic_covers_the_pages_filed_under_it(env: Any) -> None:  # noqa: F811
    app, _ = env
    store = app.state.runtime.registry.store
    topic = (await store.list_topics(principal=await principal(app, ELENA)))[0]
    for name in ("filed", "loose"):
        await store.upsert_entity(Entity(
            entity_id=f"ent-{name}", entity_type="concept", canonical_key=f"concept:{name}", display_name=f"The {name} page",
            description=f"See [[system:gone-{name}]]", wall_side="public_side", read_acl_groups=["firm-all"],
        ))
    await store.attach_topic(TopicAttachment(attachment_id="a-1", topic_id=topic.topic_id, target_type="entity", target_id="ent-filed"))
    found = await work(app, ELENA, f"topic:{topic.slug}", limit=25)
    assert found["about"]["is"] == "topic" and "gone-filed" in words(found) and "gone-loose" not in words(found)


async def test_open_questions_are_the_persons_own(env: Any) -> None:  # noqa: F811
    app, client = env
    assert (await save(client, ELENA, "sop", SOP)).status_code == 201
    mine = await work(app, ELENA, "team-a1")
    assert mine["items"][0]["kind"] == "open_question" and mine["items"][0]["summary"] == SOP["questions"][0]
    assert "open_question" not in (await work(app, RACHEL, "team-a1"))["counts"]  # not even for the steward


async def test_an_outside_viewer_gets_no_work(tmp_path: Path) -> None:
    from context_api.deps import _VIEWER_READS

    assert "/agent/v1/domain-work" not in _VIEWER_READS and "/agent/v1/skills.zip" not in _VIEWER_READS


async def test_an_answer_rewrites_a_procedure_and_still_needs_the_steward(tmp_path: Path) -> None:
    first = {"key": "s", "kind": "sop", "to": TEAM, "fields": {"name": "Monthly report", "summary": "Tells investors how it went", "steps": [{"do": "Fill in the template"}]}}
    async with running(tmp_path) as (_, c):
        async def through(who: str, item: dict[str, Any]) -> dict[str, Any]:
            filed = await file(c, who, item)
            assert states(filed) == {"s": "ready"}, filed
            assert (await approve_proposal(c, who, filed["proposal_id"])).status_code == 200
            return (await see(c, who, filed["proposal_id"]))["items"][0]

        async def decide(cid: str) -> int:
            return (await c.post(f"/api/v1/change-sets/{cid}/approve", headers=fb(JORDAN), json={})).status_code

        done = await through(RILEY, first)
        assert await decide(done["change_set_id"]) == 200
        page = next(r["id"] for r in (await c.get("/api/v1/records", headers=fb(RILEY))).json()["items"])
        better = first | {"page": page, "fields": first["fields"] | {"steps": [{"do": "Fill in the template"}, {"do": "Send it to compliance"}]}}
        done = await through(RILEY, better)
        assert done["status"] == "waiting_for_steward"
        assert (await change_set(c, RILEY, done["change_set_id"]))["status"] == "proposed"
        assert await decide(done["change_set_id"]) == 200
        rows = (await c.get("/api/v1/records", headers=fb(RILEY))).json()["items"]
        assert [(r["id"], len(r["record"]["steps"])) for r in rows] == [(page, 2)]  # rewritten, not a second page
        wrong = await file(c, RILEY, better | {"page": "sop:not-there"})
        assert states(wrong) == {"s": "refused"}


async def test_the_instructions_and_skills_need_a_token_and_hold_nothing_about_the_firm(tmp_path: Path) -> None:
    async with running(tmp_path) as (_, c):
        bearer = {"Authorization": f"Bearer {await pat(c, RILEY)}"}
        for name in ("contribute.txt", "librarian.txt", "skills.zip"):
            for nobody in ({}, fb(RILEY), {"Authorization": "Bearer ecl_madeupmadeupmadeupmadeup"}):
                refused = await c.get(f"/agent/v1/{name}", headers=nobody)
                assert refused.status_code == 401 and "OWNER" not in refused.text
        for name in ("contribute", "librarian"):
            r = await c.get(f"/agent/v1/{name}.txt", headers=bearer)
            assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
            assert r.text.startswith((Path(__file__).parents[1] / "plugin/start" / f"{name}.txt").read_text(encoding="utf-8").strip())
            assert "meridian" not in r.text.lower()
        r = await c.get("/agent/v1/skills.zip", headers=bearer)
        assert r.status_code == 200
    held = zipfile.ZipFile(io.BytesIO(r.content))
    assert {n.split("/")[1] for n in held.namelist()} == {"LICENSE", "ecl-baseline", "ecl-contribute", "ecl-librarian"}
    held.extractall(tmp_path / "got")
    done = subprocess.run(
        [sys.executable, "-I", str(tmp_path / "got/skills/ecl-contribute/scripts/contribute.py"), "setup", "--own-domain", "meridian.example"],
        env=os.environ | {"ECL_CONTRIBUTE_DIR": str(tmp_path / "kept")}, capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 0, done.stderr
