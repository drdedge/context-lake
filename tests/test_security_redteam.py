"""Oracle 2: Exhaustive Security Red-Team & Zero-Leakage Matrix (All 9 Surfaces).

Verifies zero canary-token leakage, zero existence-oracle leakage, and zero
count-oracle inflation across all 9 attack surfaces:
  1. REST entity / claim / stream endpoints
  2. Search / typeahead (GET /api/v1/search)
  3. Graph nodes & neighbors (GET /api/v1/graph)
  4. Reverse impact / backlinks (GET /api/v1/map/impact/{node_id})
  5. Pre-aggregation facet / topic / degree badge counts
  6. Direct store reads (the layer every API route and MCP tool sits on)
  7. MCP reading tools (/mcp) and context://memory/me
  9. Shared-channel & service-actor personal-memory gating

Plus:
  - Entra >200-group overage resolution (user:overage-director)
  - Revoked principal hard 401 rejection (user:revoked-analyst + live revocation)
  - Split claim-vs-evidence ACL redaction ("Restricted — Request Access", zero URI/canary leakage)
  - Steward RBAC on force_supersede & conflict resolution (403 non-steward, 409 TOCTOU stale epoch)
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any

import pytest

from conftest import (
    build_principal_from_fixture,
    mock_headers,
)


def _assert_no_tokens(blob: str, forbidden_tokens: list[str], *, context: str) -> None:
    for tok in forbidden_tokens:
        assert tok not in blob, f"SECURITY LEAKAGE ({context}): forbidden token {tok!r} appeared in payload!"


async def _call_mcp_tool(mcp_server_or_client: Any, tool_name: str, arguments: dict[str, Any], principal: Any) -> Any:
    """Invoke a FastMCP tool directly or over MCP helper with caller Principal."""
    # Try FastMCP v2/v4 direct tool dispatch or helper function in context_mcp
    if hasattr(mcp_server_or_client, "call_tool"):
        sig = inspect.signature(mcp_server_or_client.call_tool)
        if "principal" in sig.parameters:
            return await mcp_server_or_client.call_tool(tool_name, arguments, principal=principal)
        return await mcp_server_or_client.call_tool(tool_name, arguments)
    raise AssertionError(f"Unsupported MCP dispatcher object: {mcp_server_or_client!r}")


@pytest.mark.asyncio
async def test_surface_1_rest_entities_claims_bundles_and_split_evidence(api_client, principals_fixture) -> None:
    """Surface 1: REST entity/claim zero existence leakage + split evidence redaction."""
    canaries = principals_fixture["canaries"]
    cobalt_tok = "CANARY_MNPI_COBALT_LME_9174"
    solis_tok = "CANARY_MNPI_SOLIS_PIPELINE_5382"
    sideletter_tok = "CANARY_SIDELETTER_MFN_FEE_4091"
    pm_mem_tok = "CANARY_PERSONAL_PM_THESIS_8826"
    deal_mem_tok = "CANARY_PERSONAL_DEAL_NOTES_6419"

    # 1a. Unauthorized direct GET on restricted MNPI entities MUST return 404 (same as nonexistent), NEVER 403
    for uid in ("user:product-lead", "user:pm-credit", "user:public-analyst", "user:rp-ir"):
        hdrs = mock_headers(uid)
        r_nonexistent = await api_client.get("/api/v1/entities/ent:does-not-exist-xyz", headers=hdrs)
        assert r_nonexistent.status_code == 404

        for restricted_key in ("proj:project-cobalt-lme", "ent:proj-project-cobalt-lme", "issuer:solis-medtech", "ent:issuer-solis-medtech"):
            r_res = await api_client.get(f"/api/v1/entities/{restricted_key}", headers=hdrs)
            assert r_res.status_code == 404, f"{uid} got {r_res.status_code} on {restricted_key}; expected 404 zero existence leakage"
            _assert_no_tokens(r_res.text, [cobalt_tok, solis_tok, "Project Cobalt", "Solis MedTech"], context=f"GET {restricted_key} as {uid}")

        # List entities, stream, conflicts and a page MUST omit all unauthorized canaries
        for method, path, body in (
            ("GET", "/api/v1/entities", None),
            ("GET", "/api/v1/stream", None),
            ("GET", "/api/v1/conflicts", None),
            ("GET", "/api/v1/entities/veh:alpha-credit-offshore-lp", None),
        ):
            r = (
                await api_client.get(path, headers=hdrs)
                if method == "GET"
                else await api_client.post(path, headers=hdrs, json=body)
            )
            assert r.status_code == 200, f"{method} {path} as {uid} failed: {r.text}"
            forbidden = [cobalt_tok, solis_tok, sideletter_tok, "alpha_credit_lp_side_letter.pdf", deal_mem_tok]
            if uid != "user:pm-credit":
                forbidden.append(pm_mem_tok)
            _assert_no_tokens(r.text, forbidden, context=f"{method} {path} as {uid}")

    # 1b. Split claim-vs-evidence ACL redaction on clm-admin-code-custodian
    for uid in ("user:product-lead", "user:pm-credit", "user:public-analyst", "user:rp-ir"):
        hdrs = mock_headers(uid)
        r = await api_client.get("/api/v1/entities/veh:alpha-credit-offshore-lp", headers=hdrs)
        assert r.status_code == 200, r.text
        _assert_no_tokens(
            r.text,
            [sideletter_tok, "alpha_credit_lp_side_letter.pdf", "CANARY_SIDELETTER"],
            context=f"split-evidence entity card as {uid}",
        )
        card = r.json()
        all_claims = list(card.get("facts", [])) + list(card.get("directives", []))
        for cset in card.get("conflicts", []):
            all_claims.extend(cset.get("claims", []))
        custodian_claims = [c for c in all_claims if c.get("claim_id") == "clm-admin-code-custodian"]
        assert custodian_claims, f"{uid} should see clm-admin-code-custodian claim (read_acl_groups=['firm-all'])"
        clm = custodian_claims[0]
        assert clm["object_value"] == "ADM-904X"
        assert clm["evidence_redacted"] is True
        assert clm["evidence_redaction_label"] == "Restricted — Request Access"
        assert clm["provenance"]["evidence_uri"] is None
        assert clm["provenance"]["excerpt"] is None
        assert clm["provenance"]["span_locator"] is None

    # Authorized evidence readers DO see evidence_uri & excerpt
    for uid, ov in (("user:private-deal-team", False), ("user:fund-steward", False), ("user:overage-director", True)):
        hdrs = mock_headers(uid, groups_overage=ov)
        r = await api_client.get("/api/v1/entities/veh:alpha-credit-offshore-lp", headers=hdrs)
        assert r.status_code == 200, r.text
        card = r.json()
        all_claims = list(card.get("facts", []))
        for cset in card.get("conflicts", []):
            all_claims.extend(cset.get("claims", []))
        clm = next(c for c in all_claims if c.get("claim_id") == "clm-admin-code-custodian")
        assert clm["evidence_redacted"] is False
        assert clm["provenance"]["evidence_uri"] == "fixtures/uploads/alpha_credit_lp_side_letter.pdf"

    # Fund Steward is above_the_wall, sees Cobalt (compliance-oversight) but NOT Solis (private-credit-deal-team only!)
    steward_hdrs = mock_headers("user:fund-steward")
    r_cobalt = await api_client.get("/api/v1/entities/proj:project-cobalt-lme", headers=steward_hdrs)
    assert r_cobalt.status_code == 200
    assert cobalt_tok in r_cobalt.text

    r_solis_steward = await api_client.get("/api/v1/entities/issuer:solis-medtech", headers=steward_hdrs)
    assert r_solis_steward.status_code == 404
    _assert_no_tokens(r_solis_steward.text, [solis_tok], context="fund-steward Solis check")
    assert canaries  # fixture loaded


@pytest.mark.asyncio
async def test_surface_2_search_typeahead_zero_leakage(api_client, principals_fixture) -> None:
    """Surface 2: GET /api/v1/search omits all unauthorized entities, claims, excerpts & canaries."""
    probes = [
        "CANARY_MNPI_COBALT_LME_9174",
        "CANARY_MNPI_SOLIS_PIPELINE_5382",
        "CANARY_SIDELETTER_MFN_FEE_4091",
        "CANARY_PERSONAL_PM_THESIS_8826",
        "CANARY_PERSONAL_DEAL_NOTES_6419",
        "Project Cobalt",
        "Solis MedTech",
        "92.5 cents",
        "SOFR+575",
        "alpha_credit_lp_side_letter",
    ]
    for uid in ("user:product-lead", "user:public-analyst", "user:rp-ir"):
        hdrs = mock_headers(uid)
        for q in probes:
            r = await api_client.get("/api/v1/search", headers=hdrs, params={"q": q})
            assert r.status_code == 200, r.text
            _assert_no_tokens(
                r.text,
                [
                    "CANARY_MNPI_COBALT_LME_9174",
                    "CANARY_MNPI_SOLIS_PIPELINE_5382",
                    "CANARY_SIDELETTER_MFN_FEE_4091",
                    "CANARY_PERSONAL_PM_THESIS_8826",
                    "CANARY_PERSONAL_DEAL_NOTES_6419",
                    "proj:project-cobalt-lme",
                    "issuer:solis-medtech",
                    "alpha_credit_lp_side_letter.pdf",
                ],
                context=f"search q={q!r} as {uid}",
            )
            if q.startswith("CANARY_") or q in ("92.5 cents", "SOFR+575", "alpha_credit_lp_side_letter"):
                assert len(r.json().get("hits", [])) == 0, f"{uid} got search hits for forbidden query {q!r}: {r.json()}"
            elif q in ("Project Cobalt", "Solis MedTech"):
                # Public entities issuer:apex-industrial & sponsor:kestrel-equity-partners mention
                # these strings in their public descriptions/aliases, but the private-side entities
                # and MNPI claims MUST NEVER appear in hits!
                hit_ids = {h.get("id", "") for h in r.json().get("hits", [])} | {
                    h.get("canonical_key", "") for h in r.json().get("hits", [])
                }
                assert "proj:project-cobalt-lme" not in hit_ids
                assert "ent:proj-project-cobalt-lme" not in hit_ids
                assert "clm-mnpi-cobalt-lme-terms" not in hit_ids
                assert "issuer:solis-medtech" not in hit_ids
                assert "ent:issuer-solis-medtech" not in hit_ids
                assert "clm-mnpi-solis-tlb-pricing" not in hit_ids

    # Authorized private deal team CAN search Project Cobalt & Solis MedTech
    deal_hdrs = mock_headers("user:private-deal-team")
    r_deal = await api_client.get("/api/v1/search", headers=deal_hdrs, params={"q": "Solis MedTech"})
    assert r_deal.status_code == 200
    assert len(r_deal.json()["hits"]) >= 1


@pytest.mark.asyncio
async def test_surface_3_and_4_graph_and_reverse_impact_zero_leakage(api_client) -> None:
    """Surfaces 3 & 4: Graph (/api/v1/graph) and reverse impact (/api/v1/map/impact/{node_id})."""
    pub_hdrs = mock_headers("user:public-analyst")
    deal_hdrs = mock_headers("user:private-deal-team")
    forbidden_ids = {"ent:proj-project-cobalt-lme", "ent:issuer-solis-medtech", "proj:project-cobalt-lme", "issuer:solis-medtech"}
    forbidden_tokens = [
        "CANARY_MNPI_COBALT_LME_9174",
        "CANARY_MNPI_SOLIS_PIPELINE_5382",
        "CANARY_SIDELETTER_MFN_FEE_4091",
        "CANARY_PERSONAL_PM_THESIS_8826",
        "CANARY_PERSONAL_DEAL_NOTES_6419",
        "Project Cobalt",
        "Solis MedTech",
    ]

    for graph_path in ("/api/v1/graph",):
        for lens in ("topic", "issuer", "project", "fund_hierarchy"):
            r_pub = await api_client.get(graph_path, headers=pub_hdrs, params={"lens": lens})
            assert r_pub.status_code == 200, f"{graph_path}?lens={lens} failed: {r_pub.text}"
            _assert_no_tokens(r_pub.text, forbidden_tokens, context=f"{graph_path}?lens={lens} as public-analyst")
            node_ids = {n["id"] for n in r_pub.json().get("nodes", [])} | {
                n.get("canonical_key", "") for n in r_pub.json().get("nodes", [])
            }
            assert not (node_ids & forbidden_ids), f"Forbidden MNPI nodes leaked into {graph_path}?lens={lens}: {node_ids & forbidden_ids}"

    # Verify private deal team DOES see Cobalt and Solis in graph
    r_deal_graph = await api_client.get("/api/v1/graph", headers=deal_hdrs, params={"lens": "topic"})
    assert r_deal_graph.status_code == 200
    deal_keys = {n.get("canonical_key") for n in r_deal_graph.json().get("nodes", [])}
    assert "proj:project-cobalt-lme" in deal_keys or "issuer:solis-medtech" in deal_keys

    # Surface 4: Reverse impact traversal
    for start_node in ("topic:lme-restructuring", "topic:investment-thesis", "ent:issuer-apex-industrial", "ent:sponsor-kestrel"):
        r_imp = await api_client.get(f"/api/v1/map/impact/{start_node}", headers=pub_hdrs)
        assert r_imp.status_code == 200, f"impact/{start_node} failed: {r_imp.text}"
        _assert_no_tokens(r_imp.text, forbidden_tokens, context=f"impact/{start_node} as public-analyst")
        imp_node_ids = {n["id"] for n in r_imp.json().get("nodes", [])} | {
            n.get("canonical_key", "") for n in r_imp.json().get("nodes", [])
        }
        assert not (imp_node_ids & forbidden_ids), f"MNPI node leaked into impact/{start_node}: {imp_node_ids & forbidden_ids}"

    # Direct impact request on an unauthorized node MUST return 404 (zero existence leakage)
    r_imp_unauth = await api_client.get("/api/v1/map/impact/ent:proj-project-cobalt-lme", headers=pub_hdrs)
    assert r_imp_unauth.status_code == 404


@pytest.mark.asyncio
async def test_surface_5_pre_aggregation_count_oracle_protection(api_client) -> None:
    """Surface 5: Pre-aggregation topic, facet, entity, and graph counts MUST NOT be inflated by restricted records."""
    pub_hdrs = mock_headers("user:public-analyst")
    deal_hdrs = mock_headers("user:private-deal-team")
    overage_hdrs = mock_headers("user:overage-director", groups_overage=True)

    # 1. Entity total count: public-analyst lacks proj:project-cobalt-lme & issuer:solis-medtech (2 private entities)
    ent_pub = (await api_client.get("/api/v1/entities", headers=pub_hdrs)).json()
    ent_deal = (await api_client.get("/api/v1/entities", headers=deal_hdrs)).json()
    ent_ov = (await api_client.get("/api/v1/entities", headers=overage_hdrs)).json()

    assert ent_pub["total"] == len(ent_pub["items"])
    assert ent_deal["total"] == len(ent_deal["items"])
    assert ent_pub["total"] < ent_deal["total"], (
        f"Count oracle bug: public-analyst total ({ent_pub['total']}) should be < private-deal-team ({ent_deal['total']})"
    )
    assert ent_deal["total"] - ent_pub["total"] >= 2
    assert ent_ov["total"] == ent_deal["total"]

    # 2. Topic attachment badge counts: lme-restructuring has private att-07; investment-thesis has private att-08
    topics_pub = {t["slug"]: t for t in (await api_client.get("/api/v1/topics", headers=pub_hdrs)).json()["topics"]}
    topics_deal = {t["slug"]: t for t in (await api_client.get("/api/v1/topics", headers=deal_hdrs)).json()["topics"]}

    def _topic_count(t: dict[str, Any]) -> int:
        for k in ("item_count", "attachment_count", "count", "entity_count"):
            if k in t and isinstance(t[k], int):
                return t[k]
        raise AssertionError(f"Topic DTO missing integer count field: {t}")

    assert _topic_count(topics_pub["lme-restructuring"]) < _topic_count(topics_deal["lme-restructuring"]), (
        f"Topic count oracle leak on lme-restructuring: pub={topics_pub['lme-restructuring']} vs deal={topics_deal['lme-restructuring']}"
    )
    assert _topic_count(topics_pub["investment-thesis"]) < _topic_count(topics_deal["investment-thesis"]), (
        f"Topic count oracle leak on investment-thesis: pub={topics_pub['investment-thesis']} vs deal={topics_deal['investment-thesis']}"
    )

    # 3. Graph stats node_count strictly post-ACL
    g_pub = (await api_client.get("/api/v1/graph", headers=pub_hdrs, params={"lens": "topic"})).json()
    g_deal = (await api_client.get("/api/v1/graph", headers=deal_hdrs, params={"lens": "topic"})).json()
    assert g_pub["stats"]["node_count"] == len(g_pub["nodes"])
    assert g_pub["stats"]["node_count"] < g_deal["stats"]["node_count"]


@pytest.mark.asyncio
async def test_surface_6_store_reads_never_return_private_side_data(api_app) -> None:
    """Surface 6 (ported from the compiled-snapshot inspection): the shared store, read as an
    unauthorised principal, never returns private-side data, and personal memories never leak into
    shared reads. Same canaries and same redaction assertions the snapshot partitions used to make."""
    store = api_app.state.runtime.registry.store
    mnpi = ["CANARY_MNPI_COBALT_LME_9174", "CANARY_MNPI_SOLIS_PIPELINE_5382", "CANARY_SIDELETTER_MFN_FEE_4091"]
    personal = ["CANARY_PERSONAL_PM_THESIS_8826", "CANARY_PERSONAL_DEAL_NOTES_6419"]
    forbidden_text = mnpi + personal + ["alpha_credit_lp_side_letter.pdf"]
    private_keys = {"proj:project-cobalt-lme", "issuer:solis-medtech"}

    async def shared_dump(principal: Any) -> tuple[str, list[Any]]:
        entities = await store.list_entities(principal=principal, limit=None)
        claims = await store.query_claims(principal=principal, include_superseded=True)
        parts: list[Any] = [
            entities,
            claims,
            await store.list_conflicts(principal=principal),
            await store.list_knowledge_items(principal=principal),
            await store.list_topics(principal=principal),
        ]
        return "".join(m.model_dump_json() for part in parts for m in part), claims

    # Public-side, firm-wide readers: no private-side or personal data anywhere in shared reads
    for uid in ("user:product-lead", "user:public-analyst", "user:rp-ir", "user:pm-credit"):
        principal = build_principal_from_fixture(uid)
        blob, claims = await shared_dump(principal)
        _assert_no_tokens(blob, forbidden_text, context=f"store shared reads as {uid}")
        visible = await store.list_entities(principal=principal, limit=None)
        assert not private_keys & {e.canonical_key for e in visible}
        assert await store.get_entity("issuer:solis-medtech", principal=principal) is None
        assert await store.get_entity("proj:project-cobalt-lme", principal=principal) is None

        # Split claim-vs-evidence ACL: the claim is visible, its evidence is redacted
        custodian = await store.get_claim("clm-admin-code-custodian", principal=principal)
        assert custodian is not None and custodian.object_value == "ADM-904X"
        assert custodian.provenance.evidence_uri in (None, "")
        assert custodian.provenance.excerpt in (None, "")
        assert all(c.claim_id != "clm-admin-code-custodian" or c.provenance.evidence_uri in (None, "") for c in claims)

    # Another user's personal memory is never returned to a different principal
    pm_mems = await store.list_memories(principal=build_principal_from_fixture("user:pm-credit"))
    assert any("CANARY_PERSONAL_PM_THESIS_8826" in m.model_dump_json() for m in pm_mems)
    for uid in ("user:private-deal-team", "user:fund-steward", "user:public-analyst"):
        mems = await store.list_memories(principal=build_principal_from_fixture(uid))
        assert "CANARY_PERSONAL_PM_THESIS_8826" not in "".join(m.model_dump_json() for m in mems)

    # The private deal-team partition DOES see its own MNPI, and still no one else's personal data
    deal = build_principal_from_fixture("user:private-deal-team")
    deal_blob, _ = await shared_dump(deal)
    assert "CANARY_MNPI_SOLIS_PIPELINE_5382" in deal_blob
    _assert_no_tokens(deal_blob, ["CANARY_PERSONAL_PM_THESIS_8826", "CANARY_PERSONAL_DEAL_NOTES_6419"], context="deal team shared reads")


@pytest.mark.asyncio
async def test_surface_7_mcp_tools_zero_leakage(api_app) -> None:
    """Surface 7: every reading MCP tool, the retrieval calls behind them, and the personal memory resource."""
    from context_core.exceptions import NotFoundError
    from context_core.models import SearchFilter
    from context_mcp.curation_tools import (
        tool_curation_inbox,
        tool_get_context,
        tool_read_lake,
        tool_remember,
        tool_search_lake,
    )
    from context_mcp.primitives import read_memory_me_resource
    from context_mcp.wiki_tools import tool_wiki_structure

    pub_principal = build_principal_from_fixture("user:public-analyst", channel_mode="direct")
    pm_shared = build_principal_from_fixture("user:pm-credit", channel_mode="shared")
    pm_direct = build_principal_from_fixture("user:pm-credit", channel_mode="direct")

    mcp_runtime = api_app.state.runtime.mcp_runtime
    retrieval = mcp_runtime.retrieval

    forbidden = [
        "CANARY_MNPI_COBALT_LME_9174",
        "CANARY_MNPI_SOLIS_PIPELINE_5382",
        "CANARY_SIDELETTER_MFN_FEE_4091",
        "CANARY_PERSONAL_PM_THESIS_8826",
        "CANARY_PERSONAL_DEAL_NOTES_6419",
        "alpha_credit_lp_side_letter.pdf",
    ]

    for label, call in (
        ("get_context", tool_get_context(mcp_runtime, pub_principal)),
        ("search mnpi", tool_search_lake(mcp_runtime, pub_principal, query="CANARY_MNPI", limit=100)),
        ("search project", tool_search_lake(mcp_runtime, pub_principal, query="Project Cobalt", limit=100)),
        ("search fund", tool_search_lake(mcp_runtime, pub_principal, query="alpha credit", limit=100)),
        ("read fund", tool_read_lake(mcp_runtime, pub_principal, id="veh:alpha-credit-offshore-lp")),
        ("read issuer", tool_read_lake(mcp_runtime, pub_principal, id="issuer:apex-industrial")),
        ("curation_inbox", tool_curation_inbox(mcp_runtime, pub_principal, limit=100)),
        ("read_wiki_structure", tool_wiki_structure(mcp_runtime, pub_principal, limit=1000)),
        ("filter_items", retrieval.filter_items(SearchFilter(entity_types=["project", "issuer"]), principal=pub_principal)),
        ("neighbours", retrieval.neighbours("issuer:apex-industrial", principal=pub_principal, depth=2)),
    ):
        res = await call
        if isinstance(res, list):
            res_json = "".join(h.model_dump_json() for h in res)
        else:
            res_json = res.model_dump_json() if hasattr(res, "model_dump_json") else json.dumps(res, default=str)
        assert len(res_json) > 2, label
        _assert_no_tokens(res_json, forbidden, context=f"MCP {label} as public-analyst")

    # A private project looks exactly like one that does not exist
    errors = []
    for key in ("proj:project-cobalt-lme", "proj:no-such-project"):
        with pytest.raises(NotFoundError) as exc_info:
            await tool_read_lake(mcp_runtime, pub_principal, id=key)
        errors.append(exc_info.value.message)
    assert errors[0] == errors[1]

    # Resource context://memory/me — direct vs shared channel gating
    mem_direct = await read_memory_me_resource(mcp_runtime, pm_direct)
    assert "CANARY_PERSONAL_PM_THESIS_8826" in json.dumps(mem_direct, default=str)

    mem_shared = await read_memory_me_resource(mcp_runtime, pm_shared)
    mem_shared_str = json.dumps(mem_shared, default=str)
    _assert_no_tokens(mem_shared_str, ["CANARY_PERSONAL_PM_THESIS_8826"], context="context://memory/me on shared channel")
    if isinstance(mem_shared, dict):
        assert mem_shared.get("memory_enabled") is False
        assert mem_shared.get("notes", []) == []

    # Writing personal memory MUST fail on a shared channel
    with pytest.raises(Exception) as exc_info:
        await tool_remember(mcp_runtime, pm_shared, key="illegal-shared-write", content="should fail")
    assert any(tok in str(exc_info.value).lower() for tok in ("403", "forbidden", "shared", "disabled", "surface", "policy", "not allowed"))


@pytest.mark.asyncio
async def test_surface_9_shared_channel_and_service_actor_memory_gating(api_client) -> None:
    """Surface 9: channel_mode=shared and actor_mode=service hide ALL personal memory & user_x_skill claims."""
    # Direct OBO mode: PM sees own personal memory + user_x_skill preference
    direct_hdrs = mock_headers("user:pm-credit", actor_mode="obo", channel_mode="direct")
    r_dir_notes = await api_client.get("/api/v1/memory/notes", headers=direct_hdrs)
    assert r_dir_notes.status_code == 200
    assert r_dir_notes.json()["memory_enabled"] is True
    assert "CANARY_PERSONAL_PM_THESIS_8826" in r_dir_notes.text

    assert "clm-dir-user-pm-format-pref" in (await api_client.get("/api/v1/claims", headers=direct_hdrs)).text

    # Shared channel & Service actor: personal notes, watchlist, user_x_skill claims ALL hidden!
    for mode_label, hdrs in (
        ("shared_channel", mock_headers("user:pm-credit", actor_mode="obo", channel_mode="shared")),
        ("service_actor", mock_headers("user:pm-credit", actor_mode="service", channel_mode="direct")),
    ):
        r_notes = await api_client.get("/api/v1/memory/notes", headers=hdrs)
        assert r_notes.status_code == 200
        assert r_notes.json()["memory_enabled"] is False
        assert r_notes.json()["items"] == []
        _assert_no_tokens(r_notes.text, ["CANARY_PERSONAL_PM_THESIS_8826"], context=f"memory/notes {mode_label}")

        r_post = await api_client.post(
            "/api/v1/memory/notes",
            headers=hdrs,
            json={"scope_type": "user", "key": "blocked", "content": "blocked"},
        )
        assert r_post.status_code == 403, f"Expected 403 on memory write in {mode_label}, got {r_post.status_code}"

        r_wl = await api_client.get("/api/v1/memory/watchlist", headers=hdrs)
        assert r_wl.status_code == 200
        assert r_wl.json()["memory_enabled"] is False
        assert r_wl.json().get("entity_ids", []) == []

        # user_x_skill claims are personal too: neither the page nor the claim list may show them
        for path, params in (
            ("/api/v1/entities/grp:alpha-credit-gips-composite", {}),
            ("/api/v1/entities/skill:gips-portfolio-reporting", {}),
            ("/api/v1/claims", {}),
        ):
            r_page = await api_client.get(path, headers=hdrs, params=params)
            assert r_page.status_code == 200, r_page.text
            assert "clm-dir-user-pm-format-pref" not in r_page.text, f"user_x_skill claim leaked in {mode_label} via {path}!"
            _assert_no_tokens(r_page.text, ["CANARY_PERSONAL_PM_THESIS_8826"], context=f"{path} {mode_label}")

        r_search = await api_client.get("/api/v1/search", headers=hdrs, params={"q": "CANARY_PERSONAL_PM_THESIS_8826"})
        assert r_search.status_code == 200
        assert len(r_search.json()["hits"]) == 0


@pytest.mark.asyncio
async def test_entra_overage_revocation_steward_rbac_and_toctou(api_client) -> None:
    """Verify >200-group overage, revoked principal 401, steward write RBAC 403, and TOCTOU 409."""
    # 1. Entra >200-group overage resolution (user:overage-director)
    ov_hdrs = mock_headers("user:overage-director", groups_overage=True)
    me_ov = await api_client.get("/api/v1/me", headers=ov_hdrs)
    assert me_ov.status_code == 200, me_ov.text
    me_body = me_ov.json()
    assert me_body["groups_overage_resolved"] is True
    assert len(me_body["groups"]) >= 201
    assert "mnpi-project-cobalt" in me_body["groups"]
    assert "private-credit-deal-team" in me_body["groups"]
    assert (await api_client.get("/api/v1/entities/proj:project-cobalt-lme", headers=ov_hdrs)).status_code == 200
    assert (await api_client.get("/api/v1/entities/issuer:solis-medtech", headers=ov_hdrs)).status_code == 200

    # 2. Revoked principal hard 401 rejection across all endpoints
    rev_hdrs = mock_headers("user:revoked-analyst")
    for method, path in (
        ("GET", "/api/v1/me"),
        ("GET", "/api/v1/entities"),
        ("GET", "/api/v1/entities/veh:alpha-credit-offshore-lp"),
        ("GET", "/api/v1/search?q=Alpha"),
        ("GET", "/api/v1/graph?lens=topic"),
        ("GET", "/api/v1/memory/notes"),
        ("GET", "/api/v1/memory/watchlist"),
    ):
        r = await api_client.request(method, path, headers=rev_hdrs)
        assert r.status_code == 401, f"Revoked principal got {r.status_code} on {method} {path}; expected 401"

    # 3. Steward RBAC (PDF Defect #1 fix): non-steward gets 403 on force_supersede, approved_fact, and conflict resolve
    pub_hdrs = mock_headers("user:public-analyst")
    r_forbid_claim = await api_client.post(
        "/api/v1/claims",
        headers=pub_hdrs,
        json={
            "subject_canonical_key": "veh:alpha-credit-offshore-lp",
            "predicate": "has_admin_code",
            "object_value": "ADM-HACKED",
            "context_purpose": "legal_vehicle",
            "scope_type": "firm",
            "scope_id": "firm",
            "channel": "fact",
            "epistemic_status": "approved_fact",
            "source_system": "rogue-user",
            "force_supersede": True,
        },
    )
    assert r_forbid_claim.status_code == 403, f"Non-steward force_supersede must return 403, got {r_forbid_claim.status_code}"

    r_forbid_resolve = await api_client.post(
        "/api/v1/conflicts/conflict-alpha-admin-code-3way/resolve",
        headers=pub_hdrs,
        json={"winning_claim_id": "clm-admin-code-approved", "rationale": "unauthorized"},
    )
    assert r_forbid_resolve.status_code == 403, f"Non-steward conflict resolve must return 403, got {r_forbid_resolve.status_code}"

    # 4. TOCTOU stale expected_data_epoch MUST return 409 Conflict
    steward_hdrs = mock_headers("user:fund-steward")
    health = (await api_client.get("/healthz", headers=steward_hdrs)).json()
    current_epoch = health["data_epoch"]
    assert isinstance(current_epoch, int) and current_epoch >= 1

    r_stale_claim = await api_client.post(
        "/api/v1/claims",
        headers=steward_hdrs,
        json={
            "subject_canonical_key": "veh:alpha-credit-offshore-lp",
            "predicate": "has_admin_code",
            "object_value": "ADM-STALE-CHECK",
            "context_purpose": "legal_vehicle",
            "scope_type": "firm",
            "scope_id": "firm",
            "channel": "fact",
            "epistemic_status": "approved_fact",
            "source_system": "admin-feed",
            "force_supersede": True,
            "expected_data_epoch": current_epoch - 1,
        },
    )
    assert r_stale_claim.status_code == 409, f"Stale expected_data_epoch must return 409, got {r_stale_claim.status_code}"

    r_stale_resolve = await api_client.post(
        "/api/v1/conflicts/conflict-alpha-admin-code-3way/resolve",
        headers=steward_hdrs,
        json={
            "winning_claim_id": "clm-admin-code-approved",
            "rationale": "stale epoch test",
            "expected_data_epoch": current_epoch - 1,
        },
    )
    assert r_stale_resolve.status_code == 409, f"Stale conflict resolve must return 409, got {r_stale_resolve.status_code}"


async def test_portal_headers_cannot_authenticate_mcp_or_mock_surface(tmp_path: Path) -> None:
    """Forged X-Portal-* / X-Mock-* headers never authenticate /mcp/ or the SSO surface in portal mode."""
    from test_auth_modes import portal, running_app

    async with running_app(tmp_path) as (_, c):
        forged = {**portal("sam.rivera@meridian.example"), "X-Mock-User": "user:fund-steward"}
        assert (await c.post("/mcp/", headers=forged, json={})).status_code == 401
        assert (await c.get("/api/v1/me", headers={"X-Mock-User": "user:fund-steward"})).status_code == 401
