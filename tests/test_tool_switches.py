"""Labels on every tool, and the switches a firm sets in the organisation file (ADR-022)."""

from __future__ import annotations

import re
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from conftest import REPO_ROOT
from context_api.deps import ASSISTANT_ROUTES
from context_core.assistant_tools import AGENT_TOOLS, ASSISTANT_TOOLS, ToolSwitchedOffError, check_call, switched_off_from_dict
from context_core.org import OrgDirectory
from test_hosted_agents import Agent, LEAD, new_key, org_of
from test_auth_modes import portal, running_app
from test_mcp_curation import CASEY, JORDAN, NOTE, RILEY, SLUG, TEAM, Mcp, fb, pat, running

pytestmark = pytest.mark.asyncio

NOTES, CHANGES = ({n for n, s in ASSISTANT_TOOLS.items() if s.group == g} for g in ("notes", "changes"))
ITEM = {"note": {"title": "t", "text": "x"}, "fact": {"to": TEAM, "text": "x"}, "gap": {"to": TEAM, "text": "x"}, "correct": {"claim_id": "c", "text": "x"}, "retire": {"claim_id": "c"}, "promote": {"to": TEAM, "based_on": "m"}}
SOP = {"key": "k", "kind": "sop", "title": "Monthly report", "text": "x", "fields": {"trigger": "Month end", "steps": [{"do": "Pull the tape"}]}}


@asynccontextmanager
async def switched(tmp_path: Path, *off: str):
    """The example firm with these switched off, as the organisation file would do it."""
    async with running(tmp_path) as (app, c):
        app.state.runtime.org.switched_off = switched_off_from_dict({"switched_off": list(off)})
        yield app, c


async def names(mcp: Mcp) -> set[str]:
    return {t["name"] for t in (await mcp.rpc("tools/list"))["tools"]}


async def refused(mcp: Mcp, name: str, **args: Any) -> str:
    res = await mcp.rpc("tools/call", {"name": name, "arguments": args})
    assert res.get("isError"), res
    return res["content"][0]["text"]


async def test_every_tool_is_labelled(tmp_path: Path) -> None:
    async with running(tmp_path) as (app, c):
        mcp = Mcp(c, await pat(c, RILEY))
        listed = (await mcp.rpc("tools/list"))["tools"]
        assert {t["name"] for t in listed} == set(ASSISTANT_TOOLS)
        page = (await c.get("/api/v1/tools", headers=fb(RILEY))).json()
        assert [t["name"] for t in page["agents"]["tools"]] == list(AGENT_TOOLS)
        for tool, spec in [(t, ASSISTANT_TOOLS[t["name"]]) for t in listed] + [(t, AGENT_TOOLS[t["name"]]) for t in page["agents"]["tools"]]:
            assert tool["title"] == tool["annotations"]["title"] == spec.title
            assert {k: type(v) for k, v in tool["annotations"].items() if k != "title"} == dict.fromkeys(("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"), bool)
            assert tool["annotations"]["readOnlyHint"] is (spec.group == "read")
            assert len(tool["name"]) <= 64
        labels = {**{t["name"]: t["annotations"] for t in page["agents"]["tools"]}, **{t["name"]: t["annotations"] for t in listed}}
        assert {n for n, a in labels.items() if a["destructiveHint"]} == {"remember", "sync_memories", "decide", "list_work"}
        # the page shows what a client is given, and every tool has an address or says it has none
        seen = {t["name"]: t for t in page["assistants"]["tools"]}
        for t in listed:
            assert (seen[t["name"]]["description"], seen[t["name"]]["input_schema"]) == (t["description"], t["inputSchema"])
        assert seen["search"]["http"] == ["GET /agent/v1/search"] and all(t["on"] for t in seen.values())
        token = (await c.get("/agent/v1/tools", headers={"Authorization": f"Bearer {await pat(c, RILEY)}"})).json()
        assert token == page["assistants"]


@pytest.mark.usefixtures("direct_changes")
async def test_labels_follow_the_direct_setting(tmp_path: Path) -> None:
    async with running(tmp_path) as (_, c):
        tools = {t["name"]: t["annotations"] for t in (await c.get("/api/v1/tools", headers=fb(RILEY))).json()["assistants"]["tools"]}
        assert tools["propose_correction"]["destructiveHint"] and not tools["promote"]["idempotentHint"]


async def test_reading_only(tmp_path: Path) -> None:
    async with switched(tmp_path, "notes", "changes") as (app, c):
        token = await pat(c, JORDAN)
        mcp, bearer = Mcp(c, token), {"Authorization": f"Bearer {token}"}
        assert await names(mcp) == {n for n, s in ASSISTANT_TOOLS.items() if s.read_only}
        for name in NOTES | CHANGES:
            assert "tool_switched_off" in await refused(mcp, name), name
        for (method, path), tool in ASSISTANT_ROUTES.items():
            r = await c.request(method, path.replace("{proposal_id}", "prop-x"), headers=bearer, json={} if method == "POST" else None)
            off = tool in NOTES | CHANGES
            assert (r.status_code == 403 and r.json()["error"]["code"] == "tool_switched_off") is off, (path, r.text)
        state = {t["name"]: t["on"] for t in (await c.get("/agent/v1/tools", headers=bearer)).json()["tools"]}
        assert {n for n, on in state.items() if not on} == NOTES | CHANGES
        # a person's own work in the web app is not touched
        saved = await c.post("/api/v1/memory/notes", headers=fb(JORDAN), json={"scope_type": "user", "key": "k", "content": "mine"})
        assert saved.status_code < 300, saved.text


async def test_the_hashed_name_of_a_tool_is_no_way_round(tmp_path: Path) -> None:
    from fastmcp.server.providers.addressing import hash_tool, hashed_backend_name

    async with switched(tmp_path, "propose") as (_, c):
        mcp = Mcp(c, await pat(c, RILEY))
        for name in ("propose", hashed_backend_name("enterprise-context-lake", "propose"), f"{hash_tool('enterprise-context-lake', 'propose')}_propose", "Propose", " propose"):
            await refused(mcp, name, title="t", items=[{"key": "k", "kind": "note", "title": "t", "text": "x"}])
        assert not (await c.get("/api/v1/proposals", headers=fb(RILEY))).json()["proposals"]


@pytest.mark.parametrize(("off", "kinds"), [
    ("notes", {"note"}), ("promote", {"promote"}), ("propose_correction", {"correct", "retire"}), ("flag", {"gap"}), ("sync_memories", set()),
])
async def test_propose_is_no_way_round_another_switch(tmp_path: Path, off: str, kinds: set[str]) -> None:
    async with switched(tmp_path, off) as (_, c):
        token = await pat(c, RILEY)
        for kind, fields in ITEM.items():
            args = {"title": "t", "items": [{"key": "k", "kind": kind, **fields}]}
            over_http = await c.post("/agent/v1/proposals", headers={"Authorization": f"Bearer {token}"}, json=args)
            over_mcp = await Mcp(c, token).rpc("tools/call", {"name": "propose", "arguments": args})
            assert ("tool_switched_off" in over_http.text) is ("Your firm has switched off" in str(over_mcp)) is (kind in kinds), (kind, over_http.text)


@pytest.mark.parametrize(("off", "items"), [
    ("notes", [{"key": "k", "kind": "fact", "to": "personal", "text": "x"}, SOP, SOP | {"to": "me"}, SOP | {"to": "user"}]),
    ("promote", [SOP | {"to": TEAM, "based_on": "mem-1"}]),
])
async def test_a_record_is_no_way_round_either(tmp_path: Path, off: str, items: list[dict[str, Any]]) -> None:
    async with switched(tmp_path, off) as (_, c):
        riley = Mcp(c, await pat(c, RILEY))
        for item in items:
            assert "Your firm has switched off" in await refused(riley, "propose", title="t", items=[item]), item
        assert (await riley.call("propose", title="t", items=[SOP | {"to": TEAM}]))["items"][0]["status"] == "ready"


@pytest.mark.parametrize("direct", [False, True])
@pytest.mark.parametrize("args", [{"action": "personalise"}, {"action": "demote"}, {"action": "demote", "target_unit": "personal"}])
async def test_a_correction_that_leaves_a_note_needs_notes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, direct: bool, args: dict[str, str]) -> None:
    monkeypatch.setenv("ECL_ASSISTANT_CHANGES", "direct" if direct else "confirm")
    async with switched(tmp_path, "notes") as (_, c):
        said = await refused(Mcp(c, await pat(c, RILEY)), "propose_correction", claim_id="clm-1", rationale="r", **args)
        assert "switched off remember" in said


async def test_what_accepting_a_suggestion_needs() -> None:
    def off(*names: str) -> Any:
        return SimpleNamespace(org=SimpleNamespace(switched_off=frozenset(names), units={}))

    for tool, args, needs in (
        ("promote", {}, "promote"), ("share_record", {}, "promote"), ("remember", {"delete": True}, "remember"), ("propose_correction", {"action": "retire"}, "propose_correction"),
        ("propose_correction", {"action": "demote", "target_unit": None}, "remember"),
    ):
        call = {"tool": tool, "args": args}
        check_call(off(*(set(ASSISTANT_TOOLS) - {tool, needs})), call)
        with pytest.raises(ToolSwitchedOffError):
            check_call(off(needs), call)


async def test_a_switch_in_the_file_reaches_a_started_lake(tmp_path: Path) -> None:
    example = yaml.safe_load((REPO_ROOT / "config" / "org.example.yaml").read_text(encoding="utf-8"))
    path = tmp_path / "firm.yaml"
    path.write_text(yaml.safe_dump(example | {"assistants": {"switched_off": ["notes", "read"]}}), encoding="utf-8")
    async with running_app(tmp_path, org_config=path, portal_app=SLUG, portal_prefix="X-Portal-") as (_, c):
        token = await pat(c, RILEY)
        mcp = Mcp(c, token)
        assert await names(mcp) == set(ASSISTANT_TOOLS) - NOTES - {"read"}
        await refused(mcp, "remember", key="k", content="x")
        notes = await c.post("/mcp/", headers=mcp.h, json={"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": "context://memory/me"}})
        assert "error" in notes.json(), notes.text


@pytest.mark.parametrize("direct", [False, True])
async def test_accepting_a_suggestion_is_no_way_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, direct: bool) -> None:
    if direct:
        monkeypatch.setenv("ECL_ASSISTANT_CHANGES", "direct")
    async with switched(tmp_path) as (app, c):
        riley, casey, jordan = [Mcp(c, await pat(c, e)) for e in (RILEY, CASEY, JORDAN)]
        for who in (riley, casey, jordan):
            await who.call("remember", key="warf", content=NOTE, memory_type="feedback")
        sug = next(s for s in (await riley.call("curation_inbox"))["suggestions"] if s["kind"] == "promote_corroborated")
        app.state.runtime.org.switched_off = frozenset({"promote"})
        assert "switched off promote" in await refused(riley, "decide", id=sug["id"], decision="approve")
        assert sug["id"] in {s["id"] for s in (await riley.call("curation_inbox"))["suggestions"]}
        await riley.call("decide", id=sug["id"], decision="dismiss")


async def test_an_assistant_is_told_what_is_off(tmp_path: Path) -> None:
    from context_mcp.server import create_primitive_mcp_server

    async with switched(tmp_path, "decide") as (app, _):
        assert create_primitive_mcp_server(app.state.runtime.mcp_runtime).instructions.endswith("leave out any step that needs them: decide.")


async def test_no_route_for_assistants_is_left_out(tmp_path: Path) -> None:
    async with running(tmp_path) as (app, c):
        routes = {(m.upper(), p) for p, ops in app.openapi()["paths"].items() if p.startswith("/agent/v1/") for m in ops}
        assert routes == set(ASSISTANT_ROUTES)
        assert {t for t in ASSISTANT_ROUTES.values() if t} <= set(ASSISTANT_TOOLS)


async def test_an_agent_is_offered_only_what_it_may_do(tmp_path: Path) -> None:
    async with running_app(tmp_path, auth_mode="portal", org=org_of()) as (_, c):
        keeper, reader = [Agent(c, await new_key(c, LEAD, a)) for a in ("keeper", "reader")]
        assert await names(keeper) == set(AGENT_TOOLS)
        assert await names(reader) == {"list_work", "search", "read", "report"}
        # an agent's key opens neither list for people
        assert (await c.get("/agent/v1/tools", headers=reader.h)).status_code == 401
        assert (await c.get("/api/v1/tools", headers=portal(LEAD))).status_code == 200


async def test_a_slip_in_the_file_stops_the_lake() -> None:
    example = yaml.safe_load((REPO_ROOT / "config" / "org.example.yaml").read_text(encoding="utf-8"))
    assert OrgDirectory.from_dict(example).switched_off == frozenset()
    assert OrgDirectory.from_dict(example | {"assistants": {"switched_off": ["changes", "remember"]}}).switched_off == CHANGES | {"remember"}
    for bad in (["change"], [True], [["notes"]], "notes"):
        with pytest.raises(ValueError, match="switched_off"):
            OrgDirectory.from_dict(example | {"assistants": {"switched_off": bad}})
    for key in ("assistant", "Assistants", "tools"):  # a misspelt heading
        with pytest.raises(ValueError, match="switched_off"):
            OrgDirectory.from_dict(example | {key: {"switched_off": ["notes"]}})
    for bad in ({"switch_off": ["notes"]}, ["notes"], {False: ["notes"]}):  # `off:` is read as false in YAML
        with pytest.raises(ValueError, match="assistants"):
            OrgDirectory.from_dict(example | {"assistants": bad})


async def test_the_guide_lists_every_tool() -> None:
    guide = (REPO_ROOT / "docs/guides/tools-for-assistants.md").read_text(encoding="utf-8")
    for group in ("read", "notes", "changes"):
        row = next(line for line in guide.splitlines() if line.startswith(f"| `{group}`"))
        assert set(re.findall(r"`(\w+)`", row.split("|")[2])) == {n for n, s in ASSISTANT_TOOLS.items() if s.group == group}
