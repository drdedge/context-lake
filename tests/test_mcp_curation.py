"""Curation MCP surface over the token surface: personal access tokens, JSON-RPC over POST /mcp/.

portal auth with the example org (CLO Analytics: Jordan steward, Casey and Riley members, all public side).
"""

from __future__ import annotations

import asyncio
import json
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import REPO_ROOT, get_create_app

pytestmark = pytest.mark.asyncio

SLUG = "owner/ecl"
D = "@meridian.example"
RILEY = f"riley.patel{D}"
CASEY = f"casey.nguyen{D}"
JORDAN = f"jordan.lee{D}"  # steward of team-clo-analytics and bu-structured-credit
TEAM = "team-clo-analytics"
NOTE = "Quote CLO WARF to the nearest whole number in reports"

CONTRACT_TOOLS = {
    "get_context", "search", "read", "remember", "sync_memories", "curation_inbox",
    "promote", "propose", "propose_correction", "flag", "decide",
}


def fb(email: str) -> dict[str, str]:
    return {"X-Portal-Email": email, "X-Portal-User": email.split("@")[0], "X-Portal-App": SLUG}


@asynccontextmanager
async def running(tmp_path: Path):
    org = tmp_path / "org.yaml"
    shutil.copy(REPO_ROOT / "config" / "org.example.yaml", org)
    app = get_create_app()(
        db_path=tmp_path / "lake.sqlite3", runtime_dir=tmp_path, repo_root=REPO_ROOT,
        seed_fixtures=False, auth_mode="portal", portal_app=SLUG, portal_prefix="X-Portal-",
        default_user_id=None, org_config=org,
    )
    ready, stop = asyncio.Event(), asyncio.Event()
    err: list[BaseException] = []

    async def _run() -> None:
        try:
            async with app.router.lifespan_context(app):
                ready.set()
                await stop.wait()
        except BaseException as exc:  # noqa: BLE001
            err.append(exc)
            ready.set()

    task = asyncio.create_task(_run())
    await ready.wait()
    if err:
        await task
        raise err[0]
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
            yield app, c
    finally:
        stop.set()
        await task


class Mcp:
    """Minimal JSON-RPC client for the stateless /mcp endpoint, authenticated with a PAT."""

    def __init__(self, client: httpx.AsyncClient, token: str) -> None:
        self.c = client
        self.h = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        self.n = 0

    async def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.n += 1
        r = await self.c.post("/mcp/", headers=self.h, json={"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})
        assert r.status_code == 200, r.text
        body = r.json()
        assert "error" not in body, body
        return body["result"]

    async def call(self, name: str, **args: Any) -> dict[str, Any]:
        res = await self.rpc("tools/call", {"name": name, "arguments": args})
        assert not res.get("isError"), res
        return res["structuredContent"]


async def pat(c: httpx.AsyncClient, email: str) -> str:
    r = await c.post("/api/v1/tokens", headers=fb(email), json={"name": "laptop"})
    assert r.status_code == 201, r.text
    return r.json()["token"]


@pytest.mark.usefixtures("direct_changes")
async def test_curation_tools_round_trip_with_pats(tmp_path: Path) -> None:
    async with running(tmp_path) as (app, c):
        riley, casey, jordan = [Mcp(c, await pat(c, e)) for e in (RILEY, CASEY, JORDAN)]

        init = await riley.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}})
        assert init.get("instructions")
        names = {t["name"] for t in (await riley.rpc("tools/list"))["tools"]}
        assert names == CONTRACT_TOOLS | {"read_wiki_structure", "find_data", "domain_work", "contribute_guide"}
        assert "curate" in {p["name"] for p in (await riley.rpc("prompts/list"))["prompts"]}
        prompt = await riley.rpc("prompts/get", {"name": "curate", "arguments": {}})
        assert "curation_inbox" in json.dumps(prompt)

        # remember / sync_memories (personal layer, no review)
        mem = (await riley.call("remember", key="warf", content=NOTE, memory_type="feedback"))["memory"]
        sync = await casey.call(
            "sync_memories", origin="claude-code",
            items=[{"external_key": "proj/warf", "memory_type": "feedback", "name": "warf", "description": "", "content": NOTE},
                   {"external_key": "proj/key", "memory_type": "reference", "name": "k", "description": "", "content": "key AKIAABCDEFGHIJKLMNOP"}],
        )
        assert sync["created"] == ["proj/warf"] and sync["skipped"][0]["external_key"] == "proj/key"
        await jordan.call("remember", key="warf", content=NOTE + " please", memory_type="feedback")

        # get_context and the inbox: counts only
        ctx = await riley.call("get_context", task="write the monthly report")
        assert set(ctx) >= {"markdown", "etag", "units", "pending"}
        assert ctx["pending"]["suggestions"] >= 1
        box = await riley.call("curation_inbox", role="mine")
        sug = next(s for s in box["suggestions"] if s["kind"] == "promote_corroborated")
        assert "2 teammates" in sug["summary"] and "casey" not in json.dumps(box).lower() and "jordan" not in json.dumps(box).lower()

        # promote: two corroborators, public side, fact -> auto-merged and stewards notified
        args = dict(sug["next_call"]["args"])
        args["channel"] = "fact"
        out = await riley.call("promote", **args)
        assert out["outcome"] == "auto_merged", out
        stew = await jordan.call("curation_inbox", role="steward")
        assert any(n["change_set_id"] == out["change_set_id"] for n in stew["recent_auto_merges"])

        # read the change set, search for the claim, read the claim and the team page
        cs = await riley.call("read", id=out["change_set_id"])
        assert cs["kind"] == "change_set" and NOTE in cs["markdown"]
        found = await riley.call("search", query="WARF whole number", layer="team", kind="claim")
        claim_id = found["results"][0]["id"]
        assert found["results"][0]["layer"] == "team"
        cl = await riley.call("read", id=claim_id)
        assert cl["kind"] == "claim" and f"[[unit:{TEAM}]]" in cl["markdown"] and cl["provenance"]["suggestion_id"] == sug["id"]
        page = await riley.call("read", id=f"unit:{TEAM}")
        assert page["kind"] == "page" and page["markdown"]
        mine = await riley.call("search", query="WARF whole number", kind="memory")
        assert [r["id"] for r in mine["results"]] == [mem["memory_id"]]

        # propose_correction by a member waits; the steward approves a team fact over MCP
        corr = await riley.call(
            "propose_correction", claim_id=claim_id, action="correct",
            new_statement="Quote CLO WARF to one decimal place in reports", rationale="Desk standard changed",
        )
        assert corr["outcome"] == "awaiting"
        dec = await jordan.call("decide", id=corr["change_set_id"], decision="approve", note="ok")
        assert dec["status"] == "merged"

        # a directive needs the web inbox: decide refuses and returns a link
        other = (await riley.call("remember", key="tape", content="Use the trustee tape as the source of record for CLO pools", memory_type="project"))["memory"]
        d = await riley.call("promote", source_id=other["memory_id"], target_unit=TEAM, channel="directive",
                             statement="Use the trustee tape as the source of record for CLO pools", rationale="Team rule")
        assert d["outcome"] == "awaiting"
        refused = await jordan.call("decide", id=d["change_set_id"], decision="approve")
        assert refused["status"] == "proposed" and refused["web_url"].endswith(d["change_set_id"]) and refused["refused"]

        # sensitive text is rejected before any change set exists
        bad = await riley.call("promote", source_id=other["memory_id"], target_unit=TEAM, channel="fact",
                               statement="Casey resigned and is on garden leave", rationale="FYI")
        assert bad["outcome"] == "rejected" and "change_set_id" not in bad

        # flag, then dismiss and snooze suggestions with decide
        flag = await riley.call("flag", subject=f"unit:{TEAM}", kind="gap", description="No owner for the trustee tape loader")
        assert flag["id"] and flag["scope"] == f"team:{TEAM}"
        await riley.call("remember", key="irr", content="Always report IRR to one decimal place", memory_type="feedback")
        fresh = [s for s in (await riley.call("curation_inbox"))["suggestions"] if s["kind"] == "promote_feedback"]
        assert fresh
        assert (await riley.call("decide", id=fresh[0]["id"], decision="snooze"))["status"] == "snoozed"

        # remember delete
        gone = await riley.call("remember", key="irr", content="", delete=True)
        assert gone["deleted"] is True


async def test_curate_guidance_comes_from_skill_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from context_mcp import server

    skill = tmp_path / "SKILL.md"
    skill.write_text("---\nname: ecl-curate\ndescription: x\n---\n\n# Curate\n\nKeep sensitive notes personal.\n", encoding="utf-8")
    monkeypatch.setenv("ECL_SKILL_PATH", str(skill))
    text = server.skill_instructions()
    assert text.startswith("# Curate") and "name: ecl-curate" not in text
    monkeypatch.setenv("ECL_SKILL_PATH", str(tmp_path / "missing.md"))
    assert server.skill_instructions() == server.SERVER_INSTRUCTIONS
    monkeypatch.delenv("ECL_SKILL_PATH")
    assert server._skill_path() == REPO_ROOT / "plugin" / "skills" / "ecl-curate" / "SKILL.md"
