"""Organisational directory: firm > business unit > team, plus identities.

Pure Python, no database. The YAML file is the source of truth; callers load it
once at start-up and hand the resulting ``OrgDirectory`` around. Nothing in this
module reads configuration implicitly.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from context_core.agents import AgentSpec, agent_user_id, agents_from_dict, is_agent_login
from context_core.assistant_tools import refuse_misspelt, switched_off_from_dict
from context_core.hierarchies import Hierarchies, PageKinds, page_kinds_from_dict
from context_core.models import Principal, WallSide

FIRM_UNIT_ID = "firm"
FIRM_ALL_GROUP = "firm-all"
FIRM_STEWARD_GROUP = "fund-stewards"  # legacy group name used by _is_steward and entity ACLs
COMPLIANCE_GROUP = "compliance-oversight"

log = logging.getLogger(__name__)


def _norm(value: str) -> str:
    return str(value).strip().lower()


@dataclass(frozen=True)
class OrgUnit:
    id: str
    kind: str  # firm | bu | team
    name: str
    parent: str | None
    label: str | None = None
    stewards: tuple[str, ...] = ()
    members: tuple[str, ...] = ()


@dataclass(frozen=True)
class OrgIdentity:
    email: str
    display_name: str = ""
    aliases: tuple[str, ...] = ()
    wall_side: WallSide = WallSide.public_side
    groups: tuple[str, ...] = ()


_ENTITY_TYPE = {"firm": "firm", "bu": "business_unit", "team": "team"}
_LABELS = {None, "fund", "strategy", "desk"}


def scope_label(kind: str) -> str:
    """The words people read for a layer: "bu" is "business unit"."""
    return "business unit" if kind == "bu" else kind


def _as_list(value: Any, where: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{where} must be a list")
    return value


def _likely_mistakes(data: dict[str, Any], units: dict[str, OrgUnit], logins: dict[str, str]) -> list[str]:
    """What loads but is probably not meant. This file is the access list, so a slip gives or takes away access."""
    out = []
    for where, entry, known in (
        ("the file", data, {"firm", "units", "identities", "hierarchies", "page_kinds", "agents", "assistants"}),
        ("firm", data["firm"], {"id", "name", "stewards"}),
        *((f"unit '{u['id']}'", u, {"id", "kind", "name", "parent", "label", "stewards", "members"}) for u in data.get("units") or []),
        *((f"identity '{i['email']}'", i, {"email", "display_name", "aliases", "wall_side", "groups"}) for i in data.get("identities") or []),
    ):
        out += [f"{where}: '{key}' is not a setting and is ignored" for key in entry if key not in known]
    out += [
        f"unit '{u.id}': {who} has access but no entry under identities. Check the spelling"
        for u in units.values() for who in dict.fromkeys((*u.stewards, *u.members)) if who not in logins
    ]
    return out


@dataclass
class OrgDirectory:
    units: dict[str, OrgUnit] = field(default_factory=dict)
    identities: dict[str, OrgIdentity] = field(default_factory=dict)
    _alias_index: dict[str, str] = field(default_factory=dict, repr=False)
    #: The firm's own hierarchies of topics (ADR-018); None when the file has none.
    hierarchies: Hierarchies | None = None
    page_kinds: PageKinds = field(default_factory=PageKinds)
    #: Hosted agents that may be given a key (ADR-020).
    agents: dict[str, AgentSpec] = field(default_factory=dict)
    #: Tools people's assistants may not call (ADR-022).
    switched_off: frozenset[str] = frozenset()
    #: Entries that load but look like slips, for the log and ``python -m context_api.hierarchies check``.
    warnings: tuple[str, ...] = ()

    # ------------------------------------------------------------------ load
    @classmethod
    def load(cls, path: str | Path) -> OrgDirectory:
        with open(path, encoding="utf-8") as fh:
            try:
                return cls.from_dict(yaml.safe_load(fh))
            except RecursionError:
                raise ValueError(f"{path} is nested too deeply to read") from None

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> OrgDirectory:
        if not isinstance(data, dict):
            raise ValueError("org config must be a mapping")
        refuse_misspelt(data)
        firm = data.get("firm")
        if not isinstance(firm, dict):
            raise ValueError("org config needs exactly one 'firm' mapping")
        firm_id = str(firm.get("id") or FIRM_UNIT_ID)
        if firm_id != FIRM_UNIT_ID:
            raise ValueError(f"firm id must be '{FIRM_UNIT_ID}', got '{firm_id}'")

        units: dict[str, OrgUnit] = {
            FIRM_UNIT_ID: OrgUnit(
                id=FIRM_UNIT_ID,
                kind="firm",
                name=str(firm.get("name") or "Firm"),
                parent=None,
                stewards=tuple(_norm(s) for s in _as_list(firm.get("stewards"), "firm.stewards")),
            )
        }
        for raw in _as_list(data.get("units"), "units"):
            if not isinstance(raw, dict) or not raw.get("id"):
                raise ValueError("every unit needs an id")
            uid = str(raw["id"])
            if uid in units:
                raise ValueError(f"duplicate unit id '{uid}'")
            kind = raw.get("kind")
            if kind not in ("bu", "team"):
                raise ValueError(f"unit '{uid}': kind must be 'bu' or 'team', got {kind!r}")
            label = raw.get("label")
            if label not in _LABELS:
                raise ValueError(f"unit '{uid}': label must be one of fund, strategy, desk")
            units[uid] = OrgUnit(
                id=uid,
                kind=kind,
                name=str(raw.get("name") or uid),
                parent=str(raw["parent"]) if raw.get("parent") else None,
                label=label,
                stewards=tuple(_norm(s) for s in _as_list(raw.get("stewards"), f"{uid}.stewards")),
                members=tuple(_norm(s) for s in _as_list(raw.get("members"), f"{uid}.members")),
            )

        for u in units.values():
            if u.kind == "firm":
                continue
            if u.parent is None:
                raise ValueError(f"unit '{u.id}' has no parent")
            if u.parent not in units:
                raise ValueError(f"unit '{u.id}' has unknown parent '{u.parent}'")
            parent = units[u.parent]
            if u.kind == "bu" and parent.kind != "firm":
                raise ValueError(f"bu '{u.id}' must have the firm as parent, got '{u.parent}'")
            if u.kind == "team" and parent.kind != "bu":
                raise ValueError(f"team '{u.id}' must have a bu as parent, got '{u.parent}'")
        # cycle check (defence in depth; kind rules already make cycles impossible)
        for u in units.values():
            seen: set[str] = set()
            cur: OrgUnit | None = u
            while cur is not None and cur.parent is not None:
                if cur.id in seen:
                    raise ValueError(f"cycle detected at unit '{cur.id}'")
                seen.add(cur.id)
                cur = units.get(cur.parent)

        identities: dict[str, OrgIdentity] = {}
        alias_index: dict[str, str] = {}
        for raw in _as_list(data.get("identities"), "identities"):
            if not isinstance(raw, dict) or not raw.get("email"):
                raise ValueError("every identity needs an email")
            email = _norm(raw["email"])
            if email in identities:
                raise ValueError(f"duplicate identity '{email}'")
            try:
                wall = WallSide(raw.get("wall_side") or "public_side")
            except ValueError as exc:
                raise ValueError(f"identity '{email}': invalid wall_side {raw.get('wall_side')!r}") from exc
            ident = OrgIdentity(
                email=email,
                display_name=str(raw.get("display_name") or email),
                aliases=tuple(_norm(a) for a in _as_list(raw.get("aliases"), f"{email}.aliases")),
                wall_side=wall,
                groups=tuple(str(g) for g in _as_list(raw.get("groups"), f"{email}.groups")),
            )
            identities[email] = ident
            for key in (email, *ident.aliases):
                if is_agent_login(key):
                    raise ValueError(f"login '{key}' looks like an agent's. Agents go under agents")
                if alias_index.setdefault(key, email) != email:
                    raise ValueError(f"login '{key}' is claimed by two identities")
        compliance = [i for i in identities.values() if COMPLIANCE_GROUP in i.groups]
        if any(i.wall_side == WallSide.private_side for i in identities.values()) and all(
            i.wall_side == WallSide.public_side for i in compliance
        ):
            log.warning(
                "Nobody in the organisation file is in %s and can read the private side, so changes from the "
                "private side to the public side cannot be approved", COMPLIANCE_GROUP,
            )
        return cls(
            units=units,
            identities=identities,
            _alias_index=alias_index,
            hierarchies=Hierarchies.from_dict(data.get("hierarchies")),
            warnings=tuple(_likely_mistakes(data, units, alias_index)),
            page_kinds=page_kinds_from_dict(data.get("page_kinds")),
            agents=agents_from_dict(data.get("agents"), units),
            switched_off=switched_off_from_dict(data.get("assistants")),
        )

    # ---------------------------------------------------------------- lookup
    def resolve_login(self, login: str | None) -> OrgIdentity | None:
        if not login:
            return None
        email = self._alias_index.get(_norm(login))
        return self.identities.get(email) if email else None

    def listed_email(self, login: str | None) -> str | None:
        """The person's primary email if the file names them (as an identity, member or steward), else None."""
        if not login:
            return None
        ident = self.resolve_login(login)
        if ident is not None:
            return ident.email
        key = _norm(login)
        return key if any(key in (*u.members, *u.stewards) for u in self.units.values()) else None

    def _email_for(self, user: str) -> str:
        ident = self.resolve_login(user)
        return ident.email if ident else _norm(user)

    def chain(self, user_email: str) -> tuple[str, ...]:
        """Unit ids for a user, narrowest to widest: teams, then BUs, then ``firm``."""
        email = self._email_for(user_email)
        # stewards of a unit are implicitly its members
        teams = [u for u in self.units.values() if u.kind == "team" and email in (*u.members, *u.stewards)]
        bus: list[str] = []
        for t in teams:
            if t.parent and t.parent not in bus:
                bus.append(t.parent)
        # a BU-level member (listed on the BU) belongs to that BU directly
        for u in self.units.values():
            if u.kind == "bu" and email in (*u.members, *u.stewards) and u.id not in bus:
                bus.append(u.id)
        out = [t.id for t in teams] + bus + [FIRM_UNIT_ID]
        return tuple(dict.fromkeys(out))

    def steward_units(self, user_email: str) -> frozenset[str]:
        email = self._email_for(user_email)
        return frozenset(u.id for u in self.units.values() if email in u.stewards)

    def agent_principal(self, agent_id: str, unit_id: str) -> Principal | None:
        """An agent working for one unit: a reader like any member, never a steward. None when the file does not allow it."""
        spec, unit = self.agents.get(agent_id), self.units.get(unit_id)
        if spec is None or unit is None or unit_id not in spec.units:
            return None
        chain = [unit.id]
        while (parent := self.units[chain[-1]].parent) is not None:
            chain.append(parent)
        user_id = agent_user_id(spec.id, unit.id)
        return Principal(
            user_id=user_id, display_name=spec.name, email="", agent_id=spec.id, wall_side=spec.wall_side,
            groups=frozenset({FIRM_ALL_GROUP, *(f"unit:{uid}" for uid in chain)}), unit_ids=tuple(chain),
            auth_mode="access_token", actor_mode="service",
        )

    def decorate(self, principal: Principal) -> Principal:
        if principal.agent_id is not None:
            return principal  # its unit and groups come from its key, never from a login
        if principal.viewer_only:
            return principal  # not in this directory: no layers, no firm-wide group
        ident = self.resolve_login(principal.email) or self.resolve_login(principal.user_id)
        key = ident.email if ident else _norm(principal.email or principal.user_id)
        chain = self.chain(key)
        stewards = self.steward_units(key)
        groups = set(principal.groups) | {FIRM_ALL_GROUP}
        groups.update(f"unit:{uid}" for uid in chain)
        groups.update(f"unit:{uid}:stewards" for uid in stewards)
        if FIRM_UNIT_ID in stewards:
            groups.add(FIRM_STEWARD_GROUP)
        wall = principal.wall_side
        if ident is not None:
            groups.update(ident.groups)
            wall = ident.wall_side
        else:
            wall = WallSide.public_side
        return principal.model_copy(
            update={
                "unit_ids": chain,
                "steward_unit_ids": frozenset(stewards),
                "groups": frozenset(groups),
                "wall_side": wall,
            }
        )

    # --------------------------------------------------------------- entities
    def unit_entities(self) -> list[dict[str, Any]]:
        """Plain dicts, one per unit, shaped for the entity-create path.

        Keys: canonical_key, entity_type, display_name, description,
        read_acl_groups, write_acl_groups, owner_group, attributes.
        """
        out: list[dict[str, Any]] = []
        for u in self.units.values():
            out.append(
                {
                    "canonical_key": f"unit:{u.id}",
                    "entity_type": _ENTITY_TYPE[u.kind],
                    "display_name": u.name,
                    "description": f"{scope_label(u.kind).capitalize()}: {u.name}",
                    "owner_group": f"unit:{u.id}:stewards",
                    "read_acl_groups": [FIRM_ALL_GROUP] if u.kind == "firm" else [f"unit:{u.id}"],
                    "write_acl_groups": [f"unit:{u.id}:stewards"],
                    "attributes": {
                        "unit_id": u.id,
                        "unit_kind": u.kind,
                        "parent": u.parent,
                        **({"label": u.label} if u.label else {}),
                    },
                }
            )
        return out

    def unit_chain_info(self, unit_ids: tuple[str, ...] | list[str]) -> list[dict[str, Any]]:
        return [
            {"unit_id": uid, "kind": self.units[uid].kind, "name": self.units[uid].name, "label": self.units[uid].label}
            for uid in unit_ids
            if uid in self.units
        ]
