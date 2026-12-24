"""MCP layer tools (WP3.8, WP3.10, WP4.1): get_context, memory fields, gap routing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastmcp import Client
from layers_helpers import ORG_DICT, build_org

from context_api.bootstrap import create_runtime_context
from context_core.exceptions import NotFoundError
from context_core.models import Entity, Principal
from context_core.org import OrgDirectory
from context_mcp import create_primitive_mcp_server
from context_mcp.curation_tools import tool_flag, tool_read_lake, tool_search_lake
from context_mcp.primitives import tool_flag_knowledge_gap, tool_get_layer_context, tool_memory_upsert
from context_mcp.runtime import current_principal_var

pytestmark = pytest.mark.asyncio


def _principal(user_id: str, email: str) -> Principal:
    return Principal(
        user_id=user_id, display_name=user_id, email=email,
        groups=frozenset({"firm-all"}), auth_mode="local_mock",
    )


@pytest.fixture
async def ctx(tmp_path: Path):
    c = await create_runtime_context(
        db_path=tmp_path / "mcp_layers.sqlite3", runtime_dir=tmp_path / "rt",
        seed_fixtures=True,
    )
    org = build_org()
    c.org = org
    c.mcp_runtime.extra["org"] = org
    for rec in org.unit_entities():
        await c.registry.store.upsert_entity(Entity(entity_id=f"ent-{rec['canonical_key'].replace(':', '-')}", **rec))
    try:
        yield c
    finally:
        await c.close()


ELENA_P = _principal("user:public-analyst", "elena.rostova@meridian.local")
CLAIRE_P = _principal("user:rp-ir", "claire.bennett@meridian.local")


async def test_get_context_tool(ctx):
    token = current_principal_var.set(ELENA_P)
    try:
        mcp = create_primitive_mcp_server(ctx.mcp_runtime)
        async with Client(mcp) as client:
            res = await client.call_tool("get_context", {"task": "write a memo"})
        data = res.structured_content
        assert set(data) >= {"markdown", "etag", "units"}
        assert [u["unit_id"] for u in data["units"]] == ["team-a1", "bu-a", "firm"]
        assert "Lower sections override higher ones" in data["markdown"]
    finally:
        current_principal_var.reset(token)


async def test_get_layer_context_direct_matches_etag(ctx):
    a = await tool_get_layer_context(ctx.mcp_runtime, ELENA_P)
    b = await tool_get_layer_context(ctx.mcp_runtime, ELENA_P)
    assert a["etag"] == b["etag"]
    c = await tool_get_layer_context(ctx.mcp_runtime, CLAIRE_P)
    assert [u["unit_id"] for u in c["units"]] == ["firm"]


async def test_memory_upsert_accepts_type_description_external_key(ctx):
    res = await tool_memory_upsert(
        ctx.mcp_runtime, ELENA_P, key="style", content="Prefer short sentences",
        memory_type="feedback", description="Writing style", external_key="claude-code:style",
    )
    mem = res["memory"]
    assert mem["memory_type"] == "feedback"
    assert mem["description"] == "Writing style"
    assert mem["origin"] == "mcp"
    assert mem["external_key"] == "claude-code:style"
    again = await ctx.mcp_runtime.store.get_memory(mem["memory_id"], principal=ELENA_P)
    assert again.memory_type == "feedback" and again.origin == "mcp"


async def test_flag_gap_routes_to_narrowest_team(ctx):
    res = await tool_flag_knowledge_gap(
        ctx.mcp_runtime, ELENA_P, subject_key_or_topic="missing-mapping", kind="gap", description="No owner listed",
    )
    claim = res["claim"]
    assert (claim["scope_type"], claim["scope_id"]) == ("team", "team-a1")
    ent = await ctx.registry.store.get_entity_raw("unit:team-a1")
    assert claim["subject_id"] == ent.entity_id


async def test_flag_gap_without_unit_unchanged(ctx):
    res = await tool_flag_knowledge_gap(
        ctx.mcp_runtime, CLAIRE_P, subject_key_or_topic="missing-mapping", kind="gap", description="No owner listed",
    )
    assert res["claim"]["scope_type"] == "firm"
    assert res["claim"]["subject_id"] == "ent-unit-firm"  # not an unrelated page


async def test_two_flags_on_a_team_are_not_a_disagreement(ctx):
    for missing in ("No owner listed", "No data source"):
        res = await tool_flag_knowledge_gap(ctx.mcp_runtime, ELENA_P, subject_key_or_topic="missing-mapping", description=missing)
        assert not res["conflict_detected"]


async def test_a_private_side_flag_is_never_put_on_the_firms_page(ctx):
    units = [u | ({"members": []} if u["id"] == "team-b1" else {}) for u in ORG_DICT["units"]]
    ctx.mcp_runtime.extra["org"] = OrgDirectory.from_dict(ORG_DICT | {"units": units})
    devon = _principal("user:private-deal-team", "devon.brooks@meridian.local")
    with pytest.raises(NotFoundError):
        await tool_flag_knowledge_gap(ctx.mcp_runtime, devon, subject_key_or_topic="Numbat Holdings", description="No contact")


async def test_a_private_side_flag_stays_on_the_private_side(ctx):
    """Two colleagues in one team, on either side of the barrier: the public one must not learn what the other is missing."""
    units = [u | ({"members": [*u["members"], "devon.brooks@meridian.local"]} if u["id"] == "team-a1" else {}) for u in ORG_DICT["units"]]
    ctx.mcp_runtime.extra["org"] = OrgDirectory.from_dict(ORG_DICT | {"units": units})
    devon = _principal("user:private-deal-team", "devon.brooks@meridian.local")
    args = {"subject": "Numbat Holdings", "kind": "gap", "description": "No contact for the numbat rescue"}

    async def seen_by(who: Principal) -> str:
        found = await tool_search_lake(ctx.mcp_runtime, who, query="numbat")
        return json.dumps([found, (await tool_read_lake(ctx.mcp_runtime, who, id="unit:team-a1"))["markdown"]])

    flagged = await tool_flag(ctx.mcp_runtime, devon, **args)
    assert flagged["scope"] == "team:team-a1"
    assert (await ctx.registry.store.get_claim_raw(flagged["id"])).acl.wall_side.value == "private_side"
    assert "rescue" in await seen_by(devon)
    assert "rescue" not in await seen_by(ELENA_P)
    # Nor does her own flag about the same thing say that there is another
    hers = await tool_flag_knowledge_gap(ctx.mcp_runtime, ELENA_P, subject_key_or_topic="Numbat Holdings", kind="gap", description="Who are they?")
    assert hers["claim"]["acl"]["wall_side"] == "public_side"
    assert not hers["conflict_detected"] and hers["conflict_set_id"] is None
