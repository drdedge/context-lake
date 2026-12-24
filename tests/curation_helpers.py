"""Shared helpers for the curation tests: a synthetic Meridian org on the mock fixture users.

team-a1 has four people (Rachel steward, Elena, Claire on the public side; Devon on the private side),
team-a2 belongs to the same BU (Marcus steward), team-b1 is a two-person team in another BU.
"""

from __future__ import annotations

from typing import Any

from context_core.models import ClaimCreateInput, Entity, Principal
from context_core.org import OrgDirectory

M = "@meridian.local"

ORG_DICT: dict[str, Any] = {
    "firm": {"id": "firm", "name": "Meridian Test Firm", "stewards": [f"david.chen{M}"]},
    "units": [
        {"id": "bu-a", "kind": "bu", "parent": "firm", "name": "Business A", "stewards": [f"marcus.vance{M}"]},
        {"id": "bu-b", "kind": "bu", "parent": "firm", "name": "Business B"},
        {
            "id": "team-a1", "kind": "team", "parent": "bu-a", "name": "Team Alpha",
            "stewards": [f"rachel.kim{M}"],
            "members": [f"rachel.kim{M}", f"elena.rostova{M}", f"claire.bennett{M}", f"devon.brooks{M}"],
        },
        {
            "id": "team-a2", "kind": "team", "parent": "bu-a", "name": "Team Bravo",
            "stewards": [f"marcus.vance{M}"], "members": [f"marcus.vance{M}"],
        },
        {"id": "team-b1", "kind": "team", "parent": "bu-b", "name": "Team Charlie", "members": [f"priya.patel{M}", f"david.chen{M}"]},
    ],
    "identities": [
        {"email": f"david.chen{M}", "wall_side": "public_side", "groups": ["compliance-oversight"]},
        {"email": f"marcus.vance{M}"},
        {"email": f"rachel.kim{M}"},
        {"email": f"elena.rostova{M}"},
        {"email": f"claire.bennett{M}"},
        {"email": f"devon.brooks{M}", "wall_side": "private_side"},
        {"email": f"priya.patel{M}"},
    ],
}

ELENA = {"X-Mock-User": "user:public-analyst"}  # team-a1 member
CLAIRE = {"X-Mock-User": "user:rp-ir"}  # team-a1 member
RACHEL = {"X-Mock-User": "user:product-lead"}  # team-a1 steward
DEVON = {"X-Mock-User": "user:private-deal-team"}  # team-a1 member, private side
MARCUS = {"X-Mock-User": "user:pm-credit"}  # bu-a and team-a2 steward
DAVID = {"X-Mock-User": "user:fund-steward"}  # firm steward

ALL_UNITS = ("firm", "bu-a", "bu-b", "team-a1", "team-a2", "team-b1")


def build_org() -> OrgDirectory:
    return OrgDirectory.from_dict(ORG_DICT)


async def install_org(app: Any) -> OrgDirectory:
    org = build_org()
    rt = app.state.runtime
    rt.org = org
    rt.auth.org = org
    rt.mcp_runtime.extra["org"] = org
    for rec in org.unit_entities():
        await rt.registry.store.upsert_entity(Entity(entity_id=f"ent-{rec['canonical_key'].replace(':', '-')}", **rec))
    orig = rt.auth.resolve_principal

    async def _decorated(headers: Any, **kw: Any) -> Any:
        return org.decorate(await orig(headers, **kw))

    rt.auth.resolve_principal = _decorated
    return org


async def principal(app: Any, headers: dict[str, str]) -> Principal:
    rt = app.state.runtime
    return await rt.auth.resolve_principal(headers, store=rt.registry.store)


def admin() -> Principal:
    """A setup principal that stewards every unit (writes seed claims straight through)."""
    groups = {"firm-all", "fund-stewards"} | {f"unit:{u}" for u in ALL_UNITS} | {f"unit:{u}:stewards" for u in ALL_UNITS}
    return Principal(
        user_id="user:test-admin", display_name="Admin", email="admin@meridian.local", groups=frozenset(groups),
        wall_side="above_the_wall", auth_mode="local_mock", unit_ids=ALL_UNITS, steward_unit_ids=frozenset(ALL_UNITS),
    )


async def seed_claim(app: Any, unit: str, text: str, *, kind: str = "team", channel: str = "directive", **prov: Any) -> str:
    store = app.state.runtime.registry.store
    ent = await store.get_entity_raw(f"unit:{unit}")
    body = ClaimCreateInput(
        subject_id=ent.entity_id, predicate="convention" if channel == "directive" else "observation", object_value=text,
        scope_type=kind, scope_id=unit, channel=channel,
        epistemic_status="convention" if channel == "directive" else "approved_fact",
        read_acl_groups=["firm-all"] if unit == "firm" else [f"unit:{unit}"], write_acl_groups=[f"unit:{unit}:stewards"],
        **prov,
    )
    res = await store.write_claim(body, principal=admin())
    return res.claim.claim_id


async def remember(client: Any, headers: dict[str, str], key: str, content: str, memory_type: str = "feedback") -> str:
    r = await client.post("/api/v1/memory/notes", headers=headers, json={"key": key, "content": content, "memory_type": memory_type})
    assert r.status_code == 201, r.text
    return r.json()["memory"]["memory_id"]


async def inbox(client: Any, headers: dict[str, str], role: str = "mine") -> dict[str, Any]:
    r = await client.get(f"/api/v1/curation/inbox?role={role}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def kinds(box: dict[str, Any]) -> list[str]:
    return [s["kind"] for s in box["suggestions"]]
