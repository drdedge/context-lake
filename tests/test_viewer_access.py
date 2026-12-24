"""Who gets in, and what an assigned viewer can and cannot see.

Every record that a viewer must not see carries the word CANARY, so a leak through any endpoint, tool,
count label or link shows up as that word in a response.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from context_core.compression import utc_now
from context_core.models import Claim, ClaimACL, Entity, KnowledgeItem, Topic, TopicAttachment
from test_auth_modes import portal, org_yaml, running_app  # noqa: F401  (org_yaml is a fixture)
from test_mcp_curation import Mcp

SAM = portal("sam.rivera@meridian.example")  # firm steward
TESS = portal("tess.ward@meridian.example")  # steward of team-a1
VIC = portal("vic.hall@meridian.example")  # member of team-b1
UMA = portal("uma.king@meridian.example")  # private side, member of team-a1 and team-b1
GUEST_EMAIL = "noor.haddad@adviser.example"
GUEST = portal(GUEST_EMAIL)

FIRM, A1, B1 = ["firm-all"], ["unit:team-a1"], ["unit:team-b1"]


async def _seed(store: Any) -> None:
    async def page(eid: str, text: str, groups: list[str], topic: str | None = None, wall: str = "public_side") -> None:
        await store.upsert_entity(
            Entity(
                entity_id=eid, entity_type="concept", canonical_key=f"concept:{eid}", display_name=f"{text} page",
                description=f"{text} description", wall_side=wall, read_acl_groups=groups,
            )
        )
        await store.seed_claim_raw(
            Claim(
                claim_id=f"c-{eid}", subject_id=eid, predicate="observation", object_value=f"{text} claim",
                epistemic_status="approved_fact", acl=ClaimACL(wall_side=wall, read_acl_groups=groups),
            )
        )
        if topic:
            await store.attach_topic(
                TopicAttachment(attachment_id=f"a-{eid}", topic_id=topic, target_type="entity", target_id=eid)
            )

    await store.upsert_topic(Topic(topic_id="topic:rates", slug="rates", pref_label="Rates", related_topic_ids=["topic:other"]))
    await store.upsert_topic(Topic(topic_id="topic:swaps", slug="swaps", pref_label="Swaps", broader_topic_id="topic:rates"))
    await store.upsert_topic(Topic(topic_id="topic:other", slug="canary-topic", pref_label="CANARY topic"))
    await page("rates-1", "Visible rates", FIRM, "topic:rates")
    await page("swaps-1", "Visible swaps", FIRM, "topic:swaps")
    await page("other-1", "CANARY other topic", FIRM, "topic:other")
    await page("loose-1", "CANARY unfiled", FIRM)
    await page("team-1", "CANARY team page in topic", B1, "topic:rates")
    await page("priv-1", "CANARY private in topic", FIRM, "topic:rates", "private_side")
    await page("a1-1", "Alpha", A1)
    await page("a1-priv", "CANARY private alpha", A1, wall="private_side")
    # On a visible page, but only for one team, or on the private side
    for cid, groups, wall in (("c-x1", B1, "public_side"), ("c-x2", FIRM, "private_side")):
        await store.seed_claim_raw(
            Claim(
                claim_id=cid, subject_id="rates-1", predicate="note", object_value="CANARY restricted claim",
                epistemic_status="approved_fact", acl=ClaimACL(wall_side=wall, read_acl_groups=groups),
            )
        )
    for iid, topic, text in (("k-1", "rates", "Visible guide"), ("k-2", "canary-topic", "CANARY guide")):
        await store.upsert_knowledge_item(
            KnowledgeItem(item_id=iid, knowledge_kind="domain_knowledge", display_name=text, slug=iid,
                          source_path=f"{iid}.md", body_markdown=text, topics=[topic])
        )


async def _assign(c: Any, by: dict[str, str], person: str, kind: str, target: str, **extra: Any) -> Any:
    return await c.post(
        "/api/v1/viewers", headers=by, json={"person": person, "target_type": kind, "target_id": target, **extra}
    )


def _routes(app: Any) -> list[tuple[str, str]]:
    """Every lake endpoint as (method, path with placeholders filled in), from the published API description."""
    out = []
    for path, ops in app.openapi()["paths"].items():
        if path.startswith(("/api/v1/", "/agent/")):
            for name in ("id_or_key", "key", "node_id", "subject_id", "record_id"):
                path = path.replace("{%s}" % name, "rates-1")
            path = path.replace("{slug}", "rates").replace("{claim_id}", "c-x1").replace("{record_type}", "topic")
            out += [(m.upper(), path.replace("{", "").replace("}", "")) for m in ops]
    return out


OPEN = {("GET", "/api/v1/health")}


async def test_signed_in_stranger_is_refused_everywhere(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        store = app.state.runtime.registry.store
        await _seed(store)
        _, token = await store.create_api_token(GUEST_EMAIL, "left over")
        routes = _routes(app)
        assert len(routes) > 50
        for method, path in routes:
            if (method, path) in OPEN:
                continue
            headers = {"Authorization": f"Bearer {token}"} if path.startswith("/agent/") else GUEST
            r = await c.request(method, path, headers=headers, params={"origin": "codex"})
            assert r.status_code in (403, 422), (method, path, r.status_code)
            assert "CANARY" not in r.text and "Visible" not in r.text
            if r.status_code == 422:  # the body was rejected before sign-in was looked at; nothing ran
                assert method != "GET", path
        r = await c.post("/mcp/", headers={"Authorization": f"Bearer {token}"}, json={})
        assert r.status_code == 403 and r.json()["error"]["code"] == "no_access"


async def test_no_org_file_means_nobody_gets_in(tmp_path: Path) -> None:
    async with running_app(tmp_path) as (_, c):
        assert (await c.get("/api/v1/me", headers=SAM)).status_code == 403


async def _sweep(app: Any, c: Any, headers: dict[str, str]) -> str:
    """Call every GET endpoint and every assistant tool as this person; return all the text that came back."""
    seen = []
    for method, path in _routes(app):
        if method != "GET" or path.startswith("/agent/") or path == "/api/v1/events":
            continue
        for query in ({}, {"q": "canary"}, {"q": "visible"}, {"query": "canary"}, {"topic": "canary-topic"}, {"include_archived": "true"}):
            seen.append((await c.get(path, headers=headers, params=query)).text)
    seen.append((await c.post("/api/v1/wiki/ask", headers=headers, json={"question": "what about canary claims?"})).text)
    token = (await c.post("/api/v1/tokens", headers=headers, json={"name": "assistant"})).json()["token"]
    seen.append((await c.get("/agent/v1/layers.md", headers={"Authorization": f"Bearer {token}"})).text)
    mcp = Mcp(c, token)
    seen.append(str(await mcp.call("get_context")))
    seen.append(str(await mcp.call("read_wiki_structure")))
    for q in ("restricted", "description", "claim", "page", "guide"):
        seen.append(str(await mcp.call("search", query=q)))
    for key in ("concept:rates-1", "concept:a1-1"):
        seen.append(str(await mcp.rpc("tools/call", {"name": "read", "arguments": {"id": key}})))
    return "\n".join(seen)


async def _assert_hidden(c: Any, headers: dict[str, str]) -> None:
    for eid in ("other-1", "loose-1", "team-1", "priv-1", "a1-priv"):
        for path in (f"/api/v1/entities/{eid}", f"/api/v1/wiki/pages/concept:{eid}", f"/api/v1/claims/c-{eid}"):
            r = await c.get(path, headers=headers)
            assert r.status_code == 404, (path, r.status_code)


async def test_the_sweep_would_notice_a_leak(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        await _seed(app.state.runtime.registry.store)
        text = await _sweep(app, c, VIC)
        for shown in ("CANARY other topic", "CANARY unfiled", "CANARY team page", "CANARY restricted", "CANARY guide", "CANARY topic"):
            assert shown in text, shown


async def test_topic_viewer_sees_only_that_topic(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        await _seed(app.state.runtime.registry.store)
        r = await _assign(c, SAM, GUEST_EMAIL, "topic", "topic:rates", note="Q1 review")
        assert r.status_code == 201, r.text

        me = (await c.get("/api/v1/me", headers=GUEST)).json()
        assert me["access"] == "viewer" and me["viewing_topics"] == ["topic:rates", "topic:swaps"]
        assert me["groups"] == [] and me["units"] == [] and me["memory_enabled"] is False

        await _assert_hidden(c, GUEST)
        text = await _sweep(app, c, GUEST)
        for shown in ("Visible rates claim", "Visible swaps page", "Visible guide"):
            assert shown in text
        assert "CANARY" not in text and "Alpha" not in text
        topics = (await c.get("/api/v1/topics", headers=GUEST)).json()["topics"]
        assert {t["slug"] for t in topics} == {"rates", "swaps"}
        assert "topic:other" not in str(topics)
        paged = (await c.get("/api/v1/entities", headers=GUEST, params={"limit": 1})).json()
        assert "Visible" in str(paged)


async def test_team_viewer_sees_only_that_teams_public_side(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        await _seed(app.state.runtime.registry.store)
        assert (await _assign(c, TESS, GUEST_EMAIL, "unit", "team-a1")).status_code == 201
        await _assert_hidden(c, GUEST)
        text = await _sweep(app, c, GUEST)
        assert "Alpha claim" in text
        assert "CANARY" not in text and "Visible" not in text


async def test_viewing_never_crosses_the_barrier_even_for_the_private_side(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    """A private-side colleague assigned to view a team reads its public-side pages only."""
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        store = app.state.runtime.registry.store
        await _seed(store)
        await store.upsert_entity(
            Entity(entity_id="bu-b-priv", entity_type="concept", canonical_key="concept:bu-a-priv", display_name="CANARY BU",
                   wall_side="private_side", read_acl_groups=["unit:team-c"])
        )
        # Uma already belongs to both teams, so give her a unit she is not in by viewing the scope directly
        auth = app.state.runtime.auth
        uma = await auth.resolve_principal(UMA, store=store)
        from context_core.access import ViewerScope, with_viewing

        seeing = with_viewing(uma, ViewerScope(unit_ids=frozenset({"team-c"})))
        assert seeing.wall_side.value == "private_side" and "unit:team-c" in seeing.groups
        assert await store.get_entity("bu-b-priv", principal=seeing) is None
        assert "CANARY BU" not in str(await store.list_entities(principal=seeing))
        assert "CANARY BU" not in str(await store.list_entities(principal=seeing, limit=None))
        # her own team's private side is unaffected
        assert await store.get_entity("a1-priv", principal=seeing) is not None


async def test_viewers_cannot_change_anything(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        store = app.state.runtime.registry.store
        await _seed(store)
        await _assign(c, SAM, GUEST_EMAIL, "unit", "firm")
        before = await store.get_epochs()
        allowed = {("POST", "/api/v1/wiki/ask"), ("POST", "/api/v1/tokens"), ("DELETE", "/api/v1/tokens/token_id")}
        for method, path in _routes(app):
            if method != "GET" and not path.startswith("/agent/") and (method, path) not in allowed:
                r = await c.request(method, path, headers=GUEST)
                assert r.status_code in (403, 422), (method, path, r.status_code)
        # with bodies that would be valid from a colleague
        for method, path, body in (
            ("POST", "/api/v1/topics", {"slug": "x", "pref_label": "X"}),
            ("PATCH", "/api/v1/topics/topic:rates", {"pref_label": "X"}),
            ("POST", "/api/v1/memory/notes", {"key": "k", "content": "c", "memory_type": "feedback"}),
            ("POST", "/api/v1/change-sets", {"title": "t", "items": [
                {"record_type": "claim", "op": "claim_update", "payload": {"claim_id": "c-rates-1", "object_value": "mine"}}]}),
            ("POST", "/api/v1/viewers", {"person": "a@b.example", "target_type": "unit", "target_id": "firm"}),
        ):
            assert (await c.request(method, path, headers=GUEST, json=body)).status_code == 403, path
        token = (await c.post("/api/v1/tokens", headers=GUEST, json={"name": "a"})).json()["token"]
        mcp = Mcp(c, token)
        assert {t["name"] for t in (await mcp.rpc("tools/list"))["tools"]} == {"get_context", "search", "read", "read_wiki_structure"}
        res = await mcp.rpc("tools/call", {"name": "flag", "arguments": {"subject": "concept:rates-1", "kind": "gap", "description": "x"}})
        assert res["isError"] and "read-only" in str(res)
        assert await store.get_epochs() == before


async def test_colleague_viewing_another_team_reads_but_does_not_write(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        await _seed(app.state.runtime.registry.store)
        page = "/api/v1/entities/a1-1"
        assert (await c.get(page, headers=VIC)).status_code == 404
        row = (await _assign(c, TESS, "vic.hall@meridian.example", "unit", "team-a1")).json()["assignment"]
        assert row["as_member"] and row["target_name"] == "Team A1"
        assert (await c.get(page, headers=VIC)).status_code == 200
        me = (await c.get("/api/v1/me", headers=VIC)).json()
        assert me["access"] == "member" and me["viewing"] == ["team-a1"]
        assert [u["unit_id"] for u in me["units"]] == ["team-b1", "bu-b", "firm"]  # no new layer
        r = await c.post("/api/v1/claims", headers=VIC, json={
            "subject_id": "a1-1", "predicate": "observation", "object_value": "drive-by", "epistemic_status": "unverified_observation",
        })
        assert r.status_code == 403, r.text
        ent = (await app.state.runtime.registry.store.get_entity_raw("a1-1")).model_dump(mode="json")
        r = await c.post("/api/v1/change-sets", headers=VIC, json={
            "title": "t", "items": [{"record_type": "entity", "op": "upsert", "record_id": "a1-1", "payload": {**ent, "description": "mine"}}],
        })
        assert r.status_code == 403, r.text
        # nor suggest a new value for a steward to review, as members of the team can
        suggest = {"title": "t", "items": [{"record_type": "claim", "op": "claim_update", "payload": {"claim_id": "c-a1-1", "object_value": "mine"}}]}
        r = await c.post("/api/v1/change-sets", headers=VIC, json=suggest)
        assert r.status_code == 403 and "read-only" in r.text, r.text
        own = {"title": "t", "items": [{"record_type": "claim", "op": "claim_update", "payload": {"claim_id": "c-rates-1", "object_value": "ours"}}]}
        r = await c.post("/api/v1/change-sets", headers=VIC, json=own)
        assert r.status_code < 300, r.text  # firm-wide pages are still theirs to improve


async def test_viewing_never_counts_as_edit_or_approval_rights(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    """A page everyone reads but only team-b1 edits. Being assigned to view team-b1 must not let Bea in."""
    bea_email = "bea.stone@meridian.example"  # steward of bu-a, not in team-b1
    bea = portal(bea_email)
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        store = app.state.runtime.registry.store
        await _seed(store)
        await store.upsert_entity(
            Entity(entity_id="b1-owned", entity_type="concept", canonical_key="concept:b1-owned", display_name="B1 owned",
                   description="original", read_acl_groups=FIRM, write_acl_groups=B1)
        )
        ent = (await store.get_entity_raw("b1-owned")).model_dump(mode="json")

        async def propose(headers: dict[str, str], text: str) -> dict[str, Any]:
            r = await c.post("/api/v1/change-sets", headers=headers, json={"title": text, "items": [
                {"record_type": "entity", "op": "upsert", "record_id": "b1-owned", "payload": {**ent, "description": text}},
            ]})
            assert r.status_code in (200, 201, 202), r.text
            body = r.json()
            return body.get("change_set", body)

        async def state() -> str:
            return (await store.get_entity_raw("b1-owned")).description

        pending = (await propose(TESS, "from tess"))["change_id"]
        approve = f"/api/v1/change-sets/{pending}/approve"
        fact = {"subject_id": "b1-owned", "predicate": "observation", "object_value": "x", "epistemic_status": "approved_fact"}
        before = [(await c.post(approve, headers=bea, json={})).status_code, (await c.post("/api/v1/claims", headers=bea, json=fact)).status_code]
        assert before[0] == 403

        assert (await _assign(c, SAM, bea_email, "unit", "team-b1")).status_code == 201
        assert "unit:team-b1" in (await c.get("/api/v1/me", headers=bea)).json()["groups"]
        after = [(await c.post(approve, headers=bea, json={})).status_code, (await c.post("/api/v1/claims", headers=bea, json=fact)).status_code]
        assert after == before
        assert (await propose(bea, "from bea"))["status"] == "proposed"
        assert await state() == "original"
        # someone who really is in team-b1 still can
        assert (await c.post(approve, headers=VIC, json={})).status_code == 200
        assert await state() == "from tess"


async def test_outside_viewers_cannot_read_pending_changes(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        store = app.state.runtime.registry.store
        await _seed(store)
        await _assign(c, SAM, GUEST_EMAIL, "unit", "firm")
        ent = (await store.get_entity_raw("rates-1")).model_dump(mode="json")
        r = await c.post("/api/v1/change-sets", headers=VIC, json={"title": "Secret plan", "items": [
            {"record_type": "entity", "op": "upsert", "record_id": "rates-1", "payload": {**ent, "description": "unreviewed"}},
        ]})
        change_id = r.json().get("change_set", r.json())["change_id"]
        assert (await c.get(f"/api/v1/change-sets/{change_id}", headers=GUEST)).status_code == 403
        for headers, refused in ((GUEST, True), (VIC, False)):
            token = (await c.post("/api/v1/tokens", headers=headers, json={"name": "a"})).json()["token"]
            res = await Mcp(c, token).rpc("tools/call", {"name": "read", "arguments": {"id": change_id}})
            assert bool(res.get("isError")) is refused
            assert ("Secret plan" in str(res)) is not refused


async def test_access_for_outsiders_always_ends(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (_, c):
        guest = (await _assign(c, TESS, GUEST_EMAIL, "unit", "team-a1")).json()["assignment"]
        assert guest["expires_at"][:10] == (utc_now() + timedelta(days=90)).date().isoformat()
        too_long = await _assign(c, SAM, GUEST_EMAIL, "unit", "team-b1", expires_in_days=366)
        assert too_long.status_code == 422
        colleague = (await _assign(c, TESS, "vic.hall@meridian.example", "unit", "team-a1")).json()["assignment"]
        assert colleague["expires_at"] is None  # theirs ends when they leave the organisation file


async def test_outsider_who_joined_and_left_does_not_get_old_access_back(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    original = Path(org_yaml).read_text(encoding="utf-8")
    async with running_app(tmp_path, org_config=org_yaml) as (_, c):
        assert (await _assign(c, TESS, GUEST_EMAIL, "unit", "team-a1")).status_code == 201
        assert (await c.get("/api/v1/me", headers=GUEST)).json()["access"] == "viewer"
    async with running_app(tmp_path, org_config=org_yaml) as (_, c):  # an ordinary restart changes nothing
        assert (await c.get("/api/v1/me", headers=GUEST)).status_code == 200
    joined = original.replace("identities:", f"identities:\n  - email: {GUEST_EMAIL}", 1)
    assert joined != original
    Path(org_yaml).write_text(joined, encoding="utf-8")
    async with running_app(tmp_path, org_config=org_yaml) as (_, c):
        assert (await c.get("/api/v1/me", headers=GUEST)).json()["access"] == "member"
    Path(org_yaml).write_text(original, encoding="utf-8")
    async with running_app(tmp_path, org_config=org_yaml) as (_, c):
        assert (await c.get("/api/v1/me", headers=GUEST)).status_code == 403
        rows = (await c.get("/api/v1/viewers", headers=TESS, params={"include_ended": True})).json()["assignments"]
        assert rows[0]["ended_by"] == "system:now-in-organisation-file"


async def test_refusals_are_logged(tmp_path: Path, org_yaml: str, caplog: Any) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (_, c):
        await c.get("/api/v1/me", headers=GUEST)
    assert any("Refused" in r.message and GUEST_EMAIL in r.message for r in caplog.records)


async def test_who_may_assign(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        await _seed(app.state.runtime.registry.store)
        for by, kind, target, status in (
            (TESS, "unit", "team-a1", 201),
            (TESS, "unit", "team-b1", 403),
            (TESS, "unit", "firm", 403),
            (TESS, "topic", "topic:rates", 403),
            (VIC, "unit", "team-b1", 403),
            (SAM, "unit", "team-b1", 201),
            (SAM, "topic", "topic:rates", 201),
            (SAM, "topic", "topic:nope", 404),
            (SAM, "unit", "team-nope", 404),
            (SAM, "topic", "topic:rates", 422),  # already assigned
        ):
            r = await _assign(c, by, GUEST_EMAIL, kind, target)
            assert r.status_code == status, (kind, target, r.text)
        assert (await _assign(c, SAM, "vic.hall@meridian.example", "topic", "topic:rates")).status_code == 422
        assert (await _assign(c, SAM, "vic.hall@meridian.example", "unit", "team-b1")).status_code == 422

        mine = (await c.get("/api/v1/viewers", headers=TESS)).json()
        assert {a["target_id"] for a in mine["assignments"]} == {"team-a1"}
        assert [t["target_id"] for t in mine["can_assign"]] == ["team-a1"]
        assert (await c.get("/api/v1/viewers", headers=VIC)).json() == {"assignments": [], "can_assign": []}
        everything = (await c.get("/api/v1/viewers", headers=SAM)).json()
        assert len(everything["assignments"]) == 3
        other = next(a for a in everything["assignments"] if a["target_id"] == "team-b1")
        assert (await c.delete(f"/api/v1/viewers/{other['assignment_id']}", headers=TESS)).status_code == 404


async def test_ending_expiry_and_leavers_close_access_at_once(tmp_path: Path, org_yaml: str) -> None:  # noqa: F811
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        rt = app.state.runtime
        store = rt.registry.store
        row = (await _assign(c, TESS, GUEST_EMAIL.upper(), "unit", "team-a1", note="audit")).json()["assignment"]
        token = (await c.post("/api/v1/tokens", headers=GUEST, json={"name": "a"})).json()["token"]
        bearer = {"Authorization": f"Bearer {token}"}
        assert (await c.get("/agent/v1/layers.md", headers=bearer)).status_code == 200
        assert (await c.delete(f"/api/v1/viewers/{row['assignment_id']}", headers=TESS)).status_code == 200
        assert (await c.get("/api/v1/me", headers=GUEST)).status_code == 403
        assert (await c.get("/agent/v1/layers.md", headers=bearer)).status_code == 403
        kept = (await c.get("/api/v1/viewers", headers=TESS, params={"include_ended": True})).json()["assignments"]
        assert kept[0]["ended_by"] == "tess.ward@meridian.example" and kept[0]["note"] == "audit"
        assert (await c.delete(f"/api/v1/viewers/{row['assignment_id']}", headers=TESS)).status_code == 404

        common = {"person": GUEST_EMAIL, "as_member": False, "target_type": "unit", "target_id": "team-a1", "assigned_by": "t"}
        await store.add_viewer_assignment(**common, expires_at=utc_now() - timedelta(seconds=1))
        assert (await c.get("/api/v1/me", headers=GUEST)).status_code == 403

        # A colleague's assignment does not outlive their place in the organisation file
        await _assign(c, TESS, "vic.hall@meridian.example", "unit", "team-a1")
        assert (await c.get("/api/v1/me", headers=VIC)).status_code == 200
        rt.org.identities.pop("vic.hall@meridian.example")
        rt.org._alias_index.pop("vic.hall@meridian.example")
        from dataclasses import replace

        rt.org.units["team-b1"] = replace(rt.org.units["team-b1"], members=())
        assert (await c.get("/api/v1/me", headers=VIC)).status_code == 403


async def test_demo_guest_is_refused_until_assigned(api_client: Any) -> None:
    guest = {"X-Mock-User": "user:guest-viewer"}
    r = await api_client.get("/api/v1/me", headers=guest)
    assert r.status_code == 403 and r.json()["error"]["code"] == "no_access"
    steward = {"X-Mock-User": "user:fund-steward"}
    topic = (await api_client.get("/api/v1/topics", headers=steward)).json()["topics"][0]
    r = await _assign(api_client, steward, GUEST_EMAIL, "topic", topic["topic_id"])
    assert r.status_code == 201, r.text
    assert (await api_client.get("/api/v1/me", headers=guest)).json()["access"] == "viewer"


@pytest.mark.parametrize("surface", ["/api/v1/me", "/agent/v1/layers.md"])
async def test_mock_mode_refuses_real_tokens(api_client: Any, surface: str) -> None:
    assert (await api_client.get(surface, headers={"Authorization": "Bearer eyJhbGciOiJub25lIn0.e30."})).status_code == 401
