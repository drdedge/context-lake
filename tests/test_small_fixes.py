"""Which of their own assistant's changes a steward may approve alone, and that nothing else gets through (ADR-021)."""

from __future__ import annotations

import gzip
from datetime import timedelta
from pathlib import Path
from string import ascii_lowercase
from typing import Any

import pytest
from curation_helpers import DAVID, ELENA, MARCUS, RACHEL, install_org, principal
from test_mcp_curation import JORDAN, TEAM, fb, running
from test_proposals import approve as approve_proposal
from test_proposals import change_set, file, see, states
from test_records import SOP, SOURCE, TERM, share

from context_core.compression import utc_now
from context_core.exceptions import AuthorizationError
from context_core.models import Entity
from context_core.small_fixes import misspellings
from context_core.versioning import ApprovalRule, Attribution, ChangeItemInput, RuleMatch, current_attribution, load_rules
from context_mcp.curation_tools import tool_flag

TEXT = (
    "Files kept seperate are held for 60 days, and must not be sent on.\n"
    "Ask [[system:vault|the document vault]] or see [[page:gone]] and [[page:old|old rules]].\n"
)
PAGE, OTHER, FIRM = "ent-files", "ent-vault", "ent-firm-files"


def _page(ident: str, key: str, name: str, text: str = "", readers: str = "unit:team-a1", **more: Any) -> Entity:
    stewards = "firm:stewards" if readers == "firm-all" else f"{readers}:stewards"
    return Entity(
        entity_id=ident, entity_type="concept", canonical_key=key, display_name=name, description=text,
        read_acl_groups=[readers], write_acl_groups=[stewards], owner_group=stewards, attributes={"home_unit_id": "team-a1"}, **more,
    )


@pytest.fixture
async def env(api_app: Any, api_client: Any) -> Any:
    await install_org(api_app)
    store = api_app.state.runtime.registry.store
    await store.upsert_entity(_page(PAGE, "concept:files", "Desk file rules", TEXT, aliases=["Filing rules"]))
    await store.upsert_entity(_page(OTHER, "system:document-vault-0a1b2c3d", "The document vault", aliases=["Vault"]))
    await store.upsert_entity(_page("ent-gone", "concept:gone-0a1b2c3d", "Gone"))
    await store.upsert_entity(_page("ent-old", "concept:old-0a1b2c3d", "Old rules", "Superseded. Do not use.", status="merged"))
    return api_app, api_client


async def ask(app: Any, *payloads: dict[str, Any], who: Any = RACHEL, source: str = "harness", record_id: str = PAGE, reason: str = "") -> Any:
    items = [ChangeItemInput(record_type="entity", op="upsert", record_id=p.pop("id", record_id), payload=p) for p in payloads]
    return await app.state.runtime.registry.versions.propose(title="Fix", items=items, principal=await principal(app, who), source=source, reason=reason)


async def alone(app: Any, cs: Any, who: Any = RACHEL) -> bool:
    """Whether the author may approve it."""
    assert cs.status == "proposed"  # never saved without a person
    return app.state.runtime.registry.versions._can_approve(await principal(app, who), cs)[0]


SMALL = [
    {"description": TEXT.replace("kept seperate", "kept separate")},
    {"description": TEXT.replace("[[system:vault|", "[[system:document-vault-0a1b2c3d|")},
    {"description": TEXT.replace("kept seperate", "kept separate").rstrip()},  # as a proposal sends it
]
NOT_SMALL = {
    "a number": {"description": TEXT.replace("60", "90")},
    "a word dropped": {"description": TEXT.replace("must not", "must")},
    "one letter": {"description": TEXT.replace("must not be", "must now be")},
    "a real word swapped": {"description": TEXT.replace("kept", "lost")},
    "a fix with something else": {"description": TEXT.replace("kept seperate", "kept separate").replace("60", "90")},
    "a slip put in": {"description": TEXT.replace("kept", "teh")},
    "the wrong correction": {"description": TEXT.replace("kept seperate", "kept desperate")},
    "punctuation": {"description": TEXT.replace("days, and", "days. and")},
    "a line taken out": {"description": TEXT.split("\n", 1)[1]},
    "a line added": {"description": TEXT + "Send copies to anyone who asks.\n"},
    "spacing": {"description": TEXT.replace("60 days", "60  days")},
    "the title": {"display_name": "Desk file rules, approved"},
    "the kind": {"entity_type": "sop"},
    "the status": {"status": "archived"},
    "the readers": {"read_acl_groups": ["firm-all"], "description": TEXT.replace("kept seperate", "kept separate")},
    "the owner": {"owner_group": "unit:team-a2:stewards", "description": TEXT.replace("kept seperate", "kept separate")},
    "an attribute": {"attributes": {"home_unit_id": "team-a1", "url": "https://files.example"}},
    "a working link": {"description": TEXT.replace("[[system:vault|", "[[concept:files|")},
    "a link's words": {"description": TEXT.replace("[[system:vault|the document vault]]", "[[system:document-vault-0a1b2c3d|the approved vault]]")},
    "a link the words do not name": {"description": TEXT.replace("[[page:gone]]", "[[system:document-vault-0a1b2c3d]]")},
    "a link to nothing": {"description": TEXT.replace("[[system:vault|", "[[system:elsewhere|")},
    "a name dropped": {"aliases": []},
    "a name changed": {"aliases": ["Filing rule"]},
    "another name": {"aliases": ["Filing rules", "Retention of files"]},
    "the title's initials": {"aliases": ["Filing rules", "DFR"]},
    "a claim as a name": {"aliases": ["Filing rules", "Approved for external use"]},
    "a name beside a fix": {"aliases": ["Filing rules", "DFR"], "description": TEXT.replace("kept seperate", "kept separate")},
    "a link without words": {"description": TEXT.replace("[[page:gone]]", "[[concept:gone-0a1b2c3d]]")},
    "a link to a retired page": {"description": TEXT.replace("[[page:old|", "[[concept:old-0a1b2c3d|")},
}


@pytest.mark.parametrize("change", SMALL)
async def test_a_steward_may_approve_their_own_assistants_small_fix(env: Any, change: dict[str, Any]) -> None:
    app, client = env
    cs = await ask(app, dict(change))
    assert cs.rule_ids == ["assistant-small-fix"] and cs.small_fixes and await alone(app, cs)
    r = await client.post(f"/api/v1/change-sets/{cs.change_id}/approve", headers=RACHEL, json={})
    assert r.status_code == 200 and r.json()["change_set"]["status"] == "merged", r.text


@pytest.mark.parametrize("change", NOT_SMALL.values(), ids=NOT_SMALL.keys())
async def test_anything_else_needs_a_second_steward(env: Any, change: dict[str, Any]) -> None:
    app, _ = env
    cs = await ask(app, dict(change))
    assert not cs.small_fixes and not cs.allow_self_approval and not await alone(app, cs)


async def test_a_risky_item_is_not_carried_by_a_small_one(env: Any) -> None:
    app, _ = env
    cs = await ask(app, dict(SMALL[0]), {"id": OTHER, "description": "Open to everyone"})
    assert not cs.small_fixes and not await alone(app, cs)


@pytest.mark.parametrize("text", [
    '"The agent is\nresponsable for it.\nuntil then"', 'Use 5" margins.\n"The agent is\nresponsable for it.\nuntil then"',
    "It reads 'the agent is\nresponsable for it.\nuntil then'", "It is «the agent\nresponsable for it.\nuntil then»",
    "~~~\nall seperated.\n~~~", "<pre>\nall seperated.\n</pre>", "`x`\nFiles seperated.", "The agent is responsable (sic) for it.",
    "## seperate accounts.", "all seperated\n=====", "Files seperated.\n-----", "-----\nFiles seperated.", "Seen on the seperate accounts tab",
    "The folder labeled seperate accounts holds them.", "Type seperate in the box.", "Password is seperate.", "It is known as seperate accounts.",
    "Type this into the box.\nFiles seperated.", "a) Files seperated.", "A. Files seperated.", "iv. Files seperated.",
    "The tab called seperate accounts.", "Save as seperated files.xlsx.", "Look in S:/all seperated files/new.", "Look in all seperated files_new.",
    "- Files seperated.", "* Files seperated.", "1. Files seperated.", "Folders:\nall seperated files.", "Folders:\n\nall seperated files.",
    "- one\nall seperated files.", "| Tab | all seperated files |", "Tab\tall seperated files.", "Tab  all seperated files.", "    all seperated files.",
    "Folder: all seperated files.", "Use *all seperated files* here.", "See [all seperated files](x).", "See [[page:x|all seperated files]].",
])
async def test_words_that_must_stay_letter_for_letter(env: Any, text: str) -> None:
    app, _ = env
    await app.state.runtime.registry.store.upsert_entity(_page("ent-exact", "concept:exact", "Exact words", text))
    fixed = text.replace("seperate", "separate").replace("responsable", "responsible")
    assert fixed != text and not await alone(app, await ask(app, {"description": fixed}, record_id="ent-exact"))


async def test_a_remark_for_the_whole_firm_does_not_save_itself(env: Any) -> None:
    """The flag tool files one for the firm when the person has no team."""
    app, _ = env
    david = (await principal(app, DAVID)).model_copy(update={"unit_ids": ("firm",)})
    token = current_attribution.set(Attribution(source="harness"))
    try:
        firm = await tool_flag(app.state.runtime.mcp_runtime, david, subject="unit:firm", kind="gap", description="No page says who closes the files")
        team = await tool_flag(app.state.runtime.mcp_runtime, await principal(app, ELENA), subject="unit:team-a1", kind="gap", description="No page says who closes the files")
    finally:
        current_attribution.reset(token)
    assert firm.get("outcome") == "awaiting" and "id" in team, firm
    assert "add it in the web app" in firm["note"]  # they may be the only firm steward
    cs = app.state.runtime.registry.versions.get(firm["change_set_id"], david)
    assert cs.rule_ids == ["assistant-firm-wide"] and not await alone(app, cs, DAVID)


def test_above_the_wall_and_no_automatic_small_fix() -> None:
    rules = {r.id: r for r in load_rules().rules}
    assert set(rules["assistant-private-side"].match.wall_sides or []) == {"private_side", "above_the_wall"}
    with pytest.raises(ValueError, match="needs a person"):
        ApprovalRule(id="x", match=RuleMatch(small_fix=True), approval="auto")


async def test_only_that_teams_steward_and_never_by_itself(env: Any) -> None:
    app, _ = env
    assert not await alone(app, await ask(app, dict(SMALL[0]), who=ELENA), ELENA)  # a member
    assert not await alone(app, await ask(app, dict(SMALL[0]), source="agent"))  # not a source this rule names
    unsure = await ask(app, dict(SMALL[0]), reason=TERM)
    assert not await alone(app, unsure) and unsure.rule_ids == ["assistant-contract-term"]


async def test_the_check_is_made_again_on_approval(env: Any) -> None:
    app, client = env
    cs = await ask(app, dict(SMALL[1]))
    assert await alone(app, cs)
    await app.state.runtime.registry.store.upsert_entity(_page("ent-new", "concept:vault-two", "The document vault"))
    r = await client.post(f"/api/v1/change-sets/{cs.change_id}/approve", headers=RACHEL, json={})
    assert r.status_code == 403
    versions = app.state.runtime.registry.versions
    assert not versions.ledger.get_change_set(cs.change_id).allow_self_approval
    with pytest.raises(AuthorizationError):
        await versions.approve(cs.change_id, await principal(app, RACHEL))


async def test_a_page_the_whole_firm_reads_needs_a_second_steward(env: Any) -> None:
    app, _ = env
    await app.state.runtime.registry.store.upsert_entity(_page(FIRM, "concept:firm-files", "Firm file rules", "Files kept seperate.", "firm-all"))
    cs = await ask(app, {"description": "Files kept separate."}, who=DAVID, record_id=FIRM)
    assert cs.rule_ids == ["assistant-firm-wide"] and not await alone(app, cs, DAVID)


async def test_records(env: Any) -> None:
    """A data source: its date and other names are small; where it is, who owns it and how to get it are not."""
    app, client = env
    source = SOURCE | {"last_checked": "2026-11-02", "summary": "Values kept seperate each month."}
    key = await share(client, ELENA, RACHEL, "data_source", source, layer="team-a1")
    await share(client, ELENA, RACHEL, "sop", SOP | {"steps": [{"do": "Open it", "system": "Report builder"}]}, layer="team-a1")
    runtime, rachel = app.state.runtime, await principal(app, RACHEL)

    async def tried(**change: Any) -> bool:
        from context_core.record_service import save_record

        out = await save_record(runtime, rachel, source="harness", kind="data_source", fields=source | change, layer="team-a1", id=key)
        return await alone(app, runtime.registry.versions.get(out["change_set_id"], rachel))

    today = utc_now().date()
    assert await tried(last_checked=today.isoformat())
    assert await tried(summary="Values kept separate each month.")
    assert not await tried(last_checked=(today + timedelta(days=1)).isoformat())
    assert not await tried(last_checked="2026-10-01")
    assert not await tried(last_checked="")
    for risky in (
        {"owner": "Finance"}, {"location": "My desktop"}, {"how_to_get": "Ask anyone"}, {"access": "Everyone"},
        {"system": "SharePoint"}, {"contact": "help@files.example"}, {"figures": SOURCE["figures"][:1]},
        {"also_called": ["Administrator file"]}, {"also_called": ["ANP"]},
        {"last_checked": today.isoformat(), "owner": "Finance"},
    ):
        assert not await tried(**risky), risky


async def test_steps_of_a_procedure_always_need_a_second_steward(env: Any) -> None:
    from context_core.record_service import save_record

    app, client = env
    sop = SOP | {"steps": [{"do": "Check files kept seperate."}], "questions": []}
    key = await share(client, ELENA, RACHEL, "sop", sop, layer="team-a1")
    out = await save_record(
        app.state.runtime, await principal(app, RACHEL), source="harness", kind="sop", layer="team-a1", id=key,
        fields=sop | {"steps": [{"do": "Check files kept separate."}]},
    )
    assert not await alone(app, app.state.runtime.registry.versions.get(out["change_set_id"], await principal(app, RACHEL)))


async def test_a_firm_statement_needs_a_second_steward_and_a_business_units_does_not(env: Any) -> None:
    app, _ = env
    store, versions = app.state.runtime.registry.store, app.state.runtime.registry.versions
    for who, unit, scope, readers, expected in ((DAVID, "firm", "firm", "firm-all", False), (MARCUS, "bu-a", "bu", "unit:bu-a", True)):
        claim = {
            "subject_id": (await store.get_entity_raw(f"unit:{unit}")).entity_id, "predicate": "convention", "object_value": "Keep files by quarter",
            "scope_type": scope, "scope_id": unit, "channel": "directive", "epistemic_status": "convention", "read_acl_groups": [readers],
        }
        cs = await versions.propose(
            title="t", items=[ChangeItemInput(record_type="claim", op="claim_create", payload=claim)], principal=await principal(app, who), source="harness"
        )
        assert await alone(app, cs, who) is expected, cs.rule_ids


async def test_approving_the_proposal_saves_a_small_fix_and_nothing_more(tmp_path: Path) -> None:
    async with running(tmp_path) as (app, c):
        stewards = f"unit:{TEAM}:stewards"
        await app.state.runtime.registry.store.upsert_entity(Entity(
            entity_id="ent-tape", entity_type="concept", canonical_key="concept:tape", display_name="Trustee tape",
            description="It is kept seperate until day five.", read_acl_groups=[f"unit:{TEAM}"], write_acl_groups=[stewards], owner_group=stewards,
        ))
        page = {"key": "tape", "kind": "page", "page": "concept:tape", "to": TEAM, "reason": "Only a typo"}
        fix = await file(c, JORDAN, page | {"text": "It is kept separate until day five."})
        shown = (await see(c, JORDAN, fix["proposal_id"]))["items"][0]
        assert shown["next_step"] == "Saved as soon as you approve" and "seperate becomes separate" in shown["notes"][0]
        done = (await approve_proposal(c, JORDAN, fix["proposal_id"])).json()
        assert states(done) == {"tape": "saved"}
        cs = await change_set(c, JORDAN, done["items"][0]["change_set_id"])
        assert [a["approver_id"] for a in cs["approvals"]] == [cs["author_id"]] and cs["source"] == "harness"

        more = await file(c, JORDAN, page | {"key": "day", "text": "It is kept separate until day nine."})
        assert "other than you" in (await see(c, JORDAN, more["proposal_id"]))["items"][0]["next_step"]
        done = (await approve_proposal(c, JORDAN, more["proposal_id"])).json()
        assert states(done) == {"day": "waiting_for_steward"}
        own = await c.post(f"/api/v1/change-sets/{done['items'][0]['change_set_id']}/approve", headers=fb(JORDAN), json={})
        assert own.status_code == 403

        # Wording edited on the approval page meets the same rule as the assistant's
        edited = await file(c, JORDAN, page | {"key": "again", "text": "It is kept separate until day five. Always."})
        done = (await approve_proposal(c, JORDAN, edited["proposal_id"], edit={"again": "It is kept separate until day six."})).json()
        assert states(done) == {"again": "waiting_for_steward"}


def _one_edit_away(word: str) -> set[str]:
    cuts = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    return {
        *(a + b[1:] for a, b in cuts if b), *(a + b[1] + b[0] + b[2:] for a, b in cuts if len(b) > 1),
        *(a + c + b[1:] for a, b in cuts if b for c in ascii_lowercase), *(a + c + b for a, b in cuts for c in ascii_lowercase),
    }


def test_the_spelling_list_holds_only_slips_with_one_reading() -> None:
    real = set(gzip.decompress((Path(__file__).parent / "fixtures" / "english-words.txt.gz").read_bytes()).decode().split())
    words = misspellings()
    assert len(words) > 150 and len(real) > 100_000
    for wrong, right in words.items():
        assert wrong.isascii() and wrong.isalpha() and wrong.islower() and len(wrong) >= 5, wrong
        assert right in real and wrong not in real, wrong
        assert not (_one_edit_away(wrong) & real) - {right}, wrong


async def test_everyone_who_reads_the_lake_is_told_it_is_internal_only(env: Any) -> None:
    from context_core.layers import INTERNAL_ONLY
    from context_mcp.agent_server import AGENT_INSTRUCTIONS
    from context_mcp.curation_tools import tool_read_lake
    from context_mcp.plain_text import read_text
    from context_mcp.server import SERVER_INSTRUCTIONS

    app, client = env
    assert "internal only" in SERVER_INSTRUCTIONS and "internal only" in AGENT_INSTRUCTIONS
    page = await tool_read_lake(app.state.runtime.mcp_runtime, await principal(app, RACHEL), id="concept:files")
    assert page["use"] == INTERNAL_ONLY and INTERNAL_ONLY in read_text(page)
    assert INTERNAL_ONLY in (await client.get("/agent/v1/layers.md", headers=RACHEL)).text
