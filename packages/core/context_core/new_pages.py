"""Pages people make in the wiki: where they may go, what kinds they may be, and the change that proposes one.

The person gives a title, a kind, a home and a short text. Everything that decides who can read or approve
the page is set here from the organisation file and the author's own side of the information barrier.
"""

from __future__ import annotations

import re
import uuid
from contextvars import ContextVar
from typing import Any, Iterable

from context_core.content_checks import content_reasons
from context_core.exceptions import AuthorizationError, ValidationError
from context_core.models import Claim, ClaimCreateInput, ClaimUpdateInput, Entity, Principal, WallSide
from context_core.moving_numbers import find_moving_numbers, maybe_moving_numbers
from context_core.org import FIRM_ALL_GROUP, FIRM_UNIT_ID, OrgDirectory
from context_core.policy import wall_allows
from context_core.versioning import ChangeItemInput
from context_core.vocabulary import ROOT_ENTITY_TYPE, VocabTerm

#: What a request for a page is called among a unit's facts.
PAGE_REQUEST = "page_request"
MAX_REQUESTS = 10  # one person's, waiting in one unit
#: Set while the server itself writes a request. Every other way of writing one is refused (``guard_request``).
asking: ContextVar[bool] = ContextVar("asking", default=False)

#: Kinds that come from somewhere else: the organisation file, sign-in, the Topics screen and imports.
_MADE_ELSEWHERE = frozenset(
    {ROOT_ENTITY_TYPE, "org_unit", "firm", "business_unit", "team", "user", "topic", "skill", "knowledge_item", "document_artifact"}
)


def page_kinds(terms: Iterable[VocabTerm], org: OrgDirectory | None = None) -> list[str]:
    """Kinds of page a person can make: every approved kind apart from the ones made elsewhere."""
    terms = list(terms)
    excluded = _MADE_ELSEWHERE | (org.page_kinds.hide if org else frozenset())
    excluded |= {t.key for t in terms if t.parent_key == "org_unit"}
    return [t.key for t in terms if t.status == "active" and t.key not in excluded]


def page_homes(principal: Principal, org: OrgDirectory | None) -> list[dict[str, Any]]:
    """The author's own units that have a steward able to read, and so approve, the page. Widest last."""
    if org is None or principal.viewer_only or principal.revoked:
        return []
    out = []
    for uid in org.chain(principal.email or principal.user_id):
        unit = org.units[uid]
        if uid not in principal.unit_ids:
            continue
        sides = [ident.wall_side if (ident := org.resolve_login(s)) else WallSide.public_side for s in unit.stewards]
        if any(wall_allows(side, principal.wall_side) for side in sides):
            out.append({"unit_id": uid, "kind": unit.kind, "name": unit.name})
    return out


def new_page_item(
    *,
    title: str,
    summary: str,
    kind: str,
    unit_id: str,
    principal: Principal,
    org: OrgDirectory | None,
    kinds: Iterable[str],
    readable: Iterable[Entity],
    topics: Iterable[str] = (),
) -> ChangeItemInput:
    """The change that proposes the page. ``readable`` is every page the author can read."""
    if principal.viewer_only:
        raise AuthorizationError("Viewers have read-only access")
    title, summary = " ".join(title.split()), summary.strip()
    if not title or not summary:
        raise ValidationError("A page needs a title and a short text")
    if unit_id not in {h["unit_id"] for h in page_homes(principal, org)}:
        raise AuthorizationError("You can only add pages to your own teams, where a steward can approve them")
    if kind not in set(kinds):
        raise ValidationError(f"Unknown kind of page: {kind}")
    if any(e.display_name.casefold() == title.casefold() and e.status != "archived" for e in readable):
        raise ValidationError(f"There is already a page called {title}")
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60].strip("-") or "page"
    # The change service adds an ending, which keeps the key unique without telling the author whether a page
    # they cannot read has the same name
    stewards = f"unit:{unit_id}:stewards"
    page = Entity(
        entity_id=f"ent-page-{slug}",
        entity_type=kind,
        canonical_key=f"{kind}:{slug}",
        display_name=title,
        description=summary,
        # Written on the author's own side of the barrier, never a lower one
        wall_side=principal.wall_side,
        read_acl_groups=[FIRM_ALL_GROUP if unit_id == FIRM_UNIT_ID else f"unit:{unit_id}"],
        write_acl_groups=[stewards],
        owner_group=stewards,
        attributes={"home_unit_id": unit_id, "topics": list(topics)},
    )
    return ChangeItemInput(record_type="entity", op="upsert", record_id=page.entity_id, payload=page.model_dump(mode="json"))


def guard_request(predicate: str, patch: ClaimUpdateInput | None = None) -> None:
    """Refuse to make a request by another way than asking, which would skip its rules, or to do more to one than close it."""
    if predicate != PAGE_REQUEST:
        return
    if patch is None and not asking.get():
        raise ValidationError("Use Ask for a page to send a request")
    if patch is not None and (
        patch.epistemic_status != "revoked"
        or any(v is not None for v in (patch.object_value, patch.valid_from, patch.valid_to, patch.is_mandatory, patch.facets, patch.evidence))
    ):
        raise ValidationError("A request for a page is not a fact. Write the page, then close the request with Done.")


def page_request(
    *, words: str, unit_id: str, principal: Principal, org: OrgDirectory | None, waiting: Iterable[Claim] = ()
) -> ClaimCreateInput | None:
    """What someone could not find, as a gap on the page of one of their own units, or None if the same request is
    already waiting there. Everyone who can read the unit's page can read it, as they can read the gaps that
    assistants report, and the person is told so before they send it.

    Only people on the public side can ask. A request that crossed the barrier, even with approval, would tell the
    public side what the private side is looking for.
    """
    if principal.viewer_only or principal.wall_side is not WallSide.public_side:
        raise AuthorizationError("Only members on the public side can ask for a page here")
    if unit_id not in {h["unit_id"] for h in page_homes(principal, org)}:
        raise AuthorizationError("You can only ask your own teams, where a steward can read it")
    words = " ".join(re.sub(r"[\[\]]", " ", words).split())  # no links: one would make a page look easy to find
    if not words:
        raise ValidationError("Say what the page should be about")
    if reasons := content_reasons(words):
        raise ValidationError("Content check failed: " + "; ".join(reasons))
    if find_moving_numbers(words) or maybe_moving_numbers(words):
        raise ValidationError("Leave figures out: say what the page should be about")
    waiting = list(waiting)
    if any(c.object_value.casefold() == words.casefold() for c in waiting):
        return None
    if sum(c.created_by == principal.user_id for c in waiting) >= MAX_REQUESTS:
        raise ValidationError(f"{MAX_REQUESTS} of your requests are waiting there already")
    stewards = f"unit:{unit_id}:stewards"
    return ClaimCreateInput(
        subject_canonical_key=f"unit:{unit_id}",
        predicate=PAGE_REQUEST,
        object_value=words,
        context_purpose=f"page-request:{uuid.uuid4().hex[:12]}",  # each is its own; two do not disagree
        scope_type={"team": "team", "bu": "bu"}.get(org.units[unit_id].kind, "firm") if org else "firm",
        scope_id=unit_id,
        kind="gap",
        source_system="web:page-request",
        excerpt=f"Asked for by {principal.display_name}",
        wall_side=WallSide.public_side,
        read_acl_groups=[FIRM_ALL_GROUP if unit_id == FIRM_UNIT_ID else f"unit:{unit_id}"],
        write_acl_groups=[stewards],
    )
