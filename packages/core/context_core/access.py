"""Who may come in, and what a viewer may see.

Sign-in and access are separate questions. A sign-in provider (the firm's single sign-on proxy, or an
optional module such as ``context_signin.entra``) answers only "who is this?" with a ``SignedIn``. The
lake then answers "what may they see?" from two places it controls:

- the organisation file: people listed there are members, with their own layers and rights;
- viewer assignments, made in the app: read-only access to one team, business unit, topic or the firm.

Someone with neither is refused everywhere, including for viewing.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from context_core.models import Principal, WallSide
from context_core.org import FIRM_ALL_GROUP, FIRM_STEWARD_GROUP, FIRM_UNIT_ID, OrgDirectory

ViewerTarget = Literal["unit", "topic"]


@dataclass(frozen=True)
class SignedIn:
    """The answer of a sign-in provider: an identity and nothing else.

    ``login`` is matched to the organisation file and to viewer assignments, so it must be a value the
    identity provider controls and the person cannot edit.
    """

    login: str
    display_name: str = ""
    roles: tuple[str, ...] = ()


class SignInProvider(Protocol):
    """What a bolt-on sign-in module implements."""

    async def sign_in(self, headers: Mapping[str, str]) -> SignedIn:
        """Return who is calling, or raise ``AuthenticationError``."""
        ...


@dataclass(frozen=True)
class ViewerScope:
    """What a person's active assignments open up, resolved by the store."""

    unit_ids: frozenset[str] = frozenset()
    topic_ids: frozenset[str] = frozenset()  # assigned topics and everything nested under them
    record_ids: frozenset[str] = frozenset()  # entities, claims and knowledge items filed there


def _unit_group(unit_id: str) -> str:
    return FIRM_ALL_GROUP if unit_id == FIRM_UNIT_ID else f"unit:{unit_id}"


def with_viewing(member: Principal, scope: ViewerScope) -> Principal:
    """A member who is also a viewer elsewhere: reads more, but gains no layer, vote or edit right."""
    extra = frozenset(_unit_group(u) for u in scope.unit_ids) - member.groups
    if not extra:
        return member
    return member.model_copy(update={"groups": member.groups | extra, "viewer_groups": extra})


def viewer_principal(person: Principal, scope: ViewerScope) -> Principal:
    """Someone outside the organisation file: public side, read-only, only what was assigned."""
    groups = frozenset(_unit_group(u) for u in scope.unit_ids)
    return person.model_copy(
        update={
            "roles": frozenset(),
            "groups": groups,
            "viewer_groups": groups,
            "wall_side": WallSide.public_side,
            "unit_ids": (),
            "steward_unit_ids": frozenset(),
            "viewer_only": True,
            "viewer_topic_ids": scope.topic_ids,
            "viewer_record_ids": scope.record_ids,
        }
    )


def is_firm_steward(principal: Principal) -> bool:
    return FIRM_UNIT_ID in principal.steward_unit_ids or FIRM_STEWARD_GROUP in principal.own_groups


def may_assign(principal: Principal, target_type: str, target_id: str) -> bool:
    """Stewards assign viewers to their own unit. Topics and the firm span teams, so firm stewards do those."""
    if principal.viewer_only or principal.revoked:
        return False
    if is_firm_steward(principal):
        return True
    return target_type == "unit" and target_id != FIRM_UNIT_ID and target_id in principal.steward_unit_ids


def assignable_units(principal: Principal, org: OrgDirectory | None) -> list[dict[str, Any]]:
    if org is None:
        return []
    return [
        {"target_type": "unit", "target_id": u.id, "kind": u.kind, "name": u.name}
        for u in org.units.values()
        if may_assign(principal, "unit", u.id)
    ]
