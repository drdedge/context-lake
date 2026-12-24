"""End-to-end acceptance of agent-driven curation, in process (portal SSO for people, PATs for assistants).

A synthetic org: the Rates team (Hana steward; Ari, Bea and Cy analysts) in the Markets business unit
(Gil steward), all public side. Assistants act through the MCP tools with personal access tokens;
people act through the SSO REST surface the web app uses.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from test_acceptance_layers import running
from test_mcp_curation import Mcp

pytestmark = pytest.mark.asyncio

SLUG = "owner/ecl"
D = "@halden.example"
ARI, BEA, CY, HANA, GIL, FERN = (f"{n}{D}" for n in ("ari.cole", "bea.lund", "cy.moss", "hana.ito", "gil.santos", "fern.okafor"))
TEAM, BU = "team-rates", "bu-markets"

ORG = f"""
firm: {{id: firm, name: Halden Partners, stewards: [{FERN}]}}
units:
  - {{id: {BU}, kind: bu, parent: firm, name: Markets, stewards: [{GIL}]}}
  - {{id: {TEAM}, kind: team, parent: {BU}, name: Rates, stewards: [{HANA}], members: [{HANA}, {ARI}, {BEA}, {CY}]}}
identities:
""" + "".join(f"  - {{email: {e}, display_name: {e.split('@')[0].replace('.', ' ').title()}, wall_side: public_side}}\n" for e in (ARI, BEA, CY, HANA, GIL, FERN))

# Ari's notes; Bea and Cy hold similar ones, worded differently ("each morning", "daily", "always")
CURVE = "The rates desk publishes the curve snapshot to the shared drive by 08:30 London time"
CURVE_BEA = "Rates desk publishes the curve snapshot to the shared drive by 08:30 London time each morning"
CURVE_CY = "The rates desk publishes its curve snapshot to the shared drive by 08:30 London time daily"
SWAPS = "Swap rate quotes in client packs use two decimal places"
SWAPS_BEA = "Swap rate quotes in client packs always use two decimal places"
SWAPS_CY = "Client packs: swap rate quotes use two decimal places"
LEAVER = "Bea is leaving the firm next month, so Cy owns the curve snapshot"
PREF = "I prefer short bullet summaries in the morning"


def fb(email: str) -> dict[str, str]:
    return {"X-Portal-Email": email, "X-Portal-User": email.split("@")[0], "X-Portal-App": SLUG}


async def pat(c, email: str) -> Mcp:
    r = await c.post("/api/v1/tokens", headers=fb(email), json={"name": "laptop"})
    assert r.status_code == 201, r.text
    return Mcp(c, r.json()["token"])


async def inbox(c, email: str, role: str = "mine") -> dict[str, Any]:
    r = await c.get(f"/api/v1/curation/inbox?role={role}", headers=fb(email))
    assert r.status_code == 200, r.text
    return r.json()


async def layers_md(c, email: str) -> str:
    r = await c.get("/api/v1/layers/me/claude.md", headers=fb(email))
    assert r.status_code == 200, r.text
    return r.text


@pytest.mark.usefixtures("direct_changes")
async def test_agent_driven_curation_end_to_end(tmp_path: Path) -> None:
    (tmp_path / "org.yaml").write_text(ORG, encoding="utf-8")
    async with running(tmp_path) as (app, c):
        ari, bea, cy, hana = [await pat(c, e) for e in (ARI, BEA, CY, HANA)]

        # 1. notes, as assistants would capture them
        mine = {}
        for key, content, mtype in (("curve", CURVE, "project"), ("swaps", SWAPS, "feedback"),
                                    ("handover", LEAVER, "project"), ("style", PREF, "user")):
            mine[key] = (await ari.call("remember", key=key, content=content, memory_type=mtype))["memory"]["memory_id"]
        for who, curve, swaps in ((bea, CURVE_BEA, SWAPS_BEA), (cy, CURVE_CY, SWAPS_CY)):
            await who.call("remember", key="curve", content=curve, memory_type="reference")
            await who.call("remember", key="swaps", content=swaps, memory_type="feedback")
            await who.call("remember", key="style", content=PREF, memory_type="user")
            await who.call("remember", key="handover", content=LEAVER, memory_type="project")

        # 2. a steward re-runs curation; members may not
        assert (await c.post("/api/v1/curation/run", headers=fb(ARI))).status_code == 403
        run = await c.post("/api/v1/curation/run", headers=fb(HANA))
        assert run.status_code == 200 and run.json()["total"] >= 1, run.text

        # 3. Ari's inbox: promote suggestions with a count only; nothing about who or what teammates wrote
        box = await inbox(c, ARI)
        raw = json.dumps(box).lower()
        # "bea" is matched as a whole word because random hex record ids can contain those letters.
        assert not re.search(r"\bbea\b", raw), "bea"
        for leak in ("cy.moss", "cy moss", "hana", "each morning", "daily", "always use", "client packs:"):
            assert leak not in raw, leak
        promos = [s for s in box["suggestions"] if s["kind"] == "promote_corroborated"]
        by_memory = {s["source_refs"][0]["id"]: s for s in promos}
        assert set(by_memory) == {mine["curve"], mine["swaps"]}
        curve_sug = by_memory[mine["curve"]]
        assert "2 teammates hold a similar note" in curve_sug["summary"] and "corroborators:2" in curve_sug["reason_codes"]
        # the leaver note and the personal preference are never suggested, in any form
        referenced = {r["id"] for s in box["suggestions"] for r in s.get("source_refs", [])}
        assert mine["handover"] not in referenced and mine["style"] not in referenced
        assert LEAVER.lower() not in raw and PREF.lower() not in raw

        # 4. Ari's assistant promotes the corroborated fact: auto-merged, stewards notified
        args = dict(curve_sug["next_call"]["args"])
        assert curve_sug["next_call"]["tool"] == "promote" and args["channel"] == "fact" and args["target_unit"] == TEAM
        out = await ari.call("promote", **args)
        assert out["outcome"] == "auto_merged" and out["rule_ids"] == ["harness-team-corroborated"], out
        assert "corroborators" not in out
        fact_cs = out["change_set_id"]
        found = await bea.call("search", query="curve snapshot shared drive", layer="team", kind="claim")
        assert [r["snippet"] for r in found["results"]] == [CURVE]

        # 5. the team steward's inbox lists the auto-merge; the steward reverts it in the web (REST)
        stew = await inbox(c, HANA, role="steward")
        merged = [n for n in stew["recent_auto_merges"] if n["change_set_id"] == fact_cs]
        assert len(merged) == 1 and not merged[0]["reverted_by_change_id"]
        assert merged[0]["web_url"].endswith(f"#/inbox/{fact_cs}")
        assert "2 teammates" not in json.dumps(stew)  # stewards never see corroboration
        rv = await c.post(f"/api/v1/change-sets/{fact_cs}/revert", headers=fb(HANA), json={"reason": "Not a team fact yet"})
        assert rv.status_code == 201, rv.text
        assert (await bea.call("search", query="curve snapshot shared drive", layer="team", kind="claim"))["results"] == []
        stew = await inbox(c, HANA, role="steward")
        assert next(n for n in stew["recent_auto_merges"] if n["change_set_id"] == fact_cs)["reverted_by_change_id"]

        # 6. a corroborated convention is a directive: it waits for the steward, who approves it in the
        #    web inbox; it then reaches every teammate's layers.md, and a revert removes it again
        swaps = by_memory[mine["swaps"]]
        assert swaps["next_call"]["args"]["channel"] == "directive"
        d = await ari.call("promote", **swaps["next_call"]["args"])
        assert d["outcome"] == "awaiting" and d["approvers"] == [f"unit:{TEAM}:stewards"]
        refused = await hana.call("decide", id=d["change_set_id"], decision="approve")
        assert refused["status"] == "proposed" and refused["web_url"].endswith(f"#/inbox/{d['change_set_id']}")
        waiting = await inbox(c, HANA, role="steward")
        item = next(a for a in waiting["awaiting_approval"] if a["change_set_id"] == d["change_set_id"])
        assert item["can_approve"] and item["approve_via"] == "web"
        ok = await c.post(f"/api/v1/change-sets/{d['change_set_id']}/approve", headers=fb(HANA), json={})
        assert ok.status_code == 200 and ok.json()["change_set"]["status"] == "merged", ok.text
        for who in (ARI, BEA, CY):
            assert SWAPS in await layers_md(c, who)
        assert SWAPS not in await layers_md(c, GIL)  # not on the team

        # 7. BU promotion of that team claim by the team steward's assistant: awaiting, decide gives a web link
        claim_id = (await hana.call("search", query="swap rate quotes decimal", layer="team", kind="claim"))["results"][0]["id"]
        up = await hana.call("promote", source_id=claim_id, target_unit=BU, channel="directive", statement=SWAPS,
                             rationale="Every Markets team quotes swaps this way")
        assert up["outcome"] == "awaiting" and f"unit:{BU}:stewards" in up["approvers"]
        dec = await hana.call("decide", id=up["change_set_id"], decision="approve")
        assert dec["status"] == "proposed" and dec["refused"] and dec["web_url"].endswith(f"#/inbox/{up['change_set_id']}")
        assert SWAPS not in (await layers_md(c, GIL))

        rv = await c.post(f"/api/v1/change-sets/{d['change_set_id']}/revert", headers=fb(HANA), json={"reason": "Undo"})
        assert rv.status_code == 201, rv.text
        for who in (ARI, BEA, CY):
            assert SWAPS not in await layers_md(c, who)

        # 8. the leaver note cannot be promoted, by suggestion or by hand
        bad = await ari.call("promote", source_id=mine["handover"], target_unit=TEAM, channel="fact",
                             statement=LEAVER, rationale="Handover")
        assert bad["outcome"] == "rejected" and any("leaver" in r for r in bad["reasons"]) and "change_set_id" not in bad
        # and a personal preference (memory_type user) is never promotable
        pref = await ari.call("promote", source_id=mine["style"], target_unit=TEAM, channel="fact",
                              statement=PREF, rationale="Style")
        assert pref["outcome"] == "rejected"
