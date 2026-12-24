"""Curation detectors, sensitive-topic checks and the assistant auto-merge policy (Wave 2)."""

from __future__ import annotations

import json

import pytest
from curation_helpers import (
    CLAIRE,
    DAVID,
    DEVON,
    ELENA,
    MARCUS,
    RACHEL,
    inbox,
    install_org,
    kinds,
    principal,
    remember,
    seed_claim,
)

from context_core import curation
from context_core.content_checks import SENSITIVE_CATEGORIES, find_sensitive, sensitive_reasons
from context_core.versioning import ChangeItemInput, PromotionContext, promotion_context

pytestmark = pytest.mark.asyncio

LEVERAGE = "Quote leverage as x.x with one decimal place in memos"

SENSITIVE_EXAMPLES = {
    "leaver": "Sam resigned last week and is on garden leave until March",
    "redundancy": "There will be redundancies on the desk after the restructuring of the team",
    "hr_performance": "Jo was put on a PIP after the performance review",
    "compensation": "Alex's bonus and salary were cut this year",
    "health": "Pat is off sick with a mental health issue",
    "personal_circumstances": "Kim is pregnant and starts maternity leave in May",
    "legal_personal": "Lee filed an employment tribunal claim for unfair dismissal",
    "mnpi": "We were wall-crossed on the Apex refinancing; this is inside information",
    "client_confidential": "The client positions in the Orion mandate are client-confidential",
}
BENIGN = [
    LEVERAGE,
    "The reporting calendar closes on day five",
    "Debt restructuring of the borrower closed in Q2",
    "Use the cost of carry model for FX hedges",
    "The borrower makes medical devices",
    "Run pip install -e . before the tests",
]


@pytest.fixture
async def env(api_app, api_client):
    org = await install_org(api_app)
    return api_app, api_client, org


# ---------------------------------------------------------------------------
# Sensitive-topic checks
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("category", sorted(SENSITIVE_EXAMPLES))
async def test_find_sensitive_each_category(category: str) -> None:
    text = SENSITIVE_EXAMPLES[category]
    assert category in find_sensitive(text)
    reasons = sensitive_reasons(text)
    assert any(category in r for r in reasons)
    assert all(text not in r for r in reasons)


@pytest.mark.parametrize("text", BENIGN)
async def test_find_sensitive_low_false_positives(text: str) -> None:
    assert find_sensitive(text) == []


async def test_categories_cover_the_brief() -> None:
    assert set(SENSITIVE_CATEGORIES) == set(SENSITIVE_EXAMPLES)


@pytest.mark.parametrize("category", sorted(SENSITIVE_EXAMPLES))
async def test_sensitive_promotion_rejected_before_any_change_set(env, category: str) -> None:
    app, client, _ = env
    mid = await remember(client, ELENA, f"s-{category}", SENSITIVE_EXAMPLES[category])
    before = len(app.state.runtime.registry.ledger.list_change_sets(statuses=["proposed", "merged"], include_implicit=False))
    r = await client.post(
        "/api/v1/promotions", headers=ELENA,
        json={"source": {"kind": "memory", "id": mid}, "target": {"scope_type": "team", "scope_id": "team-a1"},
              "channel": "fact", "rationale": "share"},
    )
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["outcome"] == "rejected"
    assert any(category in reason for reason in body["reasons"])
    after = len(app.state.runtime.registry.ledger.list_change_sets(statuses=["proposed", "merged"], include_implicit=False))
    assert after == before


# ---------------------------------------------------------------------------
# Detectors
# ---------------------------------------------------------------------------


async def test_corroboration_counts_only_and_hidden_from_stewards(env):
    app, client, _ = env
    await remember(client, ELENA, "lev", LEVERAGE)
    await remember(client, CLAIRE, "lev-c", LEVERAGE + " zzclairetoken")
    await remember(client, RACHEL, "lev-r", "Quote leverage as x.x with one decimal place in all memos")
    await remember(client, DEVON, "lev-d", LEVERAGE + " zzdevontoken")  # private side: never counted

    box = await inbox(client, ELENA)
    corr = [s for s in box["suggestions"] if s["kind"] == "promote_corroborated"]
    assert len(corr) == 1
    assert "2 teammates" in corr[0]["summary"]
    assert "corroborators:2" in corr[0]["reason_codes"]
    blob = json.dumps(box)
    for leak in ("zzclairetoken", "zzdevontoken", "user:rp-ir", "user:product-lead", "Claire", "Rachel", "claire", "rachel"):
        assert leak not in blob
    assert corr[0]["next_call"]["tool"] == "promote"
    assert corr[0]["next_call"]["args"]["suggestion_id"] == corr[0]["id"]

    stew = await inbox(client, RACHEL, role="steward")
    assert "promote_corroborated" not in kinds(stew)
    assert "teammates" not in json.dumps(stew)


async def test_team_size_and_wall_side_limits(env):
    app, client, _ = env
    # Only Devon (private side) shares Elena's note: no corroboration for Elena
    await remember(client, ELENA, "lev", LEVERAGE)
    await remember(client, DEVON, "lev-d", LEVERAGE)
    assert "promote_corroborated" not in kinds(await inbox(client, ELENA))
    # team-b1 has two people: never corroborated however similar
    rt = app.state.runtime
    snap = await curation.build_snapshot(rt)
    p = snap.profiles.get("user:public-analyst")
    assert curation.corroborators_in(snap, p, LEVERAGE, "team-b1") == 0


async def test_promote_feedback_only_for_durable_non_personal(env):
    app, client, _ = env
    await remember(client, ELENA, "fmt", "Always report IRR to one decimal place")
    await remember(client, ELENA, "me", "I am a credit analyst on the Alpha desk", memory_type="user")
    await remember(client, ELENA, "pref", "I prefer dark mode in my editor")
    await remember(client, ELENA, "todo", "Remind me to call the trustee tomorrow")
    await remember(client, ELENA, "hr", SENSITIVE_EXAMPLES["leaver"])
    box = await inbox(client, ELENA)
    fb = [s for s in box["suggestions"] if s["kind"] == "promote_feedback"]
    assert len(fb) == 1 and "fmt" in fb[0]["summary"]
    assert fb[0]["next_call"]["args"]["target_unit"] == "team-a1"


async def test_sensitive_never_suggested_even_when_corroborated(env):
    app, client, _ = env
    text = SENSITIVE_EXAMPLES["compensation"]
    for h, k in ((ELENA, "a"), (CLAIRE, "b"), (RACHEL, "c")):
        await remember(client, h, k, text)
    box = await inbox(client, ELENA)
    assert not {"promote_corroborated", "promote_feedback"} & set(kinds(box))


async def test_already_covered_suggests_retiring_the_note(env):
    app, client, _ = env
    await seed_claim(app, "team-a1", "Escalate covenant breaches to the PM the same day")
    mid = await remember(client, ELENA, "cov", "Escalate covenant breaches to the PM the same day")
    box = await inbox(client, ELENA)
    cov = [s for s in box["suggestions"] if s["kind"] == "already_covered"]
    assert len(cov) == 1
    assert cov[0]["next_call"]["tool"] == "remember" and cov[0]["next_call"]["args"]["delete"] is True
    r = await client.post(f"/api/v1/curation/suggestions/{cov[0]['id']}/accept", headers=ELENA)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "accepted"
    notes = (await client.get("/api/v1/memory/notes", headers=ELENA)).json()
    notes = notes if isinstance(notes, list) else notes.get("notes") or notes.get("items")
    assert mid not in {n["memory_id"] for n in notes}


async def test_demote_single_team_and_personal_wording(env):
    app, client, _ = env
    bu_claim = await seed_claim(app, "bu-a", "Team Bravo files the quarterly valuation pack by day ten", kind="bu")
    team_claim = await seed_claim(app, "team-a1", "I prefer bullet points in my summaries")
    stew = await inbox(client, MARCUS, role="steward")
    demotes = [s for s in stew["suggestions"] if s["kind"] == "demote"]
    assert any(s["next_call"]["args"].get("target_unit") == "team-a2" and s["source_refs"][0]["id"] == bu_claim for s in demotes)
    rstew = await inbox(client, RACHEL, role="steward")
    assert any(s["kind"] == "demote" and s["source_refs"][0]["id"] == team_claim for s in rstew["suggestions"])

    # Marcus demotes through REST: a copy for team-a2 and the BU retirement (he stewards both: merged)
    d = next(s for s in demotes if s["source_refs"][0]["id"] == bu_claim)
    r = await client.post(f"/api/v1/curation/suggestions/{d['id']}/accept", headers=MARCUS)
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["outcome"] == "auto_merged" and len(result["related_change_set_ids"]) == 1
    store = app.state.runtime.registry.store
    assert (await store.get_claim_raw(bu_claim)).superseded_at is not None
    lower = [c for c in await store.query_claims(principal=await principal(app, MARCUS), scope_types=["team"], scope_id="team-a2")]
    assert any("quarterly valuation pack" in str(c.object_value) for c in lower)
    lower_claim = next(c for c in lower if "quarterly valuation pack" in str(c.object_value))
    assert lower_claim.provenance.origin_ref == f"claim:{bu_claim}"
    assert lower_claim.provenance.suggestion_id == d["id"]
    # both merged change sets (the copy and the retirement) notify their stewards, with distinct ids
    notes = (await inbox(client, MARCUS, role="steward"))["recent_auto_merges"]
    merged_ids = {result["change_set_id"], *result["related_change_set_ids"]}
    assert merged_ids <= {n["change_set_id"] for n in notes}
    assert len({n["id"] for n in notes}) == len(notes)


async def test_assistant_demote_copy_can_be_confirmed_by_the_sole_steward_in_the_web(env):
    """Marcus is the only steward of bu-a and of team-a2. His assistant demotes a BU claim: the team copy
    waits (harness-team-review, not agent-privileged), he may confirm his own proposal in the web inbox,
    but not through MCP decide."""
    from context_mcp.curation_tools import tool_decide

    app, client, _ = env
    bu_claim = await seed_claim(app, "bu-a", "Team Bravo files the quarterly valuation pack by day ten", kind="bu")
    rt = app.state.runtime
    marcus = await principal(app, MARCUS)
    out = await curation.correct_item(rt, marcus, claim_id=bu_claim, action="demote", target_unit="team-a2",
                                      rationale="Applies to Team Bravo only", source="harness")
    assert out["outcome"] == "awaiting"
    (copy_id,) = out["related_change_set_ids"]
    versions = rt.registry.versions
    copy_cs = versions.get(copy_id, marcus)
    assert copy_cs.rule_ids == ["harness-team-review"] and copy_cs.allow_self_approval
    assert versions._can_approve(marcus, copy_cs)[0]
    # an assistant never confirms its own proposal
    refused = await tool_decide(rt.mcp_runtime, marcus, id=copy_id, decision="approve")
    assert refused["status"] == "proposed" and refused["refused"] and refused["web_url"].endswith(f"#/inbox/{copy_id}")
    # the steward does, in the web inbox (SSO surface)
    for cs_id in (copy_id, out["change_set_id"]):
        ok = await client.post(f"/api/v1/change-sets/{cs_id}/approve", headers=MARCUS, json={})
        assert ok.status_code == 200 and ok.json()["change_set"]["status"] == "merged", ok.text
    lower = await rt.registry.store.query_claims(principal=marcus, scope_types=["team"], scope_id="team-a2")
    assert any("quarterly valuation pack" in str(c.object_value) for c in lower)


async def test_team_review_rule_never_covers_private_side_or_unclean_copies(env):
    """The self-approvable team rule is public-side and clean only; anything else still needs another steward."""
    app, _, _ = env
    rules = app.state.runtime.registry.versions.rules
    rule = next(r for r in rules.rules if r.id == "harness-team-review")
    assert rule.match.wall_sides == ["public_side"] and rule.match.content_clean is True and rule.match.mandatory is False
    assert rule.approval == "review" and not rule.grants_steward_authority
    ids = [r.id for r in rules.rules]
    assert ids.index("wall-crossing") < ids.index("harness-team-review") < ids.index("agent-privileged")


async def test_personalise_moves_to_my_memory_and_retires(env):
    app, client, _ = env
    team_claim = await seed_claim(app, "team-a1", "Use the green slide template for IC packs")
    r = await client.post(
        "/api/v1/corrections", headers=ELENA,
        json={"claim_id": team_claim, "action": "personalise", "rationale": "Only I use this"},
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["outcome"] == "awaiting"  # Elena is not a steward: the retirement waits
    notes = (await client.get("/api/v1/memory/notes", headers=ELENA)).json()
    notes = notes if isinstance(notes, list) else notes.get("notes") or notes.get("items")
    assert any(n["content"] == "Use the green slide template for IC packs" for n in notes)
    ok = await client.post(f"/api/v1/change-sets/{body['change_set_id']}/approve", headers=RACHEL, json={})
    assert ok.status_code == 200, ok.text


async def test_shadowed_conflict_and_roll_up(env):
    app, client, _ = env
    await seed_claim(app, "bu-a", "Book trades in the OMS before end of day", kind="bu")
    shadow = await seed_claim(app, "team-a1", "Book trades in the OMS before end of day.")
    await seed_claim(app, "bu-a", "Close the monthly books on business day 3", kind="bu")
    conflicting = await seed_claim(app, "team-a1", "Close the monthly books on business day 5")
    r1 = await seed_claim(app, "team-a1", "Name files with ISO dates first")
    r2 = await seed_claim(app, "team-a2", "Name files with ISO dates first")

    rstew = await inbox(client, RACHEL, role="steward")
    by_kind: dict[str, list] = {}
    for s in rstew["suggestions"]:
        by_kind.setdefault(s["kind"], []).append(s)
    assert any(s["source_refs"][0]["id"] == shadow for s in by_kind.get("shadowed", []))
    assert any(c.get("kind") == "conflict" and c["source_refs"][0]["id"] == conflicting for c in rstew["conflicts"])
    assert any(s["source_refs"][0]["id"] == r1 and s["next_call"]["args"]["target_unit"] == "bu-a" for s in by_kind.get("roll_up", []))
    mstew = await inbox(client, MARCUS, role="steward")
    assert any(s["kind"] == "roll_up" and s["source_refs"][0]["id"] == r2 for s in mstew["suggestions"])


async def test_origin_retracted_after_note_deleted(env):
    app, client, _ = env
    mid = await remember(client, ELENA, "cal", "The reporting calendar closes on business day five")
    r = await client.post(
        "/api/v1/promotions", headers=ELENA,
        json={"source": {"kind": "memory", "id": mid}, "target": {"scope_type": "team", "scope_id": "team-a1"},
              "channel": "fact", "rationale": "Team fact"},
    )
    assert r.status_code == 202 and r.json()["outcome"] == "awaiting"
    assert (await client.post(f"/api/v1/change-sets/{r.json()['change_set_id']}/approve", headers=RACHEL, json={})).status_code == 200
    assert "origin_retracted" not in kinds(await inbox(client, RACHEL, role="steward"))
    assert (await client.delete(f"/api/v1/memory/notes/{mid}", headers=ELENA)).status_code in (200, 204)
    stew = await inbox(client, RACHEL, role="steward")
    retracted = [s for s in stew["suggestions"] if s["kind"] == "origin_retracted"]
    assert len(retracted) == 1 and "origin_deleted" in retracted[0]["reason_codes"]
    assert "business day five" not in json.dumps(retracted)


async def test_regenerate_is_idempotent_and_dismissals_persist(env):
    app, client, _ = env
    await remember(client, ELENA, "fmt", "Always report IRR to one decimal place")
    rt = app.state.runtime
    first = await curation.generate_suggestions(rt)
    second = await curation.generate_suggestions(rt)
    assert second["created"] == 0 and second["total"] == first["total"]
    sug = next(s for s in (await inbox(client, ELENA))["suggestions"] if s["kind"] == "promote_feedback")
    r = await client.post(f"/api/v1/curation/suggestions/{sug['id']}/dismiss", headers=ELENA)
    assert r.status_code == 200 and r.json()["status"] == "dismissed"
    await curation.generate_suggestions(rt)
    assert sug["id"] not in {s["id"] for s in (await inbox(client, ELENA))["suggestions"]}
    assert (await rt.registry.curation.get(sug["id"]))["status"] == "dismissed"
    # someone else cannot act on it
    assert (await client.post(f"/api/v1/curation/suggestions/{sug['id']}/accept", headers=CLAIRE)).status_code == 404


# ---------------------------------------------------------------------------
# Auto-merge policy table (assistant source "harness")
# ---------------------------------------------------------------------------


async def _promote(app, headers, mid, *, target="team-a1", channel="fact", statement=None, source="harness"):
    p = await principal(app, headers)
    return await curation.promote_item(
        app.state.runtime, p, source_id=mid, target_unit=target, channel=channel, statement=statement,
        rationale="Durable team knowledge", source=source,
    )


async def test_policy_steward_self_promotion_auto_merges(env):
    app, client, _ = env
    mid = await remember(client, RACHEL, "own", "Name model files with the deal code first")
    out = await _promote(app, RACHEL, mid, channel="fact")
    assert out["outcome"] == "auto_merged"
    assert "harness-team-steward" in out["rule_ids"]


async def test_policy_assistant_directive_waits_and_sole_steward_confirms_in_web(env):
    app, client, _ = env
    mid = await remember(client, RACHEL, "own", "Name model files with the deal code first")
    out = await _promote(app, RACHEL, mid, channel="directive")
    assert out["outcome"] == "awaiting" and out["rule_ids"] == ["harness-team-review"]
    ok = await client.post(f"/api/v1/change-sets/{out['change_set_id']}/approve", headers=RACHEL, json={})
    assert ok.status_code == 200 and ok.json()["change_set"]["status"] == "merged"


async def test_policy_one_corroborator_awaits_two_auto_merge_and_notify(env):
    app, client, _ = env
    mid = await remember(client, ELENA, "lev", LEVERAGE)
    await remember(client, CLAIRE, "lev", LEVERAGE)
    one = await _promote(app, ELENA, mid)
    assert one["outcome"] == "awaiting" and "corroborators" not in one
    assert one["approvers"] == ["unit:team-a1:stewards"]
    # withdraw, add a second corroborator, try again
    assert (await client.post(f"/api/v1/change-sets/{one['change_set_id']}/reject", headers=ELENA, json={})).status_code == 200
    await remember(client, RACHEL, "lev", LEVERAGE)
    two = await _promote(app, ELENA, mid)
    assert two["outcome"] == "auto_merged" and "corroborators" not in two
    assert "harness-team-corroborated" in two["rule_ids"]
    stew = await inbox(client, RACHEL, role="steward")
    recent = [n for n in stew["recent_auto_merges"] if n["change_set_id"] == two["change_set_id"]]
    assert len(recent) == 1
    # revertable through the existing route
    rv = await client.post(f"/api/v1/change-sets/{two['change_set_id']}/revert", headers=RACHEL, json={"reason": "not yet"})
    assert rv.status_code == 201, rv.text
    # the steward's revert takes effect at once (a term first seen in the data stays registered)
    assert rv.json()["change_set"]["status"] == "merged", rv.json()["change_set"]["rule_ids"]


async def test_policy_same_promotion_from_rest_needs_review(env):
    app, client, _ = env
    mid = await remember(client, ELENA, "lev", LEVERAGE)
    await remember(client, CLAIRE, "lev", LEVERAGE)
    await remember(client, RACHEL, "lev", LEVERAGE)
    out = await _promote(app, ELENA, mid, source="api")
    assert out["outcome"] == "awaiting" and "corroborators" not in out


async def test_policy_bu_target_awaits(env):
    app, client, _ = env
    claim = await seed_claim(app, "team-a1", "Record every waiver in the waiver log")
    p = await principal(app, RACHEL)
    out = await curation.promote_item(
        app.state.runtime, p, source_id=claim, source_kind="claim", target_unit="bu-a", channel="directive",
        statement=None, rationale="BU-wide", source="harness",
    )
    assert out["outcome"] == "awaiting"
    assert "harness-upper-layer-review" in out["rule_ids"]


async def test_policy_mandatory_directive_awaits(env):
    app, client, _ = env
    rt = app.state.runtime
    p = await principal(app, RACHEL)
    ent = await rt.registry.store.get_entity_raw("unit:team-a1")
    item = ChangeItemInput(record_type="claim", op="claim_create", payload={
        "subject_id": ent.entity_id, "predicate": "convention", "object_value": "Never share models outside the team",
        "scope_type": "team", "scope_id": "team-a1", "channel": "directive", "epistemic_status": "convention",
        "is_mandatory": True, "read_acl_groups": ["unit:team-a1"], "write_acl_groups": ["unit:team-a1:stewards"],
    })
    token = promotion_context.set(PromotionContext(corroborators=5, source_memory_type="feedback"))
    try:
        cs = await rt.registry.versions.propose(title="mandatory", items=[item], principal=p, source="harness")
    finally:
        promotion_context.reset(token)
    assert cs.status == "proposed"
    assert "harness-mandatory-review" in cs.rule_ids


async def test_policy_leaver_text_rejected(env):
    app, client, _ = env
    mid = await remember(client, RACHEL, "x", "Coverage of Apex moves to Kim")
    out = await _promote(app, RACHEL, mid, statement="Sam is leaving the firm next month, so Kim covers Apex")
    assert out["outcome"] == "rejected"
    assert any("leaver" in r for r in out["reasons"])
    assert "change_set_id" not in out


async def test_policy_private_side_proposer_awaits(env):
    app, client, _ = env
    mid = await remember(client, DEVON, "x", "Name model files with the deal code first")
    await remember(client, ELENA, "x", "Name model files with the deal code first")
    await remember(client, CLAIRE, "x", "Name model files with the deal code first")
    out = await _promote(app, DEVON, mid)
    assert out["outcome"] == "awaiting"
    assert "harness-team-corroborated" not in out["rule_ids"]  # teammates across the wall do not count


async def test_policy_corrections_by_steward_auto_non_steward_awaits(env):
    app, client, _ = env
    claim = await seed_claim(app, "team-a1", "Send the weekly pipeline note on Mondays", channel="fact")
    rt = app.state.runtime
    out = await curation.correct_item(
        rt, await principal(app, ELENA), claim_id=claim, action="correct",
        new_statement="Send the weekly pipeline note on Tuesdays", rationale="Moved", source="harness",
    )
    assert out["outcome"] == "awaiting"
    assert (await client.post(f"/api/v1/change-sets/{out['change_set_id']}/reject", headers=ELENA, json={})).status_code == 200
    out2 = await curation.correct_item(
        rt, await principal(app, RACHEL), claim_id=claim, action="retire", rationale="No longer used", source="harness",
    )
    assert out2["outcome"] == "auto_merged"
    assert "harness-team-steward-correction" in out2["rule_ids"]
    # a sensitive correction never gets a change set
    out3 = await curation.correct_item(
        rt, await principal(app, RACHEL), claim_id=await seed_claim(app, "team-a1", "Pipeline owner is Jo", channel="fact"),
        action="correct", new_statement="Jo resigned; pipeline owner is Kim", rationale="update", source="harness",
    )
    assert out3["outcome"] == "rejected"


async def test_david_firm_steward_sees_no_member_suggestions(env):
    app, client, _ = env
    await remember(client, ELENA, "fmt", "Always report IRR to one decimal place")
    box = await inbox(client, DAVID)
    assert all(s["target"]["id"] != "user:public-analyst" for s in box["suggestions"])
