"""Links the backend hands to assistants open the right page in the web app (hash routes, base path)."""

from __future__ import annotations

import pytest
from test_mcp_curation import CASEY, JORDAN, RILEY, TEAM, Mcp, pat, running

from context_core import links

NOTE = "Quote CLO WARF to the nearest whole number in reports"


def test_routes_match_the_web_app(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ECL_PUBLIC_URL", raising=False)
    monkeypatch.delenv("ECL_BASE_PATH", raising=False)
    assert links.page_url("unit:team-clo-analytics") == "/#/page/unit:team-clo-analytics"
    assert links.topic_url("cashflows-liquidity") == "/#/topic/cashflows-liquidity"
    assert links.inbox_url("cs-0123") == "/#/inbox/cs-0123"
    assert links.inbox_url() == "/#/inbox"
    assert links.my_context_url() == "/#/context"
    # keys are percent-encoded like encodeURIComponent, except ':' (parseHash decodes either)
    assert links.page_url("veh:a b/c") == "/#/page/veh:a%20b%2Fc"


def test_base_path_and_public_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ECL_BASE_PATH", "ecl/")
    monkeypatch.delenv("ECL_PUBLIC_URL", raising=False)
    assert links.page_url("unit:firm") == "/ecl/#/page/unit:firm"
    monkeypatch.setenv("ECL_PUBLIC_URL", "https://lake.example.test/")
    assert links.inbox_url("sug-1") == "https://lake.example.test/ecl/#/inbox/sug-1"
    monkeypatch.setenv("ECL_PUBLIC_URL", "https://lake.example.test/ecl/")
    assert links.inbox_url("sug-1") == "https://lake.example.test/ecl/#/inbox/sug-1"


@pytest.mark.asyncio
@pytest.mark.usefixtures("direct_changes")
async def test_mcp_results_link_into_the_web_app(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ECL_BASE_PATH", "/ecl")
    monkeypatch.setenv("ECL_PUBLIC_URL", "https://lake.example.test")
    root = "https://lake.example.test/ecl/#/"
    async with running(tmp_path) as (app, c):
        riley, casey, jordan = [Mcp(c, await pat(c, e)) for e in (RILEY, CASEY, JORDAN)]
        mem = (await riley.call("remember", key="warf", content=NOTE, memory_type="feedback"))["memory"]
        await casey.call("remember", key="warf", content=NOTE, memory_type="feedback")
        await jordan.call("remember", key="warf", content=NOTE, memory_type="feedback")
        out = await riley.call("promote", source_id=mem["memory_id"], target_unit=TEAM, channel="fact",
                               statement=NOTE, rationale="Team fact")
        assert out["outcome"] == "auto_merged"

        found = await riley.call("search", query="WARF whole number")
        by_kind = {r["kind"]: r for r in found["results"]}
        assert by_kind["claim"]["url"] == f"{root}page/unit:{TEAM}"  # claims open their subject's page
        assert by_kind["memory"]["url"] == f"{root}context"
        pages = await riley.call("search", query="CLO Analytics", kind="page")
        assert pages["results"]
        for r in pages["results"]:
            assert r["url"] == f"{root}page/{r['id']}"

        assert (await riley.call("read", id=f"unit:{TEAM}"))["url"] == f"{root}page/unit:{TEAM}"
        assert (await riley.call("read", id=by_kind["claim"]["id"]))["url"] == f"{root}page/unit:{TEAM}"
        cs = await riley.call("read", id=out["change_set_id"])
        assert cs["url"] == cs["web_url"] == f"{root}inbox/{out['change_set_id']}"

        # decide on a restricted item returns a link to that inbox item
        tape = (await riley.call("remember", key="tape", content="Use the trustee tape as the source of record", memory_type="project"))["memory"]
        d = await riley.call("promote", source_id=tape["memory_id"], target_unit=TEAM, channel="directive",
                             statement="Use the trustee tape as the source of record", rationale="Team rule")
        refused = await jordan.call("decide", id=d["change_set_id"], decision="approve")
        assert refused["web_url"] == f"{root}inbox/{d['change_set_id']}"
        stew = await jordan.call("curation_inbox", role="steward")
        assert all(a["web_url"] == f"{root}inbox/{a['change_set_id']}" for a in stew["awaiting_approval"])
        assert all(n["web_url"] == f"{root}inbox/{n['change_set_id']}" for n in stew["recent_auto_merges"])
