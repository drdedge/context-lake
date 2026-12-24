"""New pages made in the wiki: always a steward's decision, on the author's side of the barrier, clean of
sensitive topics; and nobody can approve their own edit by naming a group they hold."""

from __future__ import annotations

import dataclasses
import json
import re
from typing import Any

import pytest
from curation_helpers import CLAIRE, DAVID, DEVON, ELENA, MARCUS, RACHEL, build_org, inbox, install_org, principal

from context_core.curation import mcp_approval_blocked
from context_core.models import Claim, ClaimCreateInput, Principal, WallSide
from context_core.exceptions import AuthorizationError
from context_core.new_pages import page_request
from context_core.org import OrgDirectory
from context_core.versioning import ChangeItemInput
from context_storage.store_schema import t_conflict_set_members
from context_storage.version_ledger import t_versions

pytestmark = pytest.mark.asyncio

PAGE = {"title": "Loan pricing guide", "summary": "How we quote new loans.", "kind": "concept", "unit_id": "team-a1"}


@pytest.fixture
async def env(api_app: Any, api_client: Any) -> Any:
    await install_org(api_app)
    return api_app, api_client


async def _new(client: Any, who: dict[str, str], **over: Any) -> Any:
    return await client.post("/api/v1/new-page", headers=who, json={**PAGE, **over})


async def _titles(client: Any, who: dict[str, str]) -> set[str]:
    r = await client.get("/api/v1/entities?limit=500", headers=who)
    return {e["display_name"] for e in r.json()["items"]}


async def _decide(client: Any, who: dict[str, str], change_id: str, what: str = "approve") -> Any:
    return await client.post(f"/api/v1/change-sets/{change_id}/{what}", headers=who, json={})


async def test_members_page_waits_for_its_own_steward_and_can_be_undone(env: Any) -> None:
    _, client = env
    r = await _new(client, ELENA)
    assert r.status_code == 202, r.text
    cs = r.json()["change_set"]
    assert (cs["status"], cs["rule_ids"], cs["can_approve"]) == ("proposed", ["new-page"], False)
    assert PAGE["title"] not in await _titles(client, RACHEL)
    for other in (ELENA, CLAIRE, MARCUS):  # the author, a teammate, and a steward of other units
        assert (await _decide(client, other, cs["change_id"])).status_code in (403, 404)
    assert cs["change_id"] in {c["change_set_id"] for c in (await inbox(client, RACHEL, role="steward"))["awaiting_approval"]}
    assert (await _decide(client, RACHEL, cs["change_id"])).json()["change_set"]["status"] == "merged"
    assert PAGE["title"] in await _titles(client, CLAIRE)
    assert PAGE["title"] not in await _titles(client, MARCUS)  # another team's steward
    assert (await _new(client, CLAIRE, title="loan PRICING guide")).status_code == 422

    undone = await client.post(f"/api/v1/change-sets/{cs['change_id']}/revert", headers=RACHEL, json={})
    assert undone.status_code in (200, 201), undone.text
    assert PAGE["title"] not in await _titles(client, CLAIRE)
    stream = (await client.get("/api/v1/stream?limit=200", headers=CLAIRE)).json()["items"]
    assert PAGE["title"] not in {i["display_name"] for i in stream}


async def test_a_stewards_own_page_waits_too_and_never_for_an_assistant(env: Any) -> None:
    app, client = env
    cs = (await _new(client, RACHEL)).json()["change_set"]
    assert cs["status"] == "proposed" and cs["can_approve"]
    assert mcp_approval_blocked(app.state.runtime.registry.versions.ledger.get_change_set(cs["change_id"]))
    assert (await _decide(client, RACHEL, cs["change_id"])).json()["change_set"]["status"] == "merged"


async def test_firm_page_needs_a_firm_steward(env: Any) -> None:
    _, client = env
    cs = (await _new(client, RACHEL, unit_id="firm")).json()["change_set"]
    assert not cs["can_approve"]
    assert (await _decide(client, RACHEL, cs["change_id"])).status_code == 403
    assert (await _decide(client, DAVID, cs["change_id"])).json()["change_set"]["status"] == "merged"
    assert PAGE["title"] in await _titles(client, MARCUS)


async def test_homes_are_the_authors_own_units_with_a_steward_who_can_read_the_page(env: Any) -> None:
    app, client = env

    async def homes(who: dict[str, str]) -> list[str]:
        return [h["unit_id"] for h in (await client.get("/api/v1/new-page", headers=who)).json()["homes"]]

    assert await homes(ELENA) == ["team-a1", "bu-a", "firm"]
    assert await homes(DAVID) == ["firm"]  # team-b1 and bu-b have no steward
    assert await homes(DEVON) == []  # every steward is on the public side
    assert (await _new(client, ELENA, unit_id="team-a2")).status_code == 403
    assert (await _new(client, DEVON)).status_code == 403


async def test_private_side_author_writes_a_private_side_page(env: Any) -> None:
    app, client = env
    org = app.state.runtime.org
    org.units["team-a1"] = dataclasses.replace(
        org.units["team-a1"], stewards=(*org.units["team-a1"].stewards, "devon.brooks@meridian.local")
    )
    r = await _new(client, DEVON, title="Project Heron terms")
    assert r.status_code == 202, r.text
    cs = r.json()["change_set"]
    assert cs["items"][0]["wall_side_after"] == "private_side" and cs["status"] == "proposed"
    assert (await _decide(client, RACHEL, cs["change_id"])).status_code == 404  # public-side steward
    box = await client.get("/api/v1/curation/inbox?role=steward", headers=RACHEL)
    assert "Heron" not in box.text
    assert (await _decide(client, DEVON, cs["change_id"])).json()["change_set"]["status"] == "merged"
    for who in (RACHEL, ELENA, DAVID):
        assert "Project Heron terms" not in await _titles(client, who)
    # A public-side author with the same title is not told that the private page exists
    assert (await _new(client, ELENA, title="Project Heron terms")).status_code == 202


@pytest.mark.parametrize("field", ["title", "summary"])
async def test_sensitive_topics_and_secrets_are_refused_in_title_and_text(env: Any, field: str) -> None:
    _, client = env
    for text in ("Jo is on sick leave", "password: hunter2-Long-Secret"):
        r = await _new(client, ELENA, **{field: text})
        assert r.status_code == 422, r.text
    assert (await inbox(client, RACHEL, role="steward"))["awaiting_approval"] == []


async def test_kinds_come_from_the_approved_list(env: Any) -> None:
    _, client = env
    kinds = (await client.get("/api/v1/new-page", headers=ELENA)).json()["kinds"]
    assert "concept" in kinds and not {"team", "firm", "user", "topic"} & set(kinds)
    for kind in ("team", "made_up"):
        assert (await _new(client, ELENA, kind=kind)).status_code == 422


async def test_viewers_cannot_make_pages(env: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    app, client = env
    real = app.state.runtime.auth.resolve_principal

    async def as_viewer(headers: Any, **kw: Any) -> Principal:
        return (await real(headers, **kw)).model_copy(update={"viewer_only": True})

    monkeypatch.setattr(app.state.runtime.auth, "resolve_principal", as_viewer)
    assert (await _new(client, ELENA)).status_code == 403
    assert (await client.get("/api/v1/new-page", headers=ELENA)).status_code == 403


@pytest.mark.parametrize(
    "item",
    [
        {"record_type": "entity", "record_id": "ent-x", "payload": {"entity_type": "concept", "canonical_key": "concept:x", "display_name": "X"}},
        {"record_type": "entity", "record_id": "ent-x", "payload": {"entity_type": "concept", "canonical_key": "concept:x", "display_name": "X", "read_acl_groups": ["unit:team-a1"]}},
        {"record_type": "entity", "record_id": "ent:fam-alpha-credit", "payload": {"description": "Taken over"}},
        {"record_type": "knowledge_item", "record_id": "kf:dag-live-admin-nav", "payload": {"body_markdown": "Taken over"}},
        {"record_type": "topic", "record_id": "topic:x", "payload": {"slug": "x", "pref_label": "X"}},
    ],
)
async def test_naming_your_own_group_in_a_change_does_not_make_you_its_steward(env: Any, item: dict[str, Any]) -> None:
    _, client = env
    grab = {"owner_group": "firm-all"} if item["record_type"] == "topic" else {"write_acl_groups": ["firm-all", "unit:team-a1"]}
    body = {"title": "t", "items": [{"op": "upsert", **item, "payload": {**item["payload"], **grab}}]}
    r = await client.post("/api/v1/change-sets", headers=CLAIRE, json=body)
    assert r.status_code == 201, r.text
    cs = r.json()["change_set"]
    assert cs["status"] == "proposed" and not cs["can_approve"]
    assert (await _decide(client, CLAIRE, cs["change_id"])).status_code == 403


async def _change(client: Any, who: dict[str, str], record_id: str, payload: dict[str, Any], rt: str = "entity") -> Any:
    item = {"record_type": rt, "op": "upsert", "record_id": record_id, "payload": payload}
    return await client.post("/api/v1/change-sets", headers=who, json={"title": "t", "items": [item]})


async def test_team_steward_cannot_widen_a_team_page_alone(env: Any) -> None:
    _, client = env
    cs = (await _new(client, RACHEL)).json()["change_set"]
    await _decide(client, RACHEL, cs["change_id"])
    page = cs["items"][0]["record_id"]
    wide = (await _change(client, RACHEL, page, {"read_acl_groups": ["firm-all"], "write_acl_groups": ["firm-all"]})).json()["change_set"]
    assert wide["status"] == "proposed" and not wide["can_approve"]
    assert PAGE["title"] not in await _titles(client, MARCUS)
    text = (await _change(client, RACHEL, page, {"description": "Reworded."})).json()["change_set"]
    assert text["status"] == "merged"  # ordinary edits by its steward still apply at once


async def test_a_new_record_belongs_to_the_stewards_who_approve_it(env: Any) -> None:
    _, client = env
    body = {"entity_type": "concept", "canonical_key": "concept:y", "display_name": "Y", "read_acl_groups": ["unit:team-a1"], "write_acl_groups": ["firm-all"]}
    after = (await _change(client, CLAIRE, "ent-y", body)).json()["change_set"]["items"][0]["after"]
    assert after["write_acl_groups"] == ["unit:team-a1:stewards"] and after["owner_group"] == "unit:team-a1:stewards"


async def test_private_side_text_for_the_public_side_is_hidden_until_compliance_clears_it(env: Any) -> None:
    app, client = env
    org = app.state.runtime.org
    david = "david.chen@meridian.local"
    org.identities[david] = dataclasses.replace(org.identities[david], wall_side=WallSide.above_the_wall)
    page = {"entity_type": "concept", "canonical_key": "concept:z", "display_name": "Heron", "wall_side": "public_side", "read_acl_groups": ["unit:team-a1"]}
    claim = {"subject_id": "ent:fam-alpha-credit", "predicate": "note", "object_value": "Heron", "wall_side": "public_side"}
    items = [
        {"record_type": "entity", "op": "upsert", "record_id": "ent-z", "payload": page},
        {"record_type": "claim", "op": "claim_create", "payload": claim},
        {"record_type": "entity", "op": "upsert", "record_id": "ent:fam-alpha-credit", "payload": {"description": "Heron"}},
        {"record_type": "topic", "op": "upsert", "record_id": "topic:heron", "payload": {"slug": "heron", "pref_label": "Heron"}},
    ]
    for item in items:
        cs = (await client.post("/api/v1/change-sets", headers=DEVON, json={"title": "Heron", "items": [item]})).json()["change_set"]
        assert cs["status"] == "proposed" and cs["rule_ids"] == ["wall-crossing"] and cs["min_approvals"] == 2, item
        for who in (RACHEL, ELENA, MARCUS):
            assert (await client.get(f"/api/v1/change-sets/{cs['change_id']}", headers=who)).status_code == 404
            assert "Heron" not in (await client.get("/api/v1/change-sets", headers=who)).text
            assert (await _decide(client, who, cs["change_id"])).status_code == 404
    direct = await client.post("/api/v1/claims", headers=DEVON, json=claim)
    assert direct.status_code == 202, direct.text
    assert "Heron" not in (await client.get("/api/v1/claims?subject_id=ent:fam-alpha-credit", headers=ELENA)).text


async def _claim(client: Any, who: dict[str, str], **over: Any) -> Any:
    body = {"subject_id": "ent-unit-team-a1", "predicate": "pc", "object_value": "A", "scope_type": "bu", "scope_id": "bu-a", **over}
    return await client.post("/api/v1/claims", headers=who, json=body)


async def test_settling_a_disagreement_takes_a_steward_of_its_layer(env: Any) -> None:
    _, client = env
    await _claim(client, ELENA)
    second = (await _claim(client, ELENA, object_value="B")).json()
    assert second["conflict_set_id"]
    url = f"/api/v1/conflicts/{second['conflict_set_id']}/resolve"
    body = {"replacement_object_value": "C", "rationale": "r"}
    assert (await client.post(url, headers=RACHEL, json=body)).status_code == 403  # the team's steward, not the unit's


@pytest.mark.parametrize("scope", [("firm", "team-a1"), ("bu", "team-a1"), ("team", "bu-a")])
async def test_a_layer_claim_names_a_unit_of_its_own_kind(env: Any, scope: tuple[str, str]) -> None:
    _, client = env
    r = await _claim(client, RACHEL, scope_type=scope[0], scope_id=scope[1], channel="directive", epistemic_status="convention")
    assert r.status_code == 422, r.text


async def test_team_steward_cannot_approve_a_firm_wide_fact(env: Any) -> None:
    _, client = env
    fact = {"scope_type": "firm", "scope_id": "firm", "epistemic_status": "approved_fact"}
    assert (await _claim(client, RACHEL, **fact)).status_code == 202
    assert (await _claim(client, RACHEL, **fact, predicate="own", read_acl_groups=["unit:team-a1"])).status_code == 201


async def test_topic_and_term_owners_cannot_be_chosen_by_the_author(env: Any) -> None:
    _, client = env
    for who, item in (
        (ELENA, {"record_type": "topic", "record_id": "topic:p", "payload": {"slug": "p", "pref_label": "P"}}),
        (ELENA, {"record_type": "vocab_term", "record_id": "entity_type:probe_kind", "payload": {"label": "Probe"}}),
    ):
        body = {"title": "t", "items": [{"op": "upsert", **item, "payload": {**item["payload"], "owner_group": "firm-all"}}]}
        cs = (await client.post("/api/v1/change-sets", headers=who, json=body)).json()["change_set"]
        assert cs["items"][0]["after"]["owner_group"] == "fund-stewards"
        assert (await _decide(client, DAVID, cs["change_id"])).json()["change_set"]["status"] == "merged"
        again = (await client.post("/api/v1/change-sets", headers=who, json=body)).json()["change_set"]
        assert again["status"] == "proposed" and not again["can_approve"]


async def test_assistants_do_not_decide_pages_notes_or_topics(env: Any) -> None:
    app, client = env
    versions = app.state.runtime.registry.versions
    for rt, rid, payload in (
        ("entity", "ent:fam-alpha-credit", {"description": "New text"}),
        ("knowledge_item", "kf:dag-live-admin-nav", {"body_markdown": "New text"}),
        ("topic", "topic:p2", {"slug": "p2", "pref_label": "P2"}),
    ):
        cs = (await _change(client, ELENA, rid, payload, rt)).json()["change_set"]
        assert mcp_approval_blocked(versions.ledger.get_change_set(cs["change_id"])), rt


async def test_assistant_observations_wait_when_private_mandatory_or_a_directive(env: Any) -> None:
    app, _ = env
    versions = app.state.runtime.registry.versions
    base = {"subject_id": "ent:fam-alpha-credit", "predicate": "pc", "object_value": "A", "epistemic_status": "candidate_sop"}
    who = await principal(app, DEVON)
    for extra in ({"wall_side": "private_side"}, {"wall_side": "private_side", "is_mandatory": True}, {"wall_side": "private_side", "channel": "directive"}):
        cs = await versions._build(title="t", items=[ChangeItemInput(record_type="claim", op="claim_create", payload={**base, **extra})], principal=who, source="harness")
        assert cs.approval == "review", extra
    who = await principal(app, ELENA)
    team = {"scope_type": "team", "scope_id": "team-a1", "read_acl_groups": ["unit:team-a1"]}
    for extra, want in ((team, "auto"), ({}, "review"), ({**team, "is_mandatory": True}, "review"), ({**team, "channel": "directive"}, "review")):
        cs = await versions._build(title="t", items=[ChangeItemInput(record_type="claim", op="claim_create", payload={**base, **extra})], principal=who, source="harness")
        assert cs.approval == want, extra


@pytest.mark.parametrize(
    "extra", [{"aliases": ["Jo is on sick leave"]}, {"attributes": {"note": {"password": "hunter2-Long-Secret"}}}, {"entity_type": "user"}]
)
async def test_every_text_field_and_directory_kinds_are_checked(env: Any, extra: dict[str, Any]) -> None:
    _, client = env
    body = {"entity_type": "concept", "canonical_key": "concept:w", "display_name": "W", **extra}
    assert (await _change(client, ELENA, "ent-w", body)).status_code == 422


async def test_template_names_are_checked_too(env: Any) -> None:
    _, client = env
    r = await client.put(
        "/api/v1/wiki/templates/zz", headers=RACHEL,
        json={"name": "Jo is on sick leave", "entity_types": ["concept"], "sections": [{"id": "s", "kind": "overview", "title": "S"}]},
    )
    assert r.status_code == 422 and "health" in r.text, r.text


async def test_a_key_already_in_use_is_never_met(env: Any) -> None:
    _, client = env
    body = {"entity_type": "issuer", "canonical_key": "issuer:solis-medtech", "display_name": "Q"}
    cs = (await _change(client, ELENA, "ent-q", body)).json()["change_set"]
    r = await _decide(client, DAVID, cs["change_id"])
    after = r.json()["change_set"]
    assert after["status"] == "merged" and after["items"][0]["after"]["canonical_key"].startswith("issuer:solis-medtech-")


@pytest.mark.parametrize(
    "item",
    [
        {"record_type": "topic", "op": "upsert", "record_id": "topic:t", "payload": {"slug": "t", "pref_label": "", "alt_labels": ["Jo is on sick leave"]}},
        {"record_type": "knowledge_item", "op": "upsert", "record_id": "kf:dag-live-admin-nav", "payload": {"metadata": {"note": "Jo is on sick leave"}}},
        {"record_type": "vocab_term", "op": "upsert", "record_id": "entity_type:p", "payload": {"label": "P", "aliases": ["Jo is on sick leave"]}},
        {"record_type": "claim", "op": "claim_create", "payload": {"subject_id": "ent:fam-alpha-credit", "predicate": "note", "object_value": "x", "facets": {"fiscal_period": "Jo is on sick leave"}}},
    ],
)
async def test_labels_metadata_and_facets_count_as_text(env: Any, item: dict[str, Any]) -> None:
    _, client = env
    assert (await client.post("/api/v1/change-sets", headers=ELENA, json={"title": "t", "items": [item]})).status_code == 422
    clean = json.loads(json.dumps(item).replace("Jo is on sick leave", "Heron buyout"))
    cs = (await client.post("/api/v1/change-sets", headers=DEVON, json={"title": "t", "items": [clean]})).json()["change_set"]
    assert cs["rule_ids"] == ["wall-crossing"]
    assert (await client.get(f"/api/v1/change-sets/{cs['change_id']}", headers=ELENA)).status_code == 404


async def test_a_team_fact_cannot_replace_a_firm_wide_one(env: Any) -> None:
    _, client = env
    fact = {"scope_type": "firm", "scope_id": "firm", "epistemic_status": "approved_fact"}
    assert (await _claim(client, RACHEL, **fact)).status_code == 202
    cid = (await inbox(client, DAVID, role="steward"))["awaiting_approval"][0]["change_set_id"]
    cs = (await client.get(f"/api/v1/change-sets/{cid}", headers=DAVID)).json()["change_set"]
    store = env[0].state.runtime.registry.store
    await store.seed_claim_raw(Claim.model_validate({**cs["items"][0]["after"], "claim_id": "c-firm"}))
    r = await _claim(client, RACHEL, **fact, read_acl_groups=["unit:team-a1"], force_supersede=True)
    assert r.status_code == 201, r.text  # her team's fact stands beside the firm's, and replaces nothing
    assert (await store.get_claim_raw("c-firm")).superseded_at is None
    own = r.json()["claim"]["claim_id"]
    # Going through a team-only claim first does not help either
    await _claim(client, RACHEL, **fact, object_value="B", read_acl_groups=["unit:team-a1"], force_supersede=True)
    assert (await store.get_claim_raw(own)).superseded_at is not None
    assert (await store.get_claim_raw("c-firm")).superseded_at is None


async def test_a_new_claim_cannot_take_the_id_of_another(env: Any) -> None:
    app, client = env
    store = app.state.runtime.registry.store
    for cid in ("clm-mnpi-solis-tlb-pricing", "clm-admin-code-approved"):
        real = await store.get_claim_raw(cid)
        assert real is not None
        body = {"claim_id": cid, "subject_id": "ent:fam-alpha-credit", "predicate": "note", "object_value": "Taken over"}
        direct = await client.post("/api/v1/claims", headers=ELENA, json=body)
        items = [{"record_type": "claim", "op": "claim_create", "payload": body}]
        await client.post("/api/v1/change-sets", headers=ELENA, json={"title": "t", "items": items})
        assert direct.json()["claim"]["claim_id"] != cid
        assert await store.get_claim_raw(cid) == real


async def test_a_claim_beside_a_private_one_answers_like_any_other(env: Any) -> None:
    app, client = env
    store = app.state.runtime.registry.store
    base = {"subject_id": "ent:fam-alpha-credit", "scope_type": "firm", "scope_id": "firm"}
    acl = {"wall_side": "private_side", "read_acl_groups": ["firm-all"]}
    await store.seed_claim_raw(Claim.model_validate({**base, "claim_id": "c-hid", "predicate": "taken", "object_value": "Heron", "acl": acl}))
    got = []
    for predicate in ("taken", "free"):
        r = await client.post("/api/v1/claims", headers=ELENA, json={**base, "predicate": predicate, "object_value": "x"})
        items = [{"record_type": "claim", "op": "claim_create", "payload": {**base, "predicate": predicate, "object_value": "y"}}]
        c = await client.post("/api/v1/change-sets", headers=ELENA, json={"title": "t", "items": items})
        got.append((r.status_code, r.json()["conflict_detected"], c.status_code, c.json()["change_set"]["status"]))
    assert got[0] == got[1] == (201, False, 201, "merged")


async def test_team_claims_read_outside_the_team_need_a_firm_steward(env: Any) -> None:
    _, client = env
    team = {"scope_type": "team", "scope_id": "team-a1", "epistemic_status": "approved_fact"}
    assert (await _claim(client, RACHEL, **team)).status_code == 201
    assert (await _claim(client, RACHEL, **team, predicate="wide", read_acl_groups=["firm-all"])).status_code == 202


@pytest.mark.parametrize(
    "item",
    [
        {"record_type": "knowledge_item", "op": "upsert", "record_id": "kf:dag-live-admin-nav", "payload": {"related_entities": ["Heron"]}},
        {"record_type": "knowledge_item", "op": "upsert", "record_id": "kf:dag-live-admin-nav", "payload": {"metadata": {"Heron": True}}},
        {"record_type": "entity", "op": "upsert", "record_id": "ent:fam-alpha-credit", "payload": {"owner_group": "Heron"}},
        {"record_type": "entity", "op": "upsert", "record_id": "ent:fam-alpha-credit", "payload": {}},
    ],
)
async def test_nothing_a_private_side_author_sends_shows_before_compliance(env: Any, item: dict[str, Any]) -> None:
    _, client = env
    r = await client.post("/api/v1/change-sets", headers=DEVON, json={"title": "Heron", "items": [item]})
    cs = r.json()["change_set"]
    assert cs["rule_ids"] == ["wall-crossing"]
    assert "Heron" not in (await client.get(f"/api/v1/change-sets/{cs['change_id']}", headers=ELENA)).text


async def test_older_wording_does_not_block_an_unrelated_edit(env: Any) -> None:
    app, client = env
    store = app.state.runtime.registry.store
    topics = [t for t in await store.list_topics(principal=await principal(app, DAVID)) if t.slug == "legal-side-letters"]
    r = await client.patch(f"/api/v1/topics/{topics[0].topic_id}", headers=DAVID, json={"alt_labels": [*topics[0].alt_labels, "Fee terms"]})
    assert r.status_code == 200, r.text


async def test_run_scope_claims_are_shared_text_like_any_other(env: Any) -> None:
    _, client = env
    body = {"subject_id": "ent:fam-alpha-credit", "predicate": "note", "scope_type": "run", "scope_id": "r1", "read_acl_groups": ["firm-all"]}
    assert (await client.post("/api/v1/claims", headers=ELENA, json={**body, "object_value": "Jo is on sick leave"})).status_code == 422
    assert (await client.post("/api/v1/claims", headers=DEVON, json={**body, "object_value": "Heron"})).status_code == 202


@pytest.mark.parametrize("key", ["status", "channel", "note"])
async def test_text_nested_under_a_field_like_name_is_checked(env: Any, key: str) -> None:
    _, client = env
    r = await _change(client, ELENA, "ent:fam-alpha-credit", {"attributes": {key: "Jo is on sick leave"}})
    assert r.status_code == 422


async def test_a_page_keeps_its_key(env: Any) -> None:
    _, client = env
    cs = (await _new(client, RACHEL)).json()["change_set"]
    await _decide(client, RACHEL, cs["change_id"])
    page = cs["items"][0]["record_id"]
    got = [await _change(client, RACHEL, page, {"canonical_key": k}) for k in ("issuer:solis-medtech", "issuer:free")]
    assert [r.status_code for r in got] == [422, 422] and got[0].text == got[1].text


async def test_a_private_side_steward_decides_public_changes_without_a_comment(env: Any) -> None:
    app, client = env
    org = app.state.runtime.org
    org.units["team-a1"] = dataclasses.replace(org.units["team-a1"], stewards=("devon.brooks@meridian.local",))
    cs = (await _new(client, ELENA)).json()["change_set"]
    for what in ("approve", "reject"):
        r = await client.post(f"/api/v1/change-sets/{cs['change_id']}/{what}", headers=DEVON, json={"comment": "Heron closes Friday"})
        assert r.status_code == 422
    assert "Heron" not in (await client.get(f"/api/v1/change-sets/{cs['change_id']}", headers=ELENA)).text
    assert (await _decide(client, DEVON, cs["change_id"])).json()["change_set"]["status"] == "merged"


async def test_project_facts_read_firm_wide_need_a_firm_steward(env: Any) -> None:
    _, client = env
    body = {"scope_type": "project", "scope_id": "p1", "epistemic_status": "approved_fact", "read_acl_groups": ["firm-all"]}
    assert (await _claim(client, RACHEL, **body)).status_code == 202


async def test_a_team_reading_of_a_firm_fact_is_not_a_disagreement_nobody_can_settle(env: Any) -> None:
    _, client = env
    firm = {"scope_type": "firm", "scope_id": "firm"}
    await _claim(client, ELENA, **firm, object_value="A")
    r = await _claim(client, RACHEL, **firm, object_value="B", read_acl_groups=["unit:team-a1"])
    assert r.status_code == 201 and not r.json()["conflict_detected"]


async def test_two_proposals_for_one_topic_do_not_crash(env: Any) -> None:
    _, client = env
    ids = []
    for who in (ELENA, CLAIRE):
        assert (await client.post("/api/v1/topics", headers=who, json={"slug": "dup-topic", "pref_label": "Dup"})).status_code == 202
    ids = [c["change_set_id"] for c in (await inbox(client, DAVID, role="steward"))["awaiting_approval"]]
    assert sorted([(await _decide(client, DAVID, i)).status_code for i in ids]) == [200, 409]


async def test_titles_reasons_unknown_fields_and_bad_values(env: Any) -> None:
    _, client = env
    claim = {"subject_id": "ent:fam-alpha-credit", "predicate": "note", "object_value": "x"}
    item = {"record_type": "claim", "op": "claim_create", "payload": claim}
    for extra in ({"title": "Jo is on sick leave"}, {"title": "t", "reason": "Jo is on sick leave"}):
        assert (await client.post("/api/v1/change-sets", headers=ELENA, json={"items": [item], **extra})).status_code == 422
    odd = {**item, "payload": {**claim, "created_by": "Heron", "claim_id": "Heron"}}
    r = await client.post("/api/v1/change-sets", headers=ELENA, json={"title": "t", "items": [odd]})
    assert r.status_code == 201 and "Heron" not in r.text
    bad = {**item, "payload": {**claim, "valid_from": "x"}}
    assert (await client.post("/api/v1/change-sets", headers=ELENA, json={"title": "t", "items": [bad]})).status_code == 422


async def test_older_claim_histories_move_to_their_own_key(env: Any) -> None:
    app, client = env
    ledger = app.state.runtime.registry.ledger
    now = next(v for v in ledger.latest_versions_with_prefix("claim", "") if v.wall_side == "private_side")
    old = "|".join(now.record_id.split("|")[:5])
    with ledger._write() as conn:
        conn.execute(t_versions.update().where(t_versions.c.record_id == now.record_id).values(record_id=old))
    assert ledger.latest_version("claim", now.record_id) is None
    for _ in range(2):
        ledger._split_claim_histories()
    assert ledger.latest_version("claim", now.record_id).content_hash == now.content_hash
    assert ledger.latest_version("claim", old) is None


async def test_settling_public_claims_leaves_a_private_disagreement_alone(env: Any) -> None:
    app, client = env
    store = app.state.runtime.registry.store
    base = {"subject_id": "ent:fam-alpha-credit", "predicate": "terms", "scope_type": "firm", "scope_id": "firm"}
    private = {"wall_side": "private_side", "read_acl_groups": ["firm-all"]}
    hidden = []
    for value in ("Heron 1", "Heron 2"):
        r = await client.post("/api/v1/claims", headers=DEVON, json={**base, **private, "object_value": value})
        if r.status_code == 202:  # private-side text waits for a steward: put it in place directly
            who = (await principal(app, DAVID)).model_copy(update={"wall_side": WallSide.above_the_wall})
            made = await store._inner.write_claim(ClaimCreateInput(**base, **private, object_value=value), principal=who)
            hidden.append(made)
    assert hidden[1].conflict_detected
    for value in ("A", "B"):
        seen = (await client.post("/api/v1/claims", headers=ELENA, json={**base, "object_value": value})).json()
    assert seen["conflict_set_id"] and seen["conflict_set_id"] != hidden[1].conflict_set_id
    url = f"/api/v1/conflicts/{seen['conflict_set_id']}/resolve"
    async with store._inner._engine.begin() as conn:  # an older version could put both sides in one disagreement
        await conn.execute(
            t_conflict_set_members.insert().values(conflict_set_id=seen["conflict_set_id"], claim_id=hidden[0].claim.claim_id)
        )
    r = await client.post(url, headers=DAVID, json={"winning_claim_id": hidden[0].claim.claim_id, "rationale": "r"})
    assert r.status_code == 422, "a private-side claim is answered like an unknown one"
    r = await client.post(url, headers=DAVID, json={"replacement_object_value": "C", "rationale": "r"})
    assert r.status_code == 200, r.text
    for made in hidden:
        assert (await store.get_claim_raw(made.claim.claim_id)).superseded_at is None


async def test_the_template_id_is_for_notes_only(env: Any) -> None:
    _, client = env
    body = {"entity_type": "issuer", "canonical_key": "issuer:solis-medtech", "display_name": "Q"}
    cs = (await _change(client, ELENA, "kf:page-template-zz", body)).json()["change_set"]
    assert (await _decide(client, DAVID, cs["change_id"])).status_code == 200


async def test_a_change_waiting_from_before_the_split_can_still_be_approved(env: Any) -> None:
    app, client = env
    registry = app.state.runtime.registry
    ledger = registry.ledger
    odd = {"scope_type": "firm", "scope_id": "firm", "read_acl_groups": ["firm-all", "unit:team-a1"]}
    made = await registry.store._inner.write_claim(
        ClaimCreateInput(subject_id="ent:fam-alpha-credit", predicate="pc", object_value="A", **odd), principal=await principal(app, DAVID)
    )
    claim = await registry.store.get_claim_raw(made.claim.claim_id)
    registry.store._record_claim(claim, op="baseline")
    items = [{"record_type": "claim", "op": "claim_update", "payload": {"claim_id": claim.claim_id, "object_value": "B"}}]
    cs = (await client.post("/api/v1/change-sets", headers=ELENA, json={"title": "t", "items": items})).json()["change_set"]
    new = cs["items"][0]["record_id"]
    old = "|".join(new.split("|")[:5])
    assert old != new
    stored = ledger.get_change_set(cs["change_id"])
    stored.items[0].record_id = old
    stored.items[0].base_version = 4  # version 4 was a claim with other readers, now in a history of its own
    ledger.save_change_set(stored)
    with ledger._write() as conn:
        conn.execute(t_versions.update().where(t_versions.c.record_id == new).values(record_id=old, version_no=3))
    ledger._split_claim_histories()
    item = ledger.get_change_set(cs["change_id"]).items[0]
    assert (item.record_id, item.base_version) == (new, 3)
    assert ledger.latest_version("claim", new).version_no == 3
    r = await _decide(client, DAVID, cs["change_id"])
    assert r.status_code == 200 and r.json()["change_set"]["status"] == "merged", r.text


def test_org_file_warns_when_no_compliance_reader_can_see_the_private_side(caplog: pytest.LogCaptureFixture) -> None:
    build_org()
    assert "cannot be approved" in caplog.text
    caplog.clear()
    OrgDirectory.load("config/org.example.yaml")
    assert not caplog.text


@pytest.mark.parametrize("who", [ELENA, RACHEL])
async def test_a_change_to_an_unreadable_record_answers_like_an_unknown_id(env: Any, who: dict[str, str]) -> None:
    app, client = env
    store = app.state.runtime.registry.store
    private = "ent:issuer-solis-medtech"
    real = await store.get_entity_raw(private)
    assert real.wall_side == WallSide.private_side

    async def answer(rid: str, item: dict[str, Any]) -> tuple[int, str]:
        r = await client.post("/api/v1/change-sets", headers=who, json={"title": "t", "items": [item]})
        body = r.text.replace(rid, "ID")
        return r.status_code, re.sub(r"cs-[0-9a-f]{12}|(?<=-)[0-9a-f]{8}(?=\")|\d{4}-\d\d-\d\dT[\d:.]+Z", "X", body)

    full = {"entity_type": "concept", "canonical_key": "concept:probe", "display_name": "Probe"}
    for payload in (full, {"description": "Just this"}, {**full, "status": "archived"}):
        got = [
            await answer(rid, {"record_type": "entity", "op": "upsert", "record_id": rid, "base_version": 1, "payload": payload})
            for rid in (private, "ent:no-such-record")
        ]
        assert got[0] == got[1]
    claim = {"predicate": "note", "object_value": "x"}
    got = [
        await answer(rid, {"record_type": "claim", "op": "claim_create", "payload": {**claim, "subject_id": rid}})
        for rid in (private, "ent:no-such-record")
    ]
    assert got[0] == got[1] and got[0][0] == 404
    direct = [await client.post("/api/v1/claims", headers=who, json={**claim, "subject_id": rid}) for rid in (private, "ent:no-such-record")]
    assert direct[0].status_code == direct[1].status_code == 404
    assert direct[0].text.replace(private, "ID") == direct[1].text.replace("ent:no-such-record", "ID")

    # Approving such a change never touches the record that was already there
    cs = (await _change(client, who, private, full)).json()["change_set"]
    merged = (await _decide(client, DAVID, cs["change_id"])).json()["change_set"]
    assert merged["status"] == "merged" and merged["items"][0]["record_id"] != private
    assert await store.get_entity_raw(private) == real


async def _requests(client: Any, who: dict[str, str]) -> dict[str, str]:
    """{words: claim id} of the requests for pages in someone's inbox."""
    items = (await client.get("/api/v1/inbox", headers=who)).json()["items"]
    return {i["object_value"]: i["claim_id"] for i in items if i["predicate"] == "page_request"}


async def test_a_request_for_a_page_reaches_that_unit_and_nobody_else(env: Any) -> None:
    app, client = env

    async def ask(who: dict[str, str], words: str, unit: str = "team-a1") -> Any:
        return await client.post("/api/v1/page-requests", headers=who, json={"words": words, "unit_id": unit})

    for words in ("zebrafish levels", "quokka rates"):
        r = await ask(ELENA, words)
        assert (r.status_code, r.json()) == (201, {"sent": True}), r.text
    found = await _requests(client, RACHEL)
    assert set(found) == {"zebrafish levels", "quokka rates"}  # one does not replace the other
    assert set(await _requests(client, CLAIRE)) == set(found)  # a teammate: the person is told so before sending
    assert (await client.post(f"/api/v1/inbox/{found['quokka rates']}/reject", headers=CLAIRE, json={})).status_code == 403
    for other in (MARCUS,):  # a steward of another team
        assert not await _requests(client, other)
        for path in ("claims?limit=500", "stream?limit=200", "search?q=zebrafish", "wiki/pages/unit:team-a1", "entities/unit:team-a1", "history/claim/" + found["zebrafish levels"]):
            assert "zebrafish levels" not in (await client.get(f"/api/v1/{path}", headers=other)).text, path
    assert (await client.post(f"/api/v1/inbox/{found['quokka rates']}/reject", headers=RACHEL, json={})).status_code == 200
    assert set(await _requests(client, RACHEL)) == {"zebrafish levels"}

    # Two requests are not a disagreement, and one cannot be made a fact
    assert "page_request" not in (await client.get("/api/v1/conflicts", headers=RACHEL)).text
    r = await client.post(f"/api/v1/inbox/{found['zebrafish levels']}/approve", headers=RACHEL, json={})
    assert r.status_code == 422 and "not a fact" in r.text
    # nor changed or made any other way: not by a change set, an edit, or a claim that names someone else as the asker
    wanted = found["zebrafish levels"]
    for patch in ({"epistemic_status": "approved_fact"}, {"object_value": "other words"}, {"is_mandatory": True}):
        for who in (RACHEL, ELENA):
            item = {"record_type": "claim", "op": "claim_update", "record_id": wanted, "payload": {"claim_id": wanted, **patch}}
            assert (await client.post("/api/v1/change-sets", headers=who, json={"title": "t", "items": [item]})).status_code == 422
            assert (await client.patch(f"/api/v1/claims/{wanted}", headers=who, json=patch)).status_code == 422
    forged = {"subject_canonical_key": "unit:team-a1", "predicate": "page_request", "object_value": "x", "scope_type": "team", "scope_id": "team-a1",
              "excerpt": "Asked for by Rachel Kim"}
    for who in (RACHEL, ELENA, DEVON):
        assert (await client.post("/api/v1/claims", headers=who, json=forged)).status_code == 422
        item = {"record_type": "claim", "op": "claim_create", "payload": forged}
        assert (await client.post("/api/v1/change-sets", headers=who, json={"title": "t", "items": [item]})).status_code == 422
    for figure in ("why fund AUM is 5.2bn USD", "Leverage at close was 4.5x per the credit agreement"):  # certain, and only likely to be one
        assert (await ask(ELENA, figure)).status_code == 422

    # The same one again adds nothing, a link is only its words, and one person can have ten waiting
    assert (await ask(ELENA, "Zebrafish  LEVELS")).status_code == (await ask(ELENA, "see [[concept:lost]]")).status_code == 201
    assert set(await _requests(client, RACHEL)) == {"zebrafish levels", "see concept:lost"}
    assert [(await ask(ELENA, f"quagga {w}")).status_code for w in "abcdefghi"] == [201] * 8 + [422]

    assert (await ask(ELENA, "who is on garden leave")).status_code == 422
    assert (await ask(ELENA, "zebrafish", "team-a2")).status_code == 403
    assert (await ask(DEVON, "zebrafish", "firm")).status_code == 403  # the private side
    above = Principal(user_id="a", display_name="A", email="david.chen@meridian.local", wall_side=WallSide.above_the_wall, unit_ids=("firm",))
    with pytest.raises(AuthorizationError):
        page_request(words="zebrafish", unit_id="firm", principal=above, org=app.state.runtime.org)
