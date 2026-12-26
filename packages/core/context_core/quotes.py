"""Words an assistant quotes as evidence, checked by the server (ADR-024).

A quote counts as checked only if it is on the page or fact it is said to come from, as the person can read it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from context_core.agent_work import Record, record_id, record_text
from context_core.content_checks import content_reasons, hidden_reasons
from context_core.exceptions import NotFoundError, ValidationError
from context_core.models import Claim, Entity, Principal, WallSide
from context_core.moving_numbers import find_moving_numbers
from context_core.org import FIRM_ALL_GROUP, OrgDirectory
from context_core.policy import wall_allows
from context_core.ports import StorePort

MIN_QUOTE, MAX_QUOTE = 10, 300


def squash(text: str) -> str:
    return " ".join((text or "").split())


@dataclass(frozen=True)
class Quote:
    """Words the server found on the page or fact they are said to come from."""

    text: str
    source: Record
    page: Entity  # the page it is on, which is the source itself unless that is a fact

    @property
    def id(self) -> str:
        return record_id(self.source)

    def line(self) -> str:
        return f"“{self.text}” ({self.id})"

    def open_to(self, groups: Iterable[str], wall: WallSide | str, org: OrgDirectory | None) -> bool:
        """Whether every member who will read the change can also open the source."""
        s = self.source
        readers, side = (s.acl.read_acl_groups, s.acl.wall_side) if isinstance(s, Claim) else (s.read_acl_groups, s.wall_side)
        if not wall_allows(wall, side):
            return False
        return FIRM_ALL_GROUP in readers or bool(groups := list(groups)) and all(_with_wider(g, org).intersection(readers) for g in groups)

    def open_to_viewers(self, groups: Iterable[str]) -> bool:
        """Whether that also holds for someone who only views these pages. A viewer of a team holds the team's group and
        neither its business unit's nor the firm's, so the source itself has to name every group."""
        s = self.source
        return set(groups) <= set(s.acl.read_acl_groups if isinstance(s, Claim) else s.read_acl_groups)


def _with_wider(group: str, org: OrgDirectory | None) -> set[str]:
    """A unit's group and those of the units it belongs to, which its members hold too."""
    out, uid = {group}, group.removeprefix("unit:")
    while org is not None and group.startswith("unit:") and (unit := org.units.get(uid)) is not None and unit.parent:
        uid = unit.parent
        out.add(f"unit:{uid}")
    return out


async def find_quote(store: StorePort, principal: Principal, *, quote: str, source: str) -> Quote:
    """The quote, checked against what this person can read. Only current shared facts and pages can be quoted."""
    text = squash(quote)
    if not source.strip() or not MIN_QUOTE <= len(text) <= MAX_QUOTE:
        raise ValidationError(f"A quote needs quote_from, the page or fact it is on, and {MIN_QUOTE} to {MAX_QUOTE} characters")
    if content_reasons(text) or hidden_reasons(text) or find_moving_numbers(text):
        raise ValidationError("The quote holds a secret, a sensitive topic or a figure that keeps changing. Quote something else")
    ident = source.strip()
    ident = ident.rpartition("#")[2] if "#clm-" in ident else ident.partition("#")[0].partition("@")[0]
    found: Record | None = None
    claim = await store.get_claim(ident, principal=principal)
    if claim is None:
        page = await store.get_entity(ident, principal=principal)
        found = page if page is not None and page.status != "archived" else None
    else:
        page = await store.get_entity(claim.subject_id, principal=principal)
        current = claim.superseded_at is None and claim.epistemic_status in ("approved_fact", "convention")  # nobody has agreed to the others
        found = claim if current and claim.scope_type in ("team", "bu", "firm") else None
    if found is None or page is None:
        raise NotFoundError("quote_from is not a page or an approved, current fact the person can read")
    if text not in squash(record_text(found)):
        raise ValidationError(f"That quote is not in {record_id(found)}. Copy the words exactly, or say where this comes from in evidence instead")
    return Quote(text, found, page)


__all__ = ["MAX_QUOTE", "Quote", "find_quote", "squash"]
