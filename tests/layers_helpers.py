"""Shared helpers for the layer, promotion and MCP layer tests (synthetic org on the mock fixture users)."""

from __future__ import annotations

from typing import Any

from context_core.models import Entity
from context_core.org import OrgDirectory

M = "@meridian.local"

ORG_DICT: dict[str, Any] = {
    "firm": {"id": "firm", "name": "Meridian Test Firm", "stewards": [f"david.chen{M}"]},
    "units": [
        {"id": "bu-a", "kind": "bu", "parent": "firm", "name": "Business A", "stewards": [f"marcus.vance{M}"]},
        {"id": "bu-b", "kind": "bu", "parent": "firm", "name": "Business B"},
        {
            "id": "team-a1", "kind": "team", "parent": "bu-a", "name": "Team A1",
            "stewards": [f"rachel.kim{M}"], "members": [f"rachel.kim{M}", f"elena.rostova{M}"],
        },
        {"id": "team-b1", "kind": "team", "parent": "bu-b", "name": "Team B1", "members": [f"devon.brooks{M}"]},
    ],
    "identities": [
        {"email": f"david.chen{M}", "wall_side": "above_the_wall", "groups": ["compliance-oversight"]},
        {"email": f"marcus.vance{M}"},
        {"email": f"rachel.kim{M}"},
        {"email": f"elena.rostova{M}"},
        {"email": f"claire.bennett{M}"},
        {"email": f"devon.brooks{M}", "wall_side": "private_side"},
    ],
}

ELENA = {"X-Mock-User": "user:public-analyst"}  # member of team-a1
RACHEL = {"X-Mock-User": "user:product-lead"}  # steward of team-a1
MARCUS = {"X-Mock-User": "user:pm-credit"}  # steward of bu-a
DAVID = {"X-Mock-User": "user:fund-steward"}  # steward of firm
CLAIRE = {"X-Mock-User": "user:rp-ir"}  # on no team


def build_org() -> OrgDirectory:
    return OrgDirectory.from_dict(ORG_DICT)


async def install_org(app: Any) -> OrgDirectory:
    """Attach the org to the running app and seed the unit entities (idempotent)."""
    org = build_org()
    rt = app.state.runtime
    rt.org = org
    rt.mcp_runtime.extra["org"] = org
    for rec in org.unit_entities():
        await rt.registry.store.upsert_entity(Entity(entity_id=f"ent-{rec['canonical_key'].replace(':', '-')}", **rec))
    # Decorate every resolved principal, so the tests behave the same before and after auth wiring lands.
    orig = rt.auth.resolve_principal

    async def _decorated(headers: Any, **kw: Any) -> Any:
        return org.decorate(await orig(headers, **kw))

    rt.auth.resolve_principal = _decorated
    return org


async def make_memory(client: Any, headers: dict[str, str], key: str, content: str, **extra: Any) -> str:
    r = await client.post("/api/v1/memory/notes", headers=headers, json={"key": key, "content": content, **extra})
    assert r.status_code == 201, r.text
    return r.json()["memory"]["memory_id"]


def promotion_body(source_id: str, *, kind: str = "memory", scope_type: str = "team", scope_id: str = "team-a1", **extra: Any) -> dict[str, Any]:
    return {
        "source": {"kind": kind, "id": source_id},
        "target": {"scope_type": scope_type, "scope_id": scope_id},
        "channel": "directive",
        "rationale": "Applies to the whole layer",
        **extra,
    }
