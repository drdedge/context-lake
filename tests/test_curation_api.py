"""Curation REST surface: inbox, suggestion actions, steward re-run, corrections, promotions outcome."""

from __future__ import annotations

import pytest
from curation_helpers import CLAIRE, ELENA, MARCUS, RACHEL, inbox, install_org, remember, seed_claim

pytestmark = pytest.mark.asyncio

NOTE = "Always report IRR to one decimal place"


@pytest.fixture
async def env(api_app, api_client):
    await install_org(api_app)
    return api_app, api_client


async def test_inbox_shape_and_roles(env):
    _, client = env
    await remember(client, ELENA, "fmt", NOTE)
    box = await inbox(client, ELENA)
    assert set(box) >= {"suggestions", "awaiting_approval", "conflicts", "recent_auto_merges"}
    s = box["suggestions"][0]
    assert set(s) >= {"id", "kind", "summary", "reason_codes", "score", "source_refs", "next_call"}
    # Elena stewards nothing: the steward view is empty, not an error
    stew = await inbox(client, ELENA, role="steward")
    assert stew["suggestions"] == [] and stew["awaiting_approval"] == []
    bad = await client.get("/api/v1/curation/inbox?role=boss", headers=ELENA)
    assert bad.status_code == 422


async def test_promotion_with_suggestion_id_returns_outcome_and_closes_suggestion(env):
    app, client = env
    mid = await remember(client, ELENA, "fmt", NOTE)
    sug = next(s for s in (await inbox(client, ELENA))["suggestions"] if s["kind"] == "promote_feedback")
    r = await client.post(
        "/api/v1/promotions", headers=ELENA,
        json={"source": {"kind": "memory", "id": mid}, "target": {"scope_type": "team", "scope_id": "team-a1"},
              "channel": "directive", "rationale": "Team convention", "suggestion_id": sug["id"]},
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["outcome"] == "awaiting" and body["status"] == "proposed"
    assert body["approvers"] == ["unit:team-a1:stewards"]
    assert sug["id"] not in {s["id"] for s in (await inbox(client, ELENA))["suggestions"]}
    # the steward sees it awaiting approval, marked for the web (it is a directive)
    stew = await inbox(client, RACHEL, role="steward")
    item = next(a for a in stew["awaiting_approval"] if a["change_set_id"] == body["change_set_id"])
    assert item["approve_via"] == "web" and item["web_url"].endswith(f"#/inbox/{body['change_set_id']}")
    claim = await app.state.runtime.registry.versions.approve(body["change_set_id"], await _p(app, RACHEL))
    stored = [c for c in await app.state.runtime.registry.store.query_claims(principal=await _p(app, RACHEL), scope_types=["team"]) if c.object_value == NOTE]
    assert claim.status == "merged" and stored and stored[0].provenance.suggestion_id == sug["id"]


async def _p(app, headers):
    rt = app.state.runtime
    return await rt.auth.resolve_principal(headers, store=rt.registry.store)


async def test_snooze_hides_until_expiry(env):
    _, client = env
    await remember(client, ELENA, "fmt", NOTE)
    sug = (await inbox(client, ELENA))["suggestions"][0]
    r = await client.post(f"/api/v1/curation/suggestions/{sug['id']}/snooze", headers=ELENA, json={"days": 3})
    assert r.status_code == 200 and r.json()["status"] == "snoozed" and r.json()["snooze_until"]
    assert sug["id"] not in {s["id"] for s in (await inbox(client, ELENA))["suggestions"]}
    assert (await client.post(f"/api/v1/curation/suggestions/{sug['id']}/explode", headers=ELENA)).status_code == 422


async def test_run_is_for_stewards(env):
    _, client = env
    assert (await client.post("/api/v1/curation/run", headers=ELENA)).status_code == 403
    r = await client.post("/api/v1/curation/run", headers=RACHEL)
    assert r.status_code == 200, r.text
    assert set(r.json()) >= {"created", "updated", "pruned", "total"}


async def test_corrections_endpoint(env):
    app, client = env
    claim = await seed_claim(app, "team-a1", "Send the weekly pipeline note on Mondays", channel="fact")
    sens = await client.post(
        "/api/v1/corrections", headers=CLAIRE,
        json={"claim_id": claim, "action": "correct", "new_statement": "Jo is on sick leave so Kim sends it", "rationale": "cover"},
    )
    assert sens.status_code == 422 and sens.json()["outcome"] == "rejected"
    assert any("health" in r for r in sens.json()["reasons"])
    bad = await client.post(
        "/api/v1/corrections", headers=CLAIRE, json={"claim_id": claim, "action": "demote", "target_unit": "team-a2", "rationale": "x"},
    )
    assert bad.status_code == 422
    ok = await client.post(
        "/api/v1/corrections", headers=CLAIRE,
        json={"claim_id": claim, "action": "correct", "new_statement": "Send the weekly pipeline note on Tuesdays", "rationale": "moved"},
    )
    assert ok.status_code == 202, ok.text
    assert ok.json()["outcome"] == "awaiting"
    # steward-self over REST merges at once
    own = await client.post(
        "/api/v1/corrections", headers=RACHEL, json={"claim_id": await seed_claim(app, "team-a1", "Old rule", channel="fact"), "action": "retire", "rationale": "gone"},
    )
    assert own.status_code == 202 and own.json()["outcome"] == "auto_merged"
    # a claim the caller cannot read is not found
    bu_claim = await seed_claim(app, "bu-b", "Business B rule", kind="bu")
    assert (await client.post("/api/v1/corrections", headers=CLAIRE, json={"claim_id": bu_claim, "action": "retire", "rationale": "x"})).status_code == 404


async def test_bu_demote_rest_and_harness(env):
    app, client = env
    from context_core import curation

    bu_claim = await seed_claim(app, "bu-a", "Team Bravo files the valuation pack by day ten", kind="bu")
    # Rachel cannot read Team Bravo's layer, so she cannot put a copy there
    r = await client.post(
        "/api/v1/corrections", headers=RACHEL,
        json={"claim_id": bu_claim, "action": "demote", "target_unit": "team-a2", "rationale": "Only Team Bravo"},
    )
    assert r.status_code == 403
    # Marcus's assistant: BU changes always wait for the web inbox, where he may confirm his own
    out = await curation.correct_item(
        app.state.runtime, await _p(app, MARCUS), claim_id=bu_claim, action="demote", target_unit="team-a2",
        rationale="Only Team Bravo", source="harness",
    )
    assert out["outcome"] == "awaiting"
    assert set(out["approvers"]) == {"unit:bu-a:stewards", "unit:team-a2:stewards"}
    stew = await inbox(client, MARCUS, role="steward")
    retire = next(a for a in stew["awaiting_approval"] if a["change_set_id"] == out["change_set_id"])
    assert retire["approve_via"] == "web" and retire["can_approve"] is True
    # the same demote over REST by Marcus (steward of both layers) merges at once
    bu2 = await seed_claim(app, "bu-a", "Team Bravo owns the FX hedge book", kind="bu")
    r2 = await client.post(
        "/api/v1/corrections", headers=MARCUS,
        json={"claim_id": bu2, "action": "demote", "target_unit": "team-a2", "rationale": "Only Team Bravo"},
    )
    assert r2.status_code == 202 and r2.json()["outcome"] == "auto_merged"
