"""Promotion ladder (WP3.4, WP3.5): memory -> team -> bu -> firm through steward-reviewed change sets."""

from __future__ import annotations

import hashlib

import pytest
from layers_helpers import CLAIRE, DAVID, ELENA, MARCUS, RACHEL, install_org, make_memory, promotion_body

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def env(api_app, api_client):
    org = await install_org(api_app)
    return api_app, api_client, org


async def _md(client, headers) -> str:
    r = await client.get("/api/v1/layers/me/claude.md", headers=headers)
    assert r.status_code == 200, r.text
    return r.text


async def _approve(client, headers, change_id):
    return await client.post(f"/api/v1/change-sets/{change_id}/approve", headers=headers, json={})


async def _team_claim_id(app, text: str, scope_type: str = "team") -> str:
    store = app.state.runtime.registry.store
    from context_core.models import Principal

    claims = await store.query_claims(
        principal=Principal(user_id="x", display_name="x", email="david.chen@meridian.local", groups=frozenset({"firm-all", "fund-stewards", "unit:team-a1", "unit:bu-a", "unit:firm"}), wall_side="above_the_wall", auth_mode="local_mock"),
        scope_types=[scope_type],
    )
    return next(c.claim_id for c in claims if c.object_value == text)


async def test_memory_to_team_needs_unit_steward_and_origin_is_recorded(env):
    app, client, _ = env
    text = "Quote leverage as x.x with one decimal"
    mid = await make_memory(client, ELENA, "fmt", text, memory_type="feedback")
    r = await client.post("/api/v1/promotions", headers=ELENA, json=promotion_body(mid))
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "proposed"
    assert body["approvers"] == ["unit:team-a1:stewards"]

    # nothing visible at the target until a steward merges
    assert text not in await _md(client, ELENA)
    # the proposer cannot approve; an outsider cannot either
    assert (await _approve(client, ELENA, body["change_set_id"])).status_code == 403
    assert (await _approve(client, CLAIRE, body["change_set_id"])).status_code in (403, 404)

    ok = await _approve(client, RACHEL, body["change_set_id"])
    assert ok.status_code == 200, ok.text
    assert ok.json()["change_set"]["status"] == "merged"

    assert text in await _md(client, ELENA)
    assert text in await _md(client, RACHEL)
    assert text not in await _md(client, CLAIRE)

    cid = await _team_claim_id(app, text)
    claim = await app.state.runtime.registry.store.get_claim_raw(cid)
    sha = hashlib.sha256(text.encode()).hexdigest()
    assert claim.provenance.origin_ref == f"memory:{mid}@{sha}"
    assert claim.provenance.origin_scope == "user:user:public-analyst"
    assert claim.provenance.promoted_by == "user:public-analyst"
    assert claim.epistemic_status == "convention" and claim.channel == "directive"
    assert claim.acl.read_acl_groups == ["unit:team-a1"]


async def test_fact_channel_defaults(env):
    app, client, _ = env
    mid = await make_memory(client, ELENA, "fact1", "The reporting calendar closes on day five")
    r = await client.post("/api/v1/promotions", headers=ELENA, json=promotion_body(mid, channel="fact"))
    assert r.status_code == 202, r.text
    assert (await _approve(client, RACHEL, r.json()["change_set_id"])).status_code == 200
    cid = await _team_claim_id(app, "The reporting calendar closes on day five")
    claim = await app.state.runtime.registry.store.get_claim_raw(cid)
    assert (claim.epistemic_status, claim.predicate, claim.channel) == ("approved_fact", "observation", "fact")


async def test_steward_own_promotion_auto_merges(env):
    _, client, _ = env
    mid = await make_memory(client, RACHEL, "own", "Steward-authored team convention")
    r = await client.post("/api/v1/promotions", headers=RACHEL, json=promotion_body(mid))
    assert r.status_code == 202
    assert r.json()["status"] == "merged"
    assert "Steward-authored team convention" in await _md(client, ELENA)


async def test_full_ladder_with_approvers_by_layer(env):
    app, client, _ = env
    text = "Escalate covenant breaches the same day"
    mid = await make_memory(client, RACHEL, "cov", text)
    r1 = await client.post("/api/v1/promotions", headers=RACHEL, json=promotion_body(mid))
    assert r1.json()["status"] == "merged"
    team_claim = await _team_claim_id(app, text)

    # skip a layer: team -> firm
    skip = await client.post("/api/v1/promotions", headers=RACHEL, json=promotion_body(team_claim, kind="claim", scope_type="firm", scope_id="firm"))
    assert skip.status_code == 422
    assert "bu" in skip.json()["error"]["message"]

    # a non-steward cannot propose team -> bu
    nope = await client.post("/api/v1/promotions", headers=ELENA, json=promotion_body(team_claim, kind="claim", scope_type="bu", scope_id="bu-a"))
    assert nope.status_code == 422

    # team steward proposes team -> bu; bu stewards approve
    r2 = await client.post("/api/v1/promotions", headers=RACHEL, json=promotion_body(team_claim, kind="claim", scope_type="bu", scope_id="bu-a"))
    assert r2.status_code == 202, r2.text
    assert r2.json()["status"] == "proposed"
    assert r2.json()["approvers"] == ["unit:bu-a:stewards"]
    assert (await _approve(client, RACHEL, r2.json()["change_set_id"])).status_code == 403
    assert (await _approve(client, MARCUS, r2.json()["change_set_id"])).status_code == 200
    bu_claim = await _team_claim_id(app, text, scope_type="bu")
    # team claim and bu claim both reach team members; the origin link points at the team claim
    store = app.state.runtime.registry.store
    assert (await store.get_claim_raw(bu_claim)).provenance.origin_ref == f"claim:{team_claim}"

    # bu -> firm needs the firm stewards
    r3 = await client.post("/api/v1/promotions", headers=MARCUS, json=promotion_body(bu_claim, kind="claim", scope_type="firm", scope_id="firm"))
    assert r3.status_code == 202, r3.text
    assert set(r3.json()["approvers"]) == {"unit:firm:stewards", "fund-stewards"}
    assert text not in await _md(client, CLAIRE)
    assert (await _approve(client, DAVID, r3.json()["change_set_id"])).status_code == 200
    assert text in await _md(client, CLAIRE)


async def test_memory_must_go_to_own_team_one_step(env):
    _, client, _ = env
    mid = await make_memory(client, ELENA, "k", "Some shared habit")
    for scope_type, scope_id in (("bu", "bu-a"), ("firm", "firm"), ("team", "team-b1")):
        r = await client.post("/api/v1/promotions", headers=ELENA, json=promotion_body(mid, scope_type=scope_type, scope_id=scope_id))
        assert r.status_code == 422, (scope_type, r.text)
    assert "team-a1" in r.json()["error"]["message"]


async def test_user_type_memory_never_promotable(env):
    _, client, _ = env
    mid = await make_memory(client, ELENA, "role", "I am an analyst on the credit desk", memory_type="user")
    r = await client.post("/api/v1/promotions", headers=ELENA, json=promotion_body(mid))
    assert r.status_code == 422
    assert "user" in r.json()["error"]["message"]


async def test_secrets_blocked_and_nothing_stored(env):
    _, client, _ = env
    mid = await make_memory(client, ELENA, "sec", "Use the shared key for the vendor feed")
    before = (await client.get("/api/v1/change-sets", headers=RACHEL)).json()
    r = await client.post(
        "/api/v1/promotions", headers=ELENA,
        json=promotion_body(mid, statement="Key is AKIAABCDEFGHIJKLMNOP for the feed"),
    )
    assert r.status_code == 422
    assert "AWS" in r.json()["error"]["message"]
    assert "AKIA" not in r.text
    after = (await client.get("/api/v1/change-sets", headers=RACHEL)).json()
    assert before == after


async def test_unapproved_claim_cannot_climb(env):
    app, client, _ = env
    # a team claim that is only an unverified observation
    from context_core.models import ClaimCreateInput

    store = app.state.runtime.registry.store
    ent = await store.get_entity_raw("unit:team-a1")
    r = await client.post(
        "/api/v1/claims", headers=ELENA,
        json=ClaimCreateInput(
            subject_id=ent.entity_id, predicate="observation", object_value="Unreviewed idea",
            scope_type="team", scope_id="team-a1", channel="fact", epistemic_status="unverified_observation",
            read_acl_groups=["unit:team-a1"], write_acl_groups=["unit:team-a1:stewards"],
        ).model_dump(mode="json"),
    )
    assert r.status_code == 201, r.text
    cid = r.json()["claim"]["claim_id"]
    p = await client.post("/api/v1/promotions", headers=RACHEL, json=promotion_body(cid, kind="claim", scope_type="bu", scope_id="bu-a"))
    assert p.status_code == 422


async def test_team_steward_cannot_self_merge_firm_mandatory_directive(api_app, api_client) -> None:
    """Security regression: a team steward writing a firm-scope directive against their own unit entity
    must be routed to firm stewards, not auto-merged via the entity's write groups."""
    await install_org(api_app)
    ent = await api_app.state.runtime.registry.store.get_entity_raw("unit:team-a1")
    body = {
        "subject_id": ent.entity_id,
        "predicate": "convention",
        "object_value": "INJECTED-FIRM-RULE",
        "channel": "directive",
        "scope_type": "firm",
        "scope_id": "firm",
        "epistemic_status": "convention",
        "is_mandatory": True,
        "read_acl_groups": ["firm-all"],
    }
    await api_client.post("/api/v1/claims", headers=RACHEL, json=body)
    for headers in (RACHEL, CLAIRE):
        md = (await api_client.get("/api/v1/layers/me/claude.md", headers=headers)).text
        assert "INJECTED-FIRM-RULE" not in md
