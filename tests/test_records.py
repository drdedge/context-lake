"""Records: where data lives, who owns it and which procedures use it, and never the figures themselves.

Also how a person's procedure becomes a team's and then a business unit's, always through a steward."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from curation_helpers import CLAIRE, DAVID, DEVON, ELENA, MARCUS, RACHEL, inbox, install_org, principal

from context_core import record_service, records
from context_core.curation import mcp_approval_blocked
from context_core.exceptions import ValidationError
from context_core.moving_numbers import find_moving_numbers, maybe_moving_numbers
from context_core.versioning import Attribution, ChangeItemInput, PromotionContext, current_attribution, load_rules, promotion_context
from context_mcp.curation_tools import tool_flag

SOURCE = {
    "name": "Administrator NAV pack", "summary": "Month-end values from the fund administrator", "owner": "Fund Operations",
    "location": "SharePoint > Fund Ops > NAV packs", "how_to_get": "Open the latest month and use the Summary tab",
    "refresh": "Monthly, fifth working day", "as_of_rule": "Use the last month end that is marked final",
    "figures": [{"name": "Fund AUM", "definition": "Net assets plus undrawn commitments", "main": True}, {"name": "Net IRR"}],
}
SOP = {
    "name": "Monthly investor report", "trigger": "The NAV pack is marked final", "frequency": "monthly", "owner": "Team Alpha",
    "inputs": [{"what": "Fund AUM", "source": "Administrator NAV pack", "from_team": "Team Bravo", "how": "Quoted on page one"}],
    "steps": [
        {"do": "Download the final NAV pack", "system": "SharePoint"},
        {"do": "Fill in the report template", "system": "PowerPoint"},
        {"do": "Send the draft to compliance for review", "check": "Compliance has replied"},
    ],
    "outputs": [{"what": "Investor report", "to_team": "team-a2"}],
    "questions": ["Who signs off when the lead is away?"],
}


@pytest.fixture
async def env(api_app: Any, api_client: Any) -> Any:
    await install_org(api_app)
    return api_app, api_client


async def save(client: Any, who: dict[str, str], kind: str, record: Any = None, **over: Any) -> Any:
    return await client.post("/api/v1/records", headers=who, json={"kind": kind, "record": record, **over})


async def approve(client: Any, who: dict[str, str], change_id: str) -> Any:
    r = await client.post(f"/api/v1/change-sets/{change_id}/approve", headers=who, json={})
    assert r.status_code == 200, r.text
    assert r.json()["change_set"]["status"] == "merged"
    return r.json()["change_set"]


async def share(client: Any, author: dict[str, str], steward: dict[str, str], kind: str, record: Any = None, **over: Any) -> str:
    r = await save(client, author, kind, record, **over)
    assert r.status_code == 202, r.text
    await approve(client, steward, r.json()["change_set_id"])
    return r.json()["id"]


# --- moving figures ---------------------------------------------------------


@pytest.mark.parametrize("text", [
    "Fund AUM is $4.2bn", "AUM of Fund II stood at £310m", "NAV: 1.043", "The fund returned 4.2% in Q3", "Net IRR was 12.4%",
    "$4.2bn of AUM", "composite_nav_usd: 4,500,000,000", "Attribution: 45 bps from credit selection", "Leverage is 5.2x",
    "Fund size $4.2bn", "AUM (USD bn): 4.2", "Cash is $35m", "Fund II is up 3.1% YTD", "Net asset value per share is 104.32",
    "Our target AUM is $5bn and we are at $4.2bn", "Fund AUM is $4.2bn per the documents",
    "Fund fee is 2% and AUM is $4bn", "NAV is 104.32 if you ask",
])
def test_values_that_keep_changing_are_spotted(text: str) -> None:
    assert find_moving_numbers(text)


@pytest.mark.parametrize("text", [
    "Quote leverage as x.x with one decimal", "Leverage must stay below 6x", "Fund AUM comes from the NAV pack on the 5th working day",
    "The performance fee is 20%", "NAV pack arrives at 17.00", "AUM as at 31 December 2026 is in the pack",
    "Net leverage of 5.5x is the covenant", "The return is due on 31 January 2027",
    "Management fee is 1.25% of NAV", "Positions over 3% of NAV need CIO sign-off", "Leverage at close was 4.5x per the credit agreement",
    "The leverage covenant is now 6x", "Fund size at final close was $3.1bn", "If AUM is over $5bn, the lower fee applies",
])
def test_rules_dates_and_pointers_are_not(text: str) -> None:
    assert find_moving_numbers(text) == []


async def test_a_figure_that_may_be_a_lasting_term_goes_to_a_steward_with_a_note(env: Any) -> None:
    _, client = env
    term = TERM
    assert maybe_moving_numbers(term) and not maybe_moving_numbers("Leverage must stay below 6x")
    r = await save(client, ELENA, "sop", SOP | {"exceptions": [term]}, layer="team-a1")
    assert r.status_code == 202 and any("may hold a figure" in n for n in r.json()["notes"])
    filed = (await client.get(f"/api/v1/change-sets/{r.json()['change_set_id']}", headers=RACHEL)).json()
    assert "may hold a figure" in str(filed) and "4.5x" in str(filed)


TERM = "Leverage at close was 4.5x per the credit agreement"


@pytest.mark.parametrize(("who", "status", "extra", "reason", "outcome"), [
    (RACHEL, "convention", {}, "", "merged"),
    (RACHEL, "convention", {"object_value": TERM}, "", "proposed"),
    (RACHEL, "convention", {"context_purpose": TERM}, "", "proposed"),
    (RACHEL, "convention", {}, TERM, "proposed"),  # the reason is kept with the claim
    (ELENA, "unverified_observation", {}, "", "merged"),
    (ELENA, "unverified_observation", {"object_value": TERM}, "", "proposed"),
])
@pytest.mark.parametrize("old_rules", [False, True])
async def test_an_assistant_cannot_merge_an_unsure_figure_unseen(
    env: Any, who: dict[str, str], status: str, extra: dict[str, str], reason: str, outcome: str, old_rules: bool
) -> None:
    app, _ = env
    versions = app.state.runtime.registry.versions
    if old_rules:  # a replacement rules file written before the key existed
        versions.rules.rules = [r for r in versions.rules.rules if r.match.lasting is not False]  # nor any rule built on it
        for rule in versions.rules.rules:
            rule.match.lasting = None
    unit = (await app.state.runtime.registry.store.get_entity_raw("unit:team-a1")).entity_id
    claim = {
        "subject_id": unit, "predicate": "convention", "object_value": "Credit files are kept by quarter",
        "scope_type": "team", "scope_id": "team-a1", "epistemic_status": status, **extra,
    }
    token = promotion_context.set(PromotionContext(source_memory_type="reference"))
    try:
        cs = await versions.propose(
            title="t", items=[ChangeItemInput(record_type="claim", op="claim_create", payload=claim)],
            principal=await principal(app, who), source="harness", reason=reason,
        )
    finally:
        promotion_context.reset(token)
    assert cs.status == outcome, cs.rule_ids
    assert bool(cs.notes) == (outcome == "proposed")
    assert bool(mcp_approval_blocked(cs)) == bool(cs.notes)  # and no assistant approves it either


async def test_a_flag_that_may_hold_a_figure_waits_for_a_steward(env: Any) -> None:
    app, _ = env
    elena = await principal(app, ELENA)
    token = current_attribution.set(Attribution(source="harness"))  # as the server does for assistant requests
    try:
        out = await tool_flag(app.state.runtime.mcp_runtime, elena, subject="unit:team-a1", kind="gap", description=TERM)
    finally:
        current_attribution.reset(token)
    assert out["outcome"] == "awaiting" and out["change_set_id"].startswith("cs-")


def test_a_misspelt_key_in_a_rules_file_is_refused(tmp_path: Any) -> None:
    rules = tmp_path / "rules.yaml"
    rules.write_text("rules:\n  - id: team\n    match: {record_types: [claim], lastng: true}\n    approval: auto\n")
    with pytest.raises(ValueError, match="lastng"):
        load_rules(rules)


async def test_a_moving_figure_is_refused_on_every_shared_route_with_a_pointer_instead(env: Any) -> None:
    app, client = env
    key = await share(client, ELENA, RACHEL, "data_source", SOURCE, layer="team-a1")
    figure = "Fund AUM is $4.2bn"
    unit = (await app.state.runtime.registry.store.get_entity_raw("unit:team-a1")).entity_id
    claim = {"subject_id": unit, "predicate": "observation", "object_value": figure, "scope_type": "team", "scope_id": "team-a1"}
    page = {"title": "Fund size", "summary": figure, "kind": "concept", "unit_id": "team-a1"}
    tries = [
        await client.post("/api/v1/new-page", headers=ELENA, json=page),
        await client.post("/api/v1/claims", headers=RACHEL, json=claim),
        await client.post("/api/v1/change-sets", headers=RACHEL, json={"title": "t", "items": [
            {"record_type": "claim", "op": "claim_create", "payload": claim | {"predicate": "fund_aum", "object_value": "$4.2bn"}}]}),
        await save(client, ELENA, "data_source", {"name": "Size sheet", "summary": figure}, layer="team-a1"),
        await save(client, ELENA, "sop", {"name": "Report", "steps": [{"do": "Check that AUM is $4.2bn"}]}),
    ]
    for r in tries:
        assert r.status_code == 422, r.text
        said = r.json()["error"]["message"]
        assert key in said and "4.2" not in said
    # Someone who cannot read the source is told what to do, not that it exists
    other = await save(client, MARCUS, "data_source", {"name": "Size sheet", "summary": figure}, layer="team-a2")
    assert other.status_code == 422 and "NAV pack" not in other.text


# --- shapes -----------------------------------------------------------------


async def test_unknown_and_missing_fields_are_named(env: Any) -> None:
    _, client = env
    r = await save(client, ELENA, "data_source", {"name": "Pack", "value": "12"})
    assert r.status_code == 422 and "value" in r.text
    assert (await save(client, ELENA, "sop", {"summary": "No name"})).status_code == 422


async def test_a_raw_change_cannot_put_a_malformed_record_on_a_page(env: Any) -> None:
    _, client = env
    page = {"entity_id": "ent-x", "entity_type": "sop", "canonical_key": "sop:x", "display_name": "X", "read_acl_groups": ["unit:team-a1"]}
    for bad in ({"kind": "sop"}, {"kind": "system", "name": "X"}, {"kind": "sop", "name": "X", "questions": ["Who?"]}, "text"):
        item = {"record_type": "entity", "op": "upsert", "record_id": "ent-x", "payload": page | {"attributes": {"record": bad}}}
        r = await client.post("/api/v1/change-sets", headers=RACHEL, json={"title": "t", "items": [item]})
        assert r.status_code == 422, r.text


def test_a_note_reads_back_as_the_same_record() -> None:
    sop = records.parse("sop", SOP)
    kind, again = records.from_note(records.to_note("sop", sop))  # type: ignore[misc]
    assert kind == "sop" and again == sop
    assert records.from_note("---\nkind: sop\n---\n") is None and records.from_note("plain") is None


# --- the personal layer -----------------------------------------------------


async def test_personal_records_are_saved_at_once_for_their_owner_alone(env: Any) -> None:
    app, client = env
    first = await save(client, ELENA, "sop", SOP)
    assert first.status_code == 201 and first.json()["outcome"] == "saved"
    assert "What goes wrong in Monthly investor report, and what do you do then?" in first.json()["gaps"]
    again = await save(client, ELENA, "sop", SOP | {"summary": "Second run"})
    assert again.json()["id"] == first.json()["id"]  # running the baseline twice updates, never duplicates
    mine = (await client.get("/api/v1/records?layer=me", headers=ELENA)).json()["items"]
    assert [(r["id"], r["record"]["summary"]) for r in mine] == [(first.json()["id"], "Second run")]
    for other in (CLAIRE, RACHEL, DAVID):
        seen = await client.get("/api/v1/records", headers=other)
        assert first.json()["id"] not in seen.text and SOP["name"] not in seen.text
        assert all(r["layer"] != "me" for r in seen.json()["items"])
        assert (await client.get(f"/api/v1/records/{first.json()['id']}", headers=other)).status_code == 404
        assert (await save(client, other, "sop", layer="team-a1", based_on=first.json()["id"])).status_code in (403, 404)


async def test_planning_writes_nothing(env: Any) -> None:
    app, client = env
    who = await principal(app, ELENA)
    before = len(await app.state.runtime.registry.store.list_memories(principal=who))
    for layer in ("me", "team-a1"):
        plan = await record_service.plan_record(app.state.runtime, who, kind="sop", fields=SOP, layer=layer)
        assert plan.items and plan.gaps
    assert len(await app.state.runtime.registry.store.list_memories(principal=who)) == before
    assert (await client.get("/api/v1/change-sets?status=proposed", headers=RACHEL)).json()["change_sets"] == []


# --- pointers and links -----------------------------------------------------


async def test_find_data_says_where_a_figure_lives_and_what_uses_it(env: Any) -> None:
    _, client = env
    source = await share(client, ELENA, RACHEL, "data_source", SOURCE, layer="team-a1")
    sop = await share(client, ELENA, RACHEL, "sop", SOP, layer="team-a1")
    for ask in ("fund AUM", "What is our latest assets under management?"):
        found = (await client.get("/api/v1/find-data", params={"what": ask}, headers=CLAIRE)).json()["sources"]
        assert found[0]["id"] == source and found[0]["owner"] == "Fund Operations" and found[0]["figure"]["name"] == "Fund AUM"
        assert [u["id"] for u in found[0]["used_by"]] == [sop]
    outside = await client.get("/api/v1/find-data?what=fund AUM", headers=MARCUS)
    assert outside.status_code == 200 and source not in outside.text and SOURCE["name"] not in outside.text
    # The page shows it, its links work both ways, and search finds words inside the record
    page = (await client.get(f"/api/v1/wiki/pages/{source}", headers=CLAIRE)).json()
    text = str(page)
    assert "Used by" in text and sop in text and "Fund AUM" in text
    detail = (await client.get(f"/api/v1/entities/{source}", headers=CLAIRE)).json()
    assert sop in {b["canonical_key"] for b in detail["backlinks"]}
    hits = (await client.get("/api/v1/search?q=undrawn commitments", headers=CLAIRE)).json()["hits"]
    assert source in {h["canonical_key"] for h in hits}


async def test_a_link_made_before_its_page_exists_joins_up_later(env: Any) -> None:
    _, client = env
    r = await save(client, ELENA, "sop", SOP, layer="team-a1")
    assert any("Administrator NAV pack" in n for n in r.json()["notes"])
    await approve(client, RACHEL, r.json()["change_set_id"])
    source = await share(client, ELENA, RACHEL, "data_source", SOURCE, layer="team-a1")
    links = (await client.get(f"/api/v1/records/{r.json()['id']}", headers=CLAIRE)).json()["links"]
    assert {"field": "source", "id": source, "name": SOURCE["name"]} in links


async def test_a_link_goes_only_to_the_right_kind_of_page(env: Any) -> None:
    _, client = env
    sop = await share(client, ELENA, RACHEL, "sop", SOP, layer="team-a1")
    for system in ({"name": "Closing system", "ref": sop}, sop):
        r = await save(client, ELENA, "data_source", {**SOURCE, "system": system}, layer="team-a1")
        assert r.json()["record"]["system"].get("ref") is None and any("not the kind of page" in n for n in r.json()["notes"])


async def test_a_name_that_two_pages_share_is_left_for_a_person(env: Any) -> None:
    _, client = env
    first = await share(client, ELENA, RACHEL, "system", {"name": "Halden Corvane", "also_called": ["Corvane"]}, layer="team-a1")
    named = {**SOURCE, "system": "Corvane"}
    assert (await save(client, ELENA, "data_source", named, layer="team-a1")).json()["record"]["system"]["ref"] == first
    r = await save(client, ELENA, "system", {"name": "Corvane Reporting", "also_called": ["corvane"]}, layer="team-a1")
    assert any("may already be on file" in n and first in n for n in r.json()["notes"])
    await approve(client, RACHEL, r.json()["change_set_id"])
    second = r.json()["id"]
    r = await save(client, ELENA, "data_source", {**named, "name": "Another pack"}, layer="team-a1")
    assert r.json()["record"]["system"].get("ref") is None
    assert any(first in n and second in n for n in r.json()["notes"])
    # a page's own title counts before the other names of others
    third = await share(client, ELENA, RACHEL, "system", {"name": "Corvane"}, layer="team-a1")
    r = await save(client, ELENA, "data_source", {**named, "name": "A third pack"}, layer="team-a1")
    assert r.json()["record"]["system"]["ref"] == third


async def test_a_record_shared_one_layer_up_does_not_make_its_own_name_ambiguous(env: Any) -> None:
    _, client = env
    team = await share(client, ELENA, RACHEL, "system", {"name": "Halden Corvane"}, layer="team-a1")
    r = await save(client, RACHEL, "system", None, layer="bu-a", based_on=team)
    assert r.status_code == 202 and not any("already be on file" in n for n in r.json()["notes"]), r.text
    for steward in (CLAIRE, RACHEL, DAVID, MARCUS):
        if (await client.post(f"/api/v1/change-sets/{r.json()['change_set_id']}/approve", headers=steward, json={})).status_code == 200:
            break
    pages = (await client.get("/api/v1/records?kind=system", headers=ELENA)).text
    assert team in pages and r.json()["id"] in pages
    source = await save(client, ELENA, "data_source", {**SOURCE, "system": "Halden Corvane"}, layer="team-a1")
    assert source.json()["record"]["system"]["ref"] == team


# --- up the layers ----------------------------------------------------------


async def test_a_procedure_climbs_one_step_at_a_time_through_stewards(env: Any) -> None:
    _, client = env
    mine = (await save(client, ELENA, "sop", SOP)).json()["id"]
    assert (await save(client, ELENA, "sop", layer="bu-a", based_on=mine)).status_code == 422
    r = await save(client, ELENA, "sop", layer="team-a1", based_on=mine)
    assert r.status_code == 202 and "questions" not in r.json()["record"]
    assert (await client.post(f"/api/v1/change-sets/{r.json()['change_set_id']}/approve", headers=ELENA, json={})).status_code == 403
    await approve(client, RACHEL, r.json()["change_set_id"])
    team = r.json()["id"]
    assert (await save(client, ELENA, "sop", layer="bu-a", based_on=team)).status_code == 403  # not a steward of the team
    assert (await save(client, RACHEL, "sop", layer="firm", based_on=team)).status_code == 422
    up = await save(client, RACHEL, "sop", layer="bu-a", based_on=team)
    assert up.status_code == 202
    await approve(client, MARCUS, up.json()["change_set_id"])
    assert "Monthly investor report" in (await client.get("/api/v1/records?layer=bu-a", headers=MARCUS)).text


async def test_a_wider_page_drops_links_its_readers_cannot_open(env: Any) -> None:
    _, client = env
    source = await share(client, ELENA, RACHEL, "data_source", SOURCE, layer="team-a1")
    team = await share(client, ELENA, RACHEL, "sop", SOP, layer="team-a1")
    assert source in (await client.get(f"/api/v1/records/{team}", headers=CLAIRE)).text
    up = await save(client, RACHEL, "sop", layer="bu-a", based_on=team)
    assert source not in str(up.json()["record"])
    assert any("Administrator NAV pack" in n for n in up.json()["notes"])


async def test_a_personal_profile_never_moves_up(env: Any) -> None:
    _, client = env
    mine = (await save(client, ELENA, "profile", {"name": "My work", "role": "Analyst", "works_with": [{"team": "Team Bravo"}]})).json()
    assert mine["record"]["works_with"][0]["team"] == {"ref": "unit:team-a2", "name": "Team Bravo"}
    assert (await save(client, ELENA, "profile", layer="team-a1", based_on=mine["id"])).status_code == 422
    team = await share(client, ELENA, RACHEL, "profile", {"name": "Team Alpha", "responsibilities": ["Investor reporting"]}, layer="team-a1")
    second = await save(client, CLAIRE, "profile", {"name": "Alpha again"}, layer="team-a1")
    assert second.status_code == 422 and team in second.text  # one profile a team, and this adds nothing to it


async def test_colleagues_add_to_a_shared_record_without_wiping_each_other_out(env: Any) -> None:
    _, client = env
    first = {"name": "Team Alpha", "responsibilities": ["Investor reporting"], "systems": ["Ledger"], "works_with": [{"team": "Team Bravo"}]}
    team = await share(client, ELENA, RACHEL, "profile", first, layer="team-a1")
    more = {"name": "Alpha", "role": "Credit research", "systems": ["ledger", "Order book"], "works_with": [{"team": "Team Bravo", "about": "Pricing"}]}
    assert await share(client, CLAIRE, RACHEL, "profile", more, layer="team-a1") == team
    held = (await client.get(f"/api/v1/records/{team}", headers=ELENA)).json()["record"]
    assert held["name"] == "Team Alpha" and held["role"] == "Credit research"
    assert held["responsibilities"] == ["Investor reporting"]
    assert [s["name"] for s in held["systems"]] == ["Ledger", "Order book"]
    assert [w.get("about") for w in held["works_with"]] == [None, "Pricing"]

    source = await share(client, ELENA, RACHEL, "data_source", {"name": "NAV pack", "owner": "Fund Accounting", "figures": [{"name": "AUM"}]}, layer="team-a1")
    also = {"name": "nav pack", "owner": "Someone else's guess", "figures": [{"name": "aum", "how_to_get": "Tab 2"}, {"name": "Leverage"}]}
    assert await share(client, CLAIRE, RACHEL, "data_source", also, layer="team-a1") == source
    held = (await client.get(f"/api/v1/records/{source}", headers=ELENA)).json()["record"]
    assert held["owner"] == "Fund Accounting"
    assert held["figures"] == [{"name": "AUM", "how_to_get": "Tab 2"}, {"name": "Leverage"}]


async def test_two_first_proposals_do_not_make_two_profiles(env: Any) -> None:
    _, client = env
    one = await save(client, ELENA, "profile", {"name": "Team Alpha", "systems": ["Ledger"]}, layer="team-a1")
    two = await save(client, CLAIRE, "profile", {"name": "Alpha", "systems": ["Order book"]}, layer="team-a1")
    await approve(client, RACHEL, one.json()["change_set_id"])
    late = await client.post(f"/api/v1/change-sets/{two.json()['change_set_id']}/approve", headers=RACHEL, json={})
    assert late.status_code == 409 and "Send it again" in late.text
    await share(client, CLAIRE, RACHEL, "profile", {"name": "Alpha", "systems": ["Order book"]}, layer="team-a1")
    held = (await client.get("/api/v1/records?kind=profile&layer=team-a1", headers=ELENA)).json()
    assert "Ledger" in str(held) and "Order book" in str(held)


async def test_a_team_profile_feeds_the_business_unit_through_its_steward(env: Any) -> None:
    _, client = env
    team = await share(client, ELENA, RACHEL, "profile", {"name": "Team Alpha", "systems": ["Ledger"]}, layer="team-a1")
    unit = await share(client, MARCUS, MARCUS, "profile", {"name": "Credit", "systems": ["Order book"]}, layer="bu-a")
    assert (await save(client, ELENA, "profile", layer="bu-a", based_on=team)).status_code == 403
    up = await save(client, RACHEL, "profile", layer="bu-a", based_on=team)
    assert up.status_code == 202, up.text
    await approve(client, MARCUS, up.json()["change_set_id"])
    held = (await client.get(f"/api/v1/records/{unit}", headers=MARCUS)).json()["record"]
    assert held["name"] == "Credit" and [s["name"] for s in held["systems"]] == ["Order book", "Ledger"]


@pytest.mark.parametrize("words", ["Ask claire.bennett@meridian.local", "Ask Claire Bennett first"])
async def test_shared_records_name_teams_not_people(env: Any, words: str) -> None:
    app, client = env
    org = app.state.runtime.org
    key = "claire.bennett@meridian.local"
    org.identities[key] = dataclasses.replace(org.identities[key], display_name="Claire Bennett")
    record = SOP | {"exceptions": [words]}
    assert (await save(client, ELENA, "sop", record)).status_code == 201
    assert (await save(client, ELENA, "sop", record, layer="team-a1")).status_code == 422


async def test_a_raw_page_change_cannot_name_a_person_either(env: Any) -> None:
    _, client = env
    key = await share(client, ELENA, RACHEL, "data_source", SOURCE, layer="team-a1")
    page = (await client.get(f"/api/v1/entities/{key}", headers=RACHEL)).json()["entity"]
    for owner, status in (("claire.bennett@meridian.local", 422), ("Claire Bennett", 422), ("Finance", 202)):
        body = {"attributes": page["attributes"] | {"record": page["attributes"]["record"] | {"owner": owner}}}
        item = {"record_type": "entity", "op": "upsert", "record_id": page["entity_id"], "payload": body}
        r = await client.post("/api/v1/change-sets", headers=ELENA, json={"title": "t", "items": [item]})
        assert (r.status_code == 422) == (status == 422), r.text


async def test_sensitive_topics_never_reach_a_shared_record(env: Any) -> None:
    _, client = env
    r = await save(client, ELENA, "sop", SOP | {"exceptions": ["Jo is on sick leave"]}, layer="team-a1")
    assert r.status_code == 422


async def test_teammates_with_the_same_procedure_are_counted_not_shown(env: Any) -> None:
    _, client = env
    mine = (await save(client, ELENA, "sop", SOP)).json()["id"]
    await save(client, CLAIRE, "sop", SOP | {"name": "Claire version", "summary": "secret wording"})
    await save(client, DEVON, "sop", SOP | {"name": "Private version"})  # other side of the barrier: never counted
    assert "share_procedure" not in {s["kind"] for s in (await inbox(client, ELENA))["suggestions"]}
    await save(client, RACHEL, "sop", SOP | {"name": "Rachel version"})
    box = await inbox(client, ELENA)
    found = next(s for s in box["suggestions"] if s["kind"] == "share_procedure")
    assert found["summary"].startswith("2 teammates") and "secret wording" not in str(box) and "Claire" not in str(box)
    done = await client.post(f"/api/v1/curation/suggestions/{found['id']}/accept", headers=ELENA, json={})
    assert done.status_code == 200, done.text
    assert done.json()["result"]["outcome"] == "awaiting"
    filed = await client.get(f"/api/v1/change-sets/{done.json()['result']['change_set_id']}", headers=RACHEL)
    assert filed.status_code == 200 and "teammates" not in filed.text  # the count is for Elena only
    await approve(client, RACHEL, done.json()["result"]["change_set_id"])
    assert mine and "share_procedure" not in {s["kind"] for s in (await inbox(client, CLAIRE))["suggestions"]}


async def test_sister_teams_with_the_same_procedure_are_told_to_roll_it_up(env: Any) -> None:
    _, client = env
    await share(client, ELENA, RACHEL, "sop", SOP, layer="team-a1")
    await share(client, MARCUS, MARCUS, "sop", SOP | {"name": "Bravo report"}, layer="team-a2")
    box = await inbox(client, RACHEL, role="steward")
    found = [s for s in box["suggestions"] if s["kind"] == "roll_up_procedure"]
    assert len(found) == 1 and "Bravo report" not in str(box)
    done = await client.post(f"/api/v1/curation/suggestions/{found[0]['id']}/accept", headers=RACHEL, json={})
    assert done.json()["result"]["layer"] == "bu-a" and done.json()["result"]["outcome"] == "awaiting"


async def test_a_private_side_record_stays_on_the_private_side(env: Any) -> None:
    app, client = env
    org = app.state.runtime.org
    org.units["team-a1"] = dataclasses.replace(org.units["team-a1"], stewards=(*org.units["team-a1"].stewards, "devon.brooks@meridian.local"))
    key = await share(client, DEVON, DEVON, "data_source", {"name": "Deal room index", "figures": [{"name": "Fund AUM"}]}, layer="team-a1")
    for who in (ELENA, RACHEL):
        assert (await client.get(f"/api/v1/records/{key}", headers=who)).status_code == 404
        for route in ("find-data?what=Fund AUM", "records", "graph"):
            seen = await client.get(f"/api/v1/{route}", headers=who)
            assert seen.status_code == 200 and "Deal room" not in seen.text and key not in seen.text
    refused = await save(client, ELENA, "data_source", {"name": "Size", "summary": "Fund AUM is $4bn"}, layer="team-a1")
    assert "Deal room" not in refused.text


async def test_history_and_undo_work_for_records(env: Any) -> None:
    _, client = env
    key = await share(client, ELENA, RACHEL, "data_source", SOURCE, layer="team-a1")
    edit = await save(client, ELENA, "data_source", SOURCE | {"owner": "Finance"}, layer="team-a1", id=key)
    cs = await approve(client, RACHEL, edit.json()["change_set_id"])
    assert edit.json()["id"] == key
    undone = await client.post(f"/api/v1/change-sets/{cs['change_id']}/revert", headers=RACHEL, json={})
    assert undone.status_code in (200, 201), undone.text
    assert (await client.get(f"/api/v1/records/{key}", headers=CLAIRE)).json()["record"]["owner"] == "Fund Operations"


async def test_an_assistants_edit_waits_even_for_a_steward(env: Any) -> None:
    app, client = env
    key = await share(client, ELENA, RACHEL, "data_source", SOURCE, layer="team-a1")
    rachel = await principal(app, RACHEL)
    out = await record_service.save_record(
        app.state.runtime, rachel, source="harness", kind="data_source", fields=SOURCE | {"owner": "Finance"}, layer="team-a1", id=key
    )
    assert out["outcome"] == "awaiting"
    # Another steward has to look at it, as for every page an assistant edits
    own = await client.post(f"/api/v1/change-sets/{out['change_set_id']}/approve", headers=RACHEL, json={})
    assert own.status_code == 403 and "own change" in own.text


async def test_plan_refuses_a_unit_the_caller_is_not_in(env: Any) -> None:
    app, _ = env
    with pytest.raises((ValidationError, PermissionError)):
        await record_service.plan_record(app.state.runtime, await principal(app, ELENA), kind="system", fields={"name": "CRM"}, layer="team-a2")
