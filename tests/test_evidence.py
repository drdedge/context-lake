"""Evidence that is checked, and that goes when the words it was for go (ADR-024)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from context_core.models import Claim, Entity
from test_mcp_curation import CASEY, JORDAN, RILEY, TEAM, Mcp, fb, pat, running
from test_proposals import FACT, approve, file, see, states

pytestmark = pytest.mark.asyncio

QUOTE = {"quote": "WARF is quoted to the nearest whole number", "quote_from": ""}


async def saved_fact(c: Any, **over: Any) -> str:
    done = (await approve(c, JORDAN, (await file(c, JORDAN, FACT | over))["proposal_id"])).json()
    assert set(states(done).values()) == {"saved"}, done
    return await claim_id(c, over.get("text", FACT["text"]))


async def claim_id(c: Any, text: str) -> str:
    return next(x["claim_id"] for x in (await c.get("/api/v1/claims", headers=fb(JORDAN))).json()["claims"] if x["object_value"] == text)


async def raw(app: Any, claim: str) -> Claim:
    found = await app.state.runtime.registry.store.get_claim_raw(claim)
    assert found is not None
    return found


async def correct(c: Any, claim: str, text: str, **over: Any) -> str:
    item = {"key": "fix", "kind": "correct", "claim_id": claim, "text": text, "reason": "Changed"} | over
    done = (await approve(c, JORDAN, (await file(c, JORDAN, item))["proposal_id"])).json()
    assert states(done) == {"fix": "saved"}, done
    return done["items"][0]["change_set_id"]


async def refusal(c: Any, item: dict[str, Any], who: str = JORDAN) -> str:
    filed = await file(c, who, item)
    assert states(filed) == {item["key"]: "refused"}, filed
    return filed["items"][0]["reasons"][0]


async def test_new_words_do_not_keep_the_old_evidence(tmp_path: Path) -> None:
    async with running(tmp_path) as (app, c):
        first = await saved_fact(c, evidence="The March report pack")
        assert (await raw(app, first)).provenance.excerpt == "In the assistant's words, not checked: The March report pack"

        change = await correct(c, first, "CLO WARF is quoted to one decimal place")
        second = await claim_id(c, "CLO WARF is quoted to one decimal place")
        now = (await raw(app, second)).provenance
        assert now.excerpt is None and now.source_system == "correction" and now.promoted_by == JORDAN
        assert (await raw(app, first)).provenance.excerpt  # history keeps it

        # undoing the correction brings back the words with the evidence they had
        r = await c.post(f"/api/v1/change-sets/{change}/revert", headers=fb(JORDAN), json={"reason": "It was right"})
        assert r.status_code < 300, r.text
        undo = r.json()["change_set"]
        if undo["status"] != "merged":
            assert (await c.post(f"/api/v1/change-sets/{undo['change_id']}/approve", headers=fb(CASEY), json={})).status_code == 200
        third = await raw(app, await claim_id(c, FACT["text"]))
        assert third.provenance.excerpt == (await raw(app, first)).provenance.excerpt


async def test_a_tidied_fact_keeps_its_evidence_and_a_changed_sign_does_not(tmp_path: Path) -> None:
    async with running(tmp_path) as (app, c):
        await correct(c, await saved_fact(c, evidence="The pack"), "CLO warf is quoted to the nearest whole number.")
        tidy = await claim_id(c, "CLO warf is quoted to the nearest whole number.")
        assert "The pack" in ((await raw(app, tidy)).provenance.excerpt or "")
        await correct(c, tidy, "CLO warf is not quoted to the nearest whole number.")
        assert (await raw(app, await claim_id(c, "CLO warf is not quoted to the nearest whole number."))).provenance.excerpt is None


async def test_the_reason_is_never_stored_as_evidence(tmp_path: Path) -> None:
    async with running(tmp_path) as (app, c):
        assert (await raw(app, await saved_fact(c))).provenance.excerpt is None


async def test_a_quote_is_checked_shown_and_kept(tmp_path: Path) -> None:
    async with running(tmp_path) as (app, c):
        source = await saved_fact(c)
        item = {"key": "new", "kind": "fact", "to": TEAM, "text": "Reports round WARF", "reason": "It follows", **QUOTE, "quote_from": f"unit:{TEAM}#{source}"}
        filed = await file(c, JORDAN, item)
        shown = (await see(c, JORDAN, filed["proposal_id"]))["items"][0]
        assert shown["proof"] == {"quote": QUOTE["quote"], "id": source, "title": shown["proof"]["title"], "page": f"unit:{TEAM}"}
        assert states((await approve(c, JORDAN, filed["proposal_id"])).json()) == {"new": "saved"}
        kept = (await raw(app, await claim_id(c, "Reports round WARF"))).provenance.excerpt
        assert kept == f"Quoted from the lake: “{QUOTE['quote']}” ({source})"
        # a correction can carry one too
        await correct(c, await claim_id(c, "Reports round WARF"), "Reports always round WARF", quote=QUOTE["quote"], quote_from=source)
        assert (await raw(app, await claim_id(c, "Reports always round WARF"))).provenance.excerpt == kept


async def test_quotes_that_do_not_hold_are_refused(tmp_path: Path) -> None:
    async with running(tmp_path) as (app, c):
        source = await saved_fact(c)
        item = {"key": "new", "kind": "fact", "to": TEAM, "text": "Reports round WARF", "reason": "It follows"}
        assert "not in" in await refusal(c, item | {"quote": "WARF is quoted to two places", "quote_from": source})
        assert "quote_from" in await refusal(c, item | {"quote": "WARF is quoted"})
        assert "not a page" in await refusal(c, item | {"quote": "WARF is quoted", "quote_from": "clm-nothing"})
        itself = {"key": "fix", "kind": "correct", "claim_id": source, "text": "WARF is rounded", "reason": "Shorter", **QUOTE, "quote_from": source}
        assert "other than" in await refusal(c, itself)


async def test_a_quote_never_shows_readers_a_page_they_could_not_open(tmp_path: Path) -> None:
    async with running(tmp_path) as (app, c):
        store = app.state.runtime.registry.store
        for key, groups, wall in (("team", [f"unit:{TEAM}"], "public_side"), ("other", ["group:some-of-them"], "public_side"), ("private", [f"unit:{TEAM}"], "private_side")):
            await store.upsert_entity(Entity(
                entity_id=f"ent-{key}", entity_type="document", canonical_key=f"document:{key}", display_name=f"The {key} page",
                description="The tape arrives on day three.", wall_side=wall, read_acl_groups=groups, write_acl_groups=groups,
            ))
        item = {"key": "new", "kind": "fact", "to": TEAM, "text": "Work starts on day three", "reason": "It follows", "quote": "arrives on day three"}
        assert states(await file(c, RILEY, item | {"quote_from": "document:team"})) == {"new": "ready"}
        # pages the person cannot read answer as if they were not there
        for hidden in ("document:other", "document:private"):  # a key of its own, or it is the item that waits already
            assert "not a page" in await refusal(c, item | {"key": hidden, "quote_from": hidden}, RILEY)

        from context_core.quotes import Quote

        org, pages = app.state.runtime.org, {k: await store.get_entity_raw(f"document:{k}") for k in ("team", "other", "private")}
        quote = {k: Quote("arrives", p, p) for k, p in pages.items()}
        assert quote["team"].open_to([f"unit:{TEAM}"], "public_side", org)
        assert not quote["team"].open_to(["firm-all"], "public_side", org)  # wider than the page
        assert not quote["other"].open_to([f"unit:{TEAM}"], "public_side", org)
        assert not quote["private"].open_to([f"unit:{TEAM}"], "public_side", org)
        assert quote["private"].open_to([f"unit:{TEAM}"], "private_side", org)
        assert not quote["team"].open_to([], "public_side", org)


async def test_evidence_on_a_raw_change_is_checked_for_secrets(tmp_path: Path) -> None:
    async with running(tmp_path) as (_, c):
        claim = await saved_fact(c)
        r = await c.patch(f"/api/v1/claims/{claim}", headers=fb(JORDAN), json={"object_value": "WARF is rounded", "evidence": "password: hunter22"})
        assert r.status_code >= 400 and "hunter22" not in r.text


async def test_search_shows_the_words_that_matched(tmp_path: Path) -> None:
    async with running(tmp_path) as (_, c):
        long = "The trustee sends the tape to the shared mailbox. " * 8 + "Late payments are chased by the reporting desk."
        await saved_fact(c, text=long.strip())
        riley = Mcp(c, await pat(c, RILEY))
        for how in ({"query": "chased payments"}, {"query": "are chased", "match": "exact"}, {"query": "chas.d by", "match": "regex"}):
            hit = next(r for r in (await riley.call("search", **how))["results"] if r["kind"] == "claim")
            assert "chased by" in hit["snippet"] and hit["snippet"].startswith("…") and len(hit["snippet"]) <= 202, (how, hit)
        start = next(r for r in (await riley.call("search", query="trustee tape"))["results"] if r["kind"] == "claim")
        assert start["snippet"].startswith("The trustee sends")


async def test_a_viewer_never_gets_the_words_of_a_wider_page(tmp_path: Path) -> None:
    """A viewer of a team holds the team's group alone, not its business unit's or the firm's."""
    async with running(tmp_path) as (app, c):
        await app.state.runtime.registry.store.upsert_entity(Entity(
            entity_id="ent-wide", entity_type="document", canonical_key="document:wide", display_name="Firm calendar",
            description="The tape arrives on day three.", read_acl_groups=["firm-all"], write_acl_groups=["firm-stewards"],
        ))
        item = {"key": "new", "kind": "fact", "to": TEAM, "text": "Work starts on day three", "reason": "It follows", "quote": "arrives on day three", "quote_from": "document:wide"}
        filed = await file(c, JORDAN, item)
        assert (await see(c, JORDAN, filed["proposal_id"]))["items"][0]["proof"]["title"] == "Firm calendar"  # the person sees it
        done = (await approve(c, JORDAN, filed["proposal_id"])).json()
        kept = (await raw(app, await claim_id(c, item["text"]))).provenance.excerpt or ""
        change = (await c.get(f"/api/v1/change-sets/{done['items'][0]['change_set_id']}", headers=fb(JORDAN))).text
        assert kept.startswith("Checked against a page") and "document:wide" not in kept + change and "arrives on" not in kept + change


async def test_evidence_can_be_given_without_new_words(tmp_path: Path) -> None:
    async with running(tmp_path) as (app, c):
        claim = await saved_fact(c)
        r = await c.patch(f"/api/v1/claims/{claim}", headers=fb(JORDAN), json={"evidence": "The March report pack, page 3"})
        assert r.status_code == 200, r.text
        now = (await raw(app, await claim_id(c, FACT["text"]))).provenance
        assert now.excerpt == "The March report pack, page 3" and now.source_system == "proposal"


async def test_words_nobody_approved_cannot_be_quoted(tmp_path: Path) -> None:
    async with running(tmp_path) as (_, c):
        riley = Mcp(c, await pat(c, RILEY))
        flagged = await riley.call("flag", subject=f"unit:{TEAM}", kind="gap", description="The trustee waived its charges for all vehicles")
        item = {"key": "new", "kind": "fact", "to": TEAM, "text": "There are no trustee charges", "reason": "It follows"}
        assert "approved" in await refusal(c, item | {"quote": "waived its charges", "quote_from": flagged["id"]}, RILEY)


async def test_the_lakes_own_label_is_not_searched(tmp_path: Path) -> None:
    async with running(tmp_path) as (_, c):
        claim = await saved_fact(c, evidence="The Zebrafish pack")
        for q, found in (("Zebrafish", True), ("checked", False)):
            hits = (await c.get(f"/api/v1/search?q={q}", headers=fb(JORDAN))).json()["hits"]
            assert (claim in {h["id"] for h in hits}) is found, q


async def test_settling_a_conflict_with_new_words_drops_the_old_evidence() -> None:
    from context_core.evidence import provenance_after
    from context_core.models import ClaimUpdateInput, Provenance

    held = Claim.model_construct(object_value="Fees fall due in May", provenance=Provenance(excerpt="due in May", evidence_uri="docs/a.md", promoted_by="x"))
    settled = provenance_after(held, ClaimUpdateInput(object_value="Fees fall due in June"))
    assert settled.excerpt is None and settled.evidence_uri is None and settled.promoted_by == "x"
    assert provenance_after(held, ClaimUpdateInput(object_value=None)) is held.provenance
