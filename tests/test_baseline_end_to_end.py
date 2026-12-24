"""An interview on invented data, proposed to a real lake, approved by the person, then offered to the team."""

from __future__ import annotations

import asyncio
import json
import runpy
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT
from test_mcp_curation import CASEY, JORDAN, RILEY, TEAM, Mcp, fb, pat, running

pytestmark = pytest.mark.asyncio

try_baseline = runpy.run_path(str(REPO_ROOT / "scripts" / "try_baseline.py"))


async def _approve_all(c: Any, who: str, filed: dict[str, Any]) -> dict[str, str]:
    url = f"/api/v1/proposals/{filed['proposal_id']}"
    shown = (await c.get(url, headers=fb(who))).json()
    body = {"version": shown["version"], "items": [{"key": i["key"], "include": True} for i in shown["items"] if i["status"] == "ready"]}
    done = await c.post(f"{url}/approve", headers=fb(who), json=body)
    assert done.status_code == 200, done.text
    return {i["key"]: i["status"] for i in done.json()["items"]}


async def _records(c: Any, who: str) -> list[dict[str, Any]]:
    r = await c.get("/api/v1/records", headers=fb(who))
    assert r.status_code == 200, r.text
    return r.json()["items"]


async def test_baseline_from_interview_to_team_page(tmp_path: Path) -> None:
    (tmp_path / "invented").mkdir()
    mine, team = await asyncio.to_thread(try_baseline["run"], tmp_path / "invented")
    async with running(tmp_path) as (_, c):
        riley = Mcp(c, await pat(c, RILEY))

        filed = await riley.call("propose", **mine)
        assert {i["status"] for i in filed["items"]} == {"ready"}, filed
        assert await _records(c, RILEY) == []  # nothing is saved before the person approves
        assert set((await _approve_all(c, RILEY, filed)).values()) == {"saved"}

        saved = {(r["kind"], r["record"]["name"]): r for r in await _records(c, RILEY)}
        assert len(saved) == len(mine["items"]) and {r["layer"] for r in saved.values()} == {"me"}
        assert saved["sop", "Weekly test summary"]["record"]["questions"] == ["Approver: not known yet"]
        assert await _records(c, CASEY) == await _records(c, JORDAN) == []  # not even the steward sees them

        # Again with nothing changed: no second copy
        again = await riley.call("propose", **mine)
        assert not [i for i in again["items"] if i["status"] == "ready"], again

        filed = await riley.call("propose", **team)
        assert {i["status"] for i in filed["items"]} == {"ready"}, filed
        assert set((await _approve_all(c, RILEY, filed)).values()) == {"waiting_for_steward"}
        assert await _records(c, CASEY) == []

        waiting = (await c.get("/api/v1/change-sets", params={"status": "proposed"}, headers=fb(JORDAN))).json()["change_sets"]
        assert len(waiting) == len(team["items"])
        for change in waiting:
            r = await c.post(f"/api/v1/change-sets/{change['change_id']}/approve", headers=fb(JORDAN), json={})
            assert r.status_code == 200, r.text
        shared = await _records(c, CASEY)
        assert {r["layer"] for r in shared} == {TEAM} and len(shared) == len(team["items"])
        for private in ("CLO analyst", "Warn the desk early", "not known yet", "riley"):
            assert private.casefold() not in json.dumps(shared).casefold(), private
        found = await Mcp(c, await pat(c, CASEY)).call("find_data", what="coverage tests")
        assert found["sources"][0]["owner"] == "CLO Analytics"
        assert "Weekly test summary" in json.dumps(found["sources"][0]["used_by"])
