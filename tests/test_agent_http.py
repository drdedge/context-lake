"""The assistant tools over plain HTTP (/agent/v1): the same answers and limits as over MCP."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from test_mcp_curation import JORDAN, RILEY, TEAM, Mcp, fb, pat, running

pytestmark = pytest.mark.asyncio

READS = [
    ("get_context", "/agent/v1/context", {"task": "report"}),
    ("search", "/agent/v1/search", {"query": "trustee tape"}),
    ("read", "/agent/v1/read", {"id": f"unit:{TEAM}"}),
    ("find_data", "/agent/v1/find-data", {"what": "fund AUM"}),
    ("curation_inbox", "/agent/v1/inbox", {"role": "mine"}),
    ("domain_work", "/agent/v1/domain-work", {"about": TEAM}),
]


async def test_http_gives_the_same_answers_as_mcp(tmp_path: Path) -> None:
    async with running(tmp_path) as (_, c):
        token = await pat(c, RILEY)
        bearer, mcp = {"Authorization": f"Bearer {token}"}, Mcp(c, token)
        saved = await c.post("/agent/v1/notes", headers=bearer, json={"key": "order", "content": "I check the trustee tape first"})
        assert saved.status_code == 200, saved.text
        for tool, path, args in READS:
            r = await c.get(path, headers=bearer, params=args)
            assert r.status_code == 200, r.text
            over_http, over_mcp = r.json(), await mcp.call(tool, **args)
            for answer in (over_http, over_mcp):  # the briefing carries the time it was made
                answer["markdown"] = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+(\+00:00|Z)", "", answer.get("markdown") or "")
            assert over_http == over_mcp, tool
        assert (await c.get("/agent/v1/search", headers=bearer, params={"query": "trustee tape"})).json()["results"]
        flagged = await c.post("/agent/v1/flags", headers=bearer, json={"subject": f"unit:{TEAM}", "kind": "gap", "description": "No owner for the tape loader"})
        assert flagged.status_code == 201 and flagged.json()["scope"] == f"team:{TEAM}"


async def test_http_keeps_to_the_token_and_to_what_its_owner_may_read(tmp_path: Path) -> None:
    async with running(tmp_path) as (_, c):
        riley, jordan = [{"Authorization": f"Bearer {await pat(c, who)}"} for who in (RILEY, JORDAN)]
        note = (await c.post("/agent/v1/notes", headers=riley, json={"key": "order", "content": "I check the trustee tape first"})).json()["memory"]
        for _, path, args in READS:
            # nobody, a made-up token, and a person's sign-in without a token
            for headers in ({}, {"Authorization": "Bearer ecl_madeupmadeupmadeupmadeup"}, fb(RILEY)):
                assert (await c.get(path, headers=headers, params=args)).status_code == 401, path
        assert (await c.get("/agent/v1/read", headers=jordan, params={"id": note["memory_id"]})).status_code == 404
        assert not (await c.get("/agent/v1/search", headers=jordan, params={"query": "trustee tape", "kind": "memory"})).json()["results"]
        secret = await c.post("/agent/v1/notes", headers=riley, json={"key": "k", "content": "key AKIAABCDEFGHIJKLMNOP"})
        assert secret.status_code == 422


async def test_every_route_for_assistants_refuses_an_outside_viewer_unless_named(tmp_path: Path) -> None:
    """A viewer may read what they were assigned, and nothing here changes anything for them."""
    from context_api.deps import _VIEWER_OTHER, _VIEWER_READS

    async with running(tmp_path) as (app, _):
        paths: dict[str, Any] = {p: set(ops) for p, ops in app.openapi()["paths"].items() if p.startswith("/agent/v1/")}
        assert {p for p in paths if p in _VIEWER_READS} == {"/agent/v1/layers.md", "/agent/v1/context", "/agent/v1/search", "/agent/v1/read"}
        assert not [o for o in _VIEWER_OTHER if o[1].startswith("/agent/")]
        assert not [p for p in paths if "approve" in p]
        runbook = (Path(__file__).parents[1] / "docs/runbooks/07-deploy-coolify.md").read_text(encoding="utf-8")
        for path, methods in paths.items():  # the sign-on proxy blocks what the deployment guide does not list
            assert all(f"`{m.upper()} {path}`" in runbook for m in methods), path


async def test_the_example_in_the_skill_guide_works(tmp_path: Path) -> None:
    guide = (Path(__file__).parents[1] / "docs/runbooks/10-skills-that-propose.md").read_text()
    example = json.loads(guide.split("```json\n")[1].split("```")[0])
    async with running(tmp_path) as (_, c):
        bearer = {"Authorization": f"Bearer {await pat(c, RILEY)}"}
        first, again = [(await c.post("/agent/v1/proposals", headers=bearer, json=example)) for _ in range(2)]
        assert first.status_code == 202 and first.json()["status"] == "waiting_for_you", first.text
        assert {i["status"] for i in first.json()["items"]} == {"ready"}
        assert again.json()["proposal_id"] == first.json()["proposal_id"]


async def test_no_way_of_saving_a_note_keeps_a_secret(tmp_path: Path) -> None:
    async with running(tmp_path) as (_, c):
        token = await pat(c, RILEY)
        for field in ("key", "content", "description"):
            args = {"key": "k", "content": "fine", "description": "fine", field: "password = hunter2hunter2"}
            refused = await Mcp(c, token).rpc("tools/call", {"name": "remember", "arguments": args})
            assert refused["isError"] and "secret" in str(refused) and "hunter2" not in str(refused)
            r = await c.post("/api/v1/memory/notes", headers=fb(RILEY), json={"scope_type": "user", **args})
            assert r.status_code == 422 and "hunter2" not in r.text


async def test_answers_beyond_the_public_side_say_so(tmp_path: Path) -> None:
    """What an assistant reads ends up in its traces, so the mark must be there without MCP too."""
    async with running(tmp_path) as (_, c):
        for who, side in (("alex.morgan@meridian.example", "private_side"), (RILEY, None)):
            bearer = {"Authorization": f"Bearer {await pat(c, who)}"}
            for path, args in (("/agent/v1/context", {}), ("/agent/v1/search", {"query": "credit"}), ("/agent/v1/find-data", {"what": "fund AUM"}), ("/agent/v1/inbox", {})):
                answer = (await c.get(path, headers=bearer, params=args)).json()
                assert (answer.get("wall_side") if side else side) == side, path
                assert side or "wall_side" not in answer, path
