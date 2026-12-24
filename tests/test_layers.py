from __future__ import annotations

from pathlib import Path

import pytest
from context_storage._store_common import prepare_incoming_claim
from context_core.bitemporal import resolve_stratified_claims
from context_core.exceptions import ValidationError
from context_core.models import Claim, ClaimCreateInput, Entity, Principal, WallSide
from context_core.org import OrgDirectory

FIX = Path(__file__).parent / "fixtures" / "org.test.yaml"
EXAMPLE = Path(__file__).parent.parent / "config" / "org.example.yaml"


@pytest.fixture()
def org() -> OrgDirectory:
    return OrgDirectory.load(FIX)


def P(email: str, **kw) -> Principal:
    return Principal(user_id=email, display_name=email, email=email, groups=frozenset(kw.pop("groups", [])), **kw)


def _claim(cid, scope_type, scope_id, status="convention", mandatory=False, channel="directive", text="rule"):
    return Claim(
        claim_id=cid, subject_id="e1", predicate="convention", object_value=text, scope_type=scope_type,
        scope_id=scope_id, channel=channel, epistemic_status=status, is_mandatory=mandatory,
    )


def test_example_config_loads():
    d = OrgDirectory.load(EXAMPLE)
    assert d.units["firm"].name == "Meridian Capital"
    assert len(d.units) == 6
    assert d.chain("casey.nguyen@meridian.example")[-1] == "firm"


def base(**over):
    data = {
        "firm": {"id": "firm", "name": "F"},
        "units": [
            {"id": "b", "kind": "bu", "parent": "firm", "name": "B"},
            {"id": "t", "kind": "team", "parent": "b", "name": "T"},
        ],
    }
    data.update(over)
    return data


@pytest.mark.parametrize(
    "units,msg",
    [
        ([{"id": "b", "kind": "bu", "parent": "nope"}], "unknown parent"),
        ([{"id": "b", "kind": "bu", "parent": "firm"}, {"id": "t", "kind": "team", "parent": "firm"}], "must have a bu"),
        ([{"id": "b", "kind": "bu", "parent": "firm"}, {"id": "c", "kind": "bu", "parent": "b"}], "must have the firm"),
        ([{"id": "b", "kind": "bu", "parent": "firm"}, {"id": "b", "kind": "bu", "parent": "firm"}], "duplicate"),
        ([{"id": "b", "kind": "division", "parent": "firm"}], "kind"),
    ],
)
def test_validation_errors(units, msg):
    with pytest.raises(ValueError, match=msg):
        OrgDirectory.from_dict(base(units=units))


def test_firm_required():
    with pytest.raises(ValueError):
        OrgDirectory.from_dict({"units": []})


def test_resolve_login_case_insensitive_and_alias(org):
    assert org.resolve_login("TESS.WARD@meridian.example").email == "tess.ward@meridian.example"
    assert org.resolve_login("tward@corp.meridian.example").email == "tess.ward@meridian.example"
    assert org.resolve_login("nobody@x") is None


def test_chain_two_teams(org):
    assert org.chain("uma.king@meridian.example") == ("team-a1", "team-b1", "bu-a", "bu-b", "firm")
    assert org.chain("nobody@x") == ("firm",)
    # stewards are implicit members
    assert org.chain("bea.stone@meridian.example") == ("bu-a", "firm")


def test_decorate_groups_and_wall(org):
    p = org.decorate(P("tess.ward@meridian.example", wall_side=WallSide.private_side))
    assert p.wall_side == WallSide.public_side  # YAML wins, never raised by caller
    assert {"firm-all", "unit:firm", "unit:team-a1", "unit:bu-a", "unit:team-a1:stewards"} <= p.groups
    assert p.steward_unit_ids == {"team-a1"}
    assert "fund-stewards" not in p.groups
    sam = org.decorate(P("sam.rivera@meridian.example"))
    assert {"fund-stewards", "unit:firm:stewards", "compliance-oversight"} <= sam.groups
    assert org.decorate(P("uma.king@meridian.example")).wall_side == WallSide.private_side


def test_unknown_user(org):
    p = org.decorate(P("ghost@x", groups=["g1"], wall_side=WallSide.private_side))
    assert p.groups == {"g1", "firm-all", "unit:firm"}
    assert p.unit_ids == ("firm",)
    assert p.wall_side == WallSide.public_side


def test_unit_entities(org):
    ents = {e["canonical_key"]: e for e in org.unit_entities()}
    assert ents["unit:firm"]["entity_type"] == "firm" and ents["unit:firm"]["read_acl_groups"] == ["firm-all"]
    assert ents["unit:bu-a"]["entity_type"] == "business_unit"
    t = ents["unit:team-a1"]
    assert t["entity_type"] == "team" and t["read_acl_groups"] == ["unit:team-a1"]
    assert t["write_acl_groups"] == ["unit:team-a1:stewards"] and t["attributes"]["label"] == "fund"


def test_team_directive_applies_only_to_members(org):
    d = _claim("c1", "team", "team-a1")
    member = org.decorate(P("tess.ward@meridian.example"))
    other = org.decorate(P("vic.hall@meridian.example"))
    _, dirs, _ = resolve_stratified_claims([d], principal=member)
    assert [c.claim_id for c in dirs] == ["c1"]
    assert resolve_stratified_claims([d], principal=other)[1] == []
    assert resolve_stratified_claims([d], principal=member, include_shared=False)[1] == []
    b = _claim("c2", "bu", "bu-a")
    assert [c.claim_id for c in resolve_stratified_claims([b], principal=member)[1]] == ["c2"]
    assert resolve_stratified_claims([b], principal=other)[1] == []


def test_firm_unchanged_and_unverified_excluded(org):
    other = org.decorate(P("vic.hall@meridian.example"))
    plain = P("x@y")  # no unit ids at all
    ok = _claim("f1", "firm", "firm")
    assert [c.claim_id for c in resolve_stratified_claims([ok], principal=plain)[1]] == ["f1"]
    for status in ("unverified_observation", "candidate_sop", "disputed"):
        bad = _claim("f2", "firm", "firm", status=status)
        assert resolve_stratified_claims([bad], principal=other)[1] == []
        assert resolve_stratified_claims([bad], principal=other, include_unverified=True)[1] != []


def _entity():
    return Entity(entity_id="e1", entity_type="team", canonical_key="unit:t", display_name="T")


def test_mandatory_team_allowed_and_acl_default():
    pr = P("tess.ward@meridian.example", groups=["firm-all"])
    c = prepare_incoming_claim(
        ClaimCreateInput(subject_id="e1", predicate="convention", object_value="x", channel="directive",
                         scope_type="team", scope_id="team-a1", is_mandatory=True),
        target_entity=_entity(), principal=pr,
    )
    assert c.is_mandatory and c.acl.read_acl_groups == ["unit:team-a1"]
    c = prepare_incoming_claim(
        ClaimCreateInput(subject_id="e1", predicate="convention", object_value="x", channel="directive",
                         scope_type="bu", scope_id="bu-a", read_acl_groups=["firm-all", "extra"]),
        target_entity=_entity(), principal=pr,
    )
    assert c.acl.read_acl_groups == ["firm-all", "extra"]
    with pytest.raises(ValidationError):
        prepare_incoming_claim(
            ClaimCreateInput(subject_id="e1", predicate="p", object_value="x", channel="directive",
                             scope_type="user", scope_id="u", is_mandatory=True),
            target_entity=_entity(), principal=pr,
        )
