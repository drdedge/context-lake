"""Changes an assistant asks for, held until the person it works for decides (ADR-017).

A skill makes one call (``file_proposal``) with everything it wants to add or change. Nothing is written: each item
is checked with the same rules a real change meets, and kept. The person opens the proposal in the web app, signed
in, sees the exact text of every item and what will happen to it, and approves, edits or leaves out each one
(``approve``). Only then does each item become a change of its own.

An assistant's token can file, read and withdraw proposals. It can never approve one: ``approve`` is called only by
the signed-in routes, because a server cannot tell a click inside a chat client from the model's own tool call.

Approving is agreeing to ask, not a steward's decision. The changes keep the source "harness", so the approval rules
for assistants still apply: rules, new pages, business-unit, firm and private-side changes go on to a steward.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from context_core import links
from context_core.compression import format_utc, utc_now
from context_core.content_checks import content_reasons, find_secrets, hidden_reasons, plain_statement, statement_reasons
from context_core.evidence import QUOTED, UNCHECKED
from context_core.exceptions import ContextLakeError, NotFoundError, OptimisticConcurrencyError, ValidationError
from context_core.layer_service import _store_of, decorated, org_of, versions_of
from context_core.models import Claim, ClaimCreateInput, Principal, Provenance
from context_core.new_pages import new_page_item, page_kinds
from context_core.org import FIRM_STEWARD_GROUP, FIRM_UNIT_ID, OrgDirectory
from context_core.policy import wall_allows
from context_core.promotions import most_restrictive_wall
from context_core.record_service import alike_note
from context_core.records import Directory
from context_core.quotes import MAX_QUOTE, Quote, find_quote
from context_core.versioning import (
    PROPOSED_PURPOSE,
    PlannedChange,
    Attribution,
    ChangeItemInput,
    ChangeSet,
    PromotionContext,
    current_attribution,
    planning,
    promotion_context,
    redline_text,
)

logger = logging.getLogger(__name__)

SOURCE = "harness"
PERSONAL = "personal"
KINDS = ("note", "fact", "rule", "page", "correct", "retire", "gap", "promote")
MAX_ITEMS = 50
MAX_WAITING = 10
KEEP_DAYS = 14
STATEMENT_MAX = 2_000
TEXT_MAX = 20_000
#: An approval cut short by a restart can be finished after this long.
_STALE_AFTER = timedelta(minutes=5)

_LAYER_SCOPES = ("team", "bu", "firm")


class ProposalItem(BaseModel):
    """One thing to add or change. The person sees ``title`` and ``text`` exactly as given."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=120, description="Your stable name for this item. Proposing the same key again updates it")
    kind: str = Field(description="note, fact, rule, page, correct, retire, gap or promote (or a record kind such as sop)")
    to: str = Field(default=PERSONAL, max_length=128, description='"personal", or the id of one of the user\'s teams')
    title: str = Field(default="", max_length=120)
    text: str = Field(default="", max_length=TEXT_MAX, description="The exact final text")
    page: str = Field(default="", max_length=256, description="Key of the page a fact or gap is about, or of a page or record to rewrite")
    claim_id: str = Field(default="", max_length=128, description="For correct and retire")
    based_on: str = Field(default="", max_length=256, description="For promote and record kinds: the id of what to share one layer up")
    reason: str = Field(default="", max_length=600)
    evidence: str = Field(default="", max_length=300, description="One plain line on where this comes from. Shown as your words, not checked")
    quote: str = Field(default="", max_length=MAX_QUOTE, description="Better than evidence: the exact words on a lake page or fact that show this. The server checks them")
    quote_from: str = Field(default="", max_length=256, description="With quote: the id or ref of that page or fact, from search or read")
    add: bool = Field(default=False, description="For record kinds: only add these fields to the record of the same name, and replace nothing")
    fields: dict[str, Any] = Field(default_factory=dict, description="Values for a record kind; page_kind for a new page; channel (fact or directive) for promote")


class ItemDecision(BaseModel):
    """What the person chose for one item. ``title``, ``text`` and ``fields`` replace the assistant's words when given."""

    model_config = ConfigDict(extra="forbid")

    key: str
    include: bool
    title: str | None = Field(default=None, max_length=120)
    text: str | None = Field(default=None, max_length=TEXT_MAX)
    fields: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _proposals_of(runtime: Any) -> Any:
    registry = getattr(runtime, "registry", None)
    if registry is not None:
        return registry.proposals
    return runtime.extra["proposals"]()


def _versions(runtime: Any) -> Any:
    versions = versions_of(runtime)
    if versions is None:
        raise ValidationError("Version control is not enabled for this runtime")
    return versions


def _record_service() -> Any:
    """The record kinds (systems, data sources, procedures, profiles), when that module is installed."""
    try:
        from context_core import record_service
    except ImportError:
        return None
    return record_service


def item_kinds() -> tuple[str, ...]:
    records = _record_service()
    return KINDS + (tuple(records.KINDS) if records is not None else ())


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _digest(item: dict[str, Any]) -> str:
    """The same content gives the same digest; why it was proposed does not count."""
    item = item | {"fields": {k: v for k, v in (item.get("fields") or {}).items() if k != "suggestion_id"}}
    return _sha({k: item.get(k) for k in ("kind", "to", "title", "text", "page", "claim_id", "based_on", "fields")} | ({"add": True} if item.get("add") else {}))


def _label(item: dict[str, Any]) -> str:
    text = item.get("title") or plain_statement(item.get("text")) or item.get("claim_id") or item["key"]
    return text if len(text) <= 90 else text[:89] + "…"


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def _as_words(name: str) -> str:
    """A short name such as ``q3-leaver_list`` or ``leaverList`` as words, so the content checks can read it."""
    return " ".join(re.sub(r"(?<=[a-z0-9])(?=[A-Z])|[\W_]+", " ", name).split())


def _clean_reasons(item: ProposalItem) -> list[str]:
    texts = [item.key, _as_words(item.key), item.title, item.text, item.reason, item.evidence, item.quote, item.quote_from, *_strings(item.fields)]
    personal = item.to == PERSONAL and item.kind not in ("page", "correct", "retire")
    reasons = [] if item.key == plain_statement(item.key) else ["the key must be one plain line"]
    for t in texts:
        found = hidden_reasons(t) + (find_secrets(t) if personal else content_reasons(t))
        reasons += [r for r in found if r not in reasons]
    return reasons


def _cut_short(row: dict[str, Any]) -> bool:
    """An approval that a restart stopped part of the way through."""
    return row["status"] == "applying" and row["updated_at"] <= format_utc(utc_now() - _STALE_AFTER)


def _expired(row: dict[str, Any]) -> bool:
    return (row["status"] == "waiting" or _cut_short(row)) and row["expires_at"] <= format_utc(utc_now())


def _open(row: dict[str, Any]) -> bool:
    """Still for the person to decide, including an approval that a restart cut short."""
    return (row["status"] == "waiting" or _cut_short(row)) and not _expired(row)


def _saving(row: dict[str, Any]) -> bool:
    """Approved, and being saved right now, or cut short too recently to tell."""
    return row["status"] == "applying" and not _cut_short(row)


def _undecided(row: dict[str, Any]) -> None:
    if _saving(row):
        raise ValidationError("This proposal is still being saved. Look again in a few minutes")
    if not _open(row):
        raise ValidationError("This proposal has already been decided")


def _forget(item: dict[str, Any]) -> None:
    """Keep only a label once an item is decided: the record itself is the copy that can be corrected or deleted."""
    item["label"] = _label(item)
    for k in ("text", "title", "fields", "reason", "evidence", "quote", "quote_from"):
        item.pop(k, None)


# ---------------------------------------------------------------------------
# From an item to the change it stands for
# ---------------------------------------------------------------------------


@dataclass
class _Plan:
    title: str
    changes: list[ChangeItemInput]
    #: Unit whose stewards hear about it if the rules save it without them.
    unit_id: str | None = None
    notes: tuple[str, ...] = ()
    #: For a record kind: its fields as they will be stored.
    record: dict[str, Any] | None = None
    #: What the server checked about where the text comes from (teammates who hold the same note).
    context: PromotionContext | None = None
    #: Evidence the server found in the lake.
    quote: Quote | None = None
    #: Where it comes from, as it is kept with the change.
    origin: str | None = None


def _team(org: OrgDirectory | None, principal: Principal, unit_id: str) -> str:
    """One step up only: an assistant proposes to the person's own teams, never straight to a wider layer."""
    teams = [u for u in principal.unit_ids if org is not None and u in org.units and org.units[u].kind == "team"]
    if unit_id not in teams:
        allowed = ", ".join([PERSONAL, *teams])
        raise ValidationError(f"'to' must be one of: {allowed}. Wider layers are reached one step at a time with promote")
    return unit_id


async def _current_claim(runtime: Any, principal: Principal, slot: str) -> Claim | None:
    latest = _versions(runtime).ledger.latest_version("claim", slot)
    payload = latest.payload if latest is not None else None
    if not payload or payload.get("epistemic_status") == "revoked":
        return None
    claim = await _store_of(runtime).get_claim(payload["claim_id"], principal=principal)
    return claim if claim is not None and claim.superseded_at is None else None


async def _plan(runtime: Any, principal: Principal, item: ProposalItem, *, slot: str, record_id: str | None, origin: str | None) -> _Plan:
    """The change an item stands for. ``record_id`` is what the same key saved before, if anything, and ``origin`` its evidence."""
    kind = item.kind
    if kind in ("note", "fact", "rule", "gap") and not item.text.strip():
        raise ValidationError(f"A {kind} needs text")
    if kind in ("correct", "retire"):
        return await _plan_correction(runtime, principal, item, origin)
    if kind == "page":
        return await _plan_page(runtime, principal, item, record_id)
    if kind == "promote":
        return await _plan_promotion(runtime, principal, item)
    if kind == "note":
        return await _plan_note(runtime, principal, item, record_id)
    if kind in ("fact", "rule", "gap"):
        return await _plan_statement(runtime, principal, item, slot, record_id, origin)
    records = _record_service()
    if records is not None and kind in records.KINDS:
        layer = "me" if item.to == PERSONAL else item.to  # which layers a record may reach is that module's rule
        fields = {**({"name": item.title} if item.title and not item.based_on else {}), **item.fields}
        if item.add and item.page:
            raise ValidationError("Give page to rewrite a record, or add to add to it, not both")
        plan = await records.plan_record(
            runtime, principal, kind=kind, fields=fields, layer=layer, id=None if item.add else item.page or record_id,
            based_on=item.based_on or None, add=item.add,
        )
        if len(plan.items) != 1:
            raise ValidationError(f"A {kind} must be one record")
        shared = [f"Shares {plan.record.get('name') or item.based_on}, as it stands in the layer below or your own notes"] if item.based_on else []
        notes = (*shared, *plan.notes, *(f"Still open: {q}" for q in plan.gaps))
        return _Plan(title=plan.title, changes=list(plan.items), notes=notes, record=plan.record)
    raise ValidationError(f"kind must be one of: {', '.join(item_kinds())}")


async def _plan_note(runtime: Any, principal: Principal, item: ProposalItem, record_id: str | None) -> _Plan:
    if item.to != PERSONAL:
        raise ValidationError("A note is personal. To tell a team, propose a fact, rule or page")
    if record_id is not None and await _store_of(runtime).get_memory(record_id, principal=principal) is None:
        record_id = None  # deleted since
    payload = {"scope_type": "user", "key": item.title or item.key, "content": item.text, "memory_type": "note", "origin": "mcp"}
    change = ChangeItemInput(record_type="memory", op="upsert", record_id=record_id, payload=payload)
    return _Plan(title=f"Note: {_label(item.model_dump())}", changes=[change])


async def _plan_page(runtime: Any, principal: Principal, item: ProposalItem, record_id: str | None) -> _Plan:
    store = _store_of(runtime)
    if not item.text.strip():
        raise ValidationError("A page needs text")
    known = item.page or record_id
    page = await store.get_entity(known, principal=principal) if known else None
    if item.page and page is None:
        raise NotFoundError(f"Page not found: {item.page}")
    if page is not None:
        payload = {"canonical_key": page.canonical_key, "description": item.text.strip()} | ({"display_name": item.title} if item.title else {})
        change = ChangeItemInput(record_type="entity", op="upsert", record_id=page.entity_id, payload=payload)
        return _Plan(title=f"Change page: {page.display_name}", changes=[change])
    if item.to == PERSONAL:
        raise ValidationError("A page belongs to a team. Use a note for the person's own layer")
    unit_id = _team(org_of(runtime), principal, item.to)
    kinds = page_kinds(await store.list_vocab_terms(vocab="entity_type"))
    kind = str(item.fields.get("page_kind") or "")
    if kind not in kinds:
        raise ValidationError(f"A new page needs fields.page_kind, one of: {', '.join(kinds)}")
    readable = await store.list_entities(principal=principal, limit=None)
    change = new_page_item(
        title=item.title, summary=item.text, kind=kind, unit_id=unit_id, principal=principal, org=org_of(runtime),
        kinds=kinds, readable=readable,
    )
    return _Plan(title=f"New page: {item.title}", changes=[change], notes=tuple(alike_note(Directory(readable).like(kind, [item.title]))))


async def _plan_statement(runtime: Any, principal: Principal, item: ProposalItem, slot: str, record_id: str | None, origin: str | None) -> _Plan:
    """A fact, a rule or a gap: one line in the team's layer, on the team's page."""
    store, kind = _store_of(runtime), item.kind
    if item.to == PERSONAL:
        raise ValidationError(f"A {kind} belongs to a team. Use a note for the person's own layer")
    unit_id = _team(org_of(runtime), principal, item.to)
    text = plain_statement(item.text)
    if item.page:
        about = await store.get_entity(item.page, principal=principal)
        if about is None:
            raise NotFoundError(f"Page not found: {item.page}")
        if about.canonical_key != f"unit:{unit_id}" and f"[[{about.canonical_key}" not in text:
            text = f"{text} ([[{about.canonical_key}]])"
    if len(text) > STATEMENT_MAX:
        raise ValidationError(f"A {kind} is one statement of at most {STATEMENT_MAX} characters. Use a page for more")
    reasons = statement_reasons(text)
    if reasons:
        raise ValidationError("; ".join(reasons))
    saved = await _current_claim(runtime, principal, record_id) if record_id else None
    if saved is not None:
        payload = {"claim_id": saved.claim_id, "object_value": text, "evidence": origin, "rationale": (item.reason or "Proposed again")[:400]}
        change = ChangeItemInput(record_type="claim", op="claim_update", payload=payload)
        return _Plan(title=f"Update {kind}: {text[:60]}", changes=[change], unit_id=unit_id)
    unit_page = await store.get_entity_raw(f"unit:{unit_id}")
    if unit_page is None:
        raise ValidationError(f"The page for '{unit_id}' is missing")
    claim = ClaimCreateInput(
        subject_id=unit_page.entity_id,
        predicate={"fact": "observation", "rule": "convention", "gap": "knowledge_gap"}[kind],
        object_value=text,
        context_purpose=slot,
        scope_type="team",
        scope_id=unit_id,
        channel="directive" if kind == "rule" else "fact",
        epistemic_status={"fact": "approved_fact", "rule": "convention", "gap": "unverified_observation"}[kind],  # type: ignore[arg-type]
        provenance=Provenance(source_system="proposal", excerpt=origin, promoted_by=principal.user_id),
        wall_side=most_restrictive_wall(principal.wall_side, unit_page.wall_side),
        read_acl_groups=[f"unit:{unit_id}"],
        write_acl_groups=[f"unit:{unit_id}:stewards"],
    )
    change = ChangeItemInput(record_type="claim", op="claim_create", payload=claim.model_dump(mode="json"))
    return _Plan(title=f"New {kind}: {text[:60]}", changes=[change], unit_id=unit_id if kind != "gap" else None)


async def _plan_correction(runtime: Any, principal: Principal, item: ProposalItem, origin: str | None) -> _Plan:
    claim = await _store_of(runtime).get_claim(item.claim_id, principal=principal) if item.claim_id else None
    if claim is None:
        raise NotFoundError("claim_id must name a claim the person can read")
    if claim.scope_type not in _LAYER_SCOPES or claim.superseded_at is not None or claim.epistemic_status == "revoked":
        raise ValidationError("Only a current team, business-unit or firm claim can be corrected or retired")
    if not item.reason.strip():
        raise ValidationError(f"Give a reason to {item.kind} a claim")
    payload: dict[str, Any] = {"claim_id": claim.claim_id, "rationale": item.reason[:400]}
    if item.kind == "retire":
        payload["epistemic_status"] = "revoked"
    else:
        text = plain_statement(item.text)
        reasons = statement_reasons(text) if text else ["the corrected text is missing"]
        if reasons:
            raise ValidationError("; ".join(reasons))
        payload |= {"object_value": text, "evidence": origin}
    change = ChangeItemInput(record_type="claim", op="claim_update", payload=payload)
    verb = "Retire" if item.kind == "retire" else "Correct"
    return _Plan(title=f"{verb}: {str(claim.object_value)[:60]}", changes=[change], unit_id=claim.scope_id)


async def _plan_promotion(runtime: Any, principal: Principal, item: ProposalItem) -> _Plan:
    """A note or fact one layer up. The ladder, the checks and the count of teammates are the ones ``promote`` has."""
    from context_core.curation import promote_item

    if not item.text.strip():
        raise ValidationError("A promotion needs its text")
    planned: list[PlannedChange] = []
    channel = item.fields.get("channel") or "fact"
    if channel not in ("fact", "directive"):
        raise ValidationError("fields.channel must be fact or directive")
    token = planning.set(planned)
    try:
        result = await promote_item(
            runtime, principal, source_id=item.based_on, target_unit=item.to, channel=channel, statement=item.text or None,
            rationale=item.reason, source=SOURCE, suggestion_id=str(item.fields.get("suggestion_id") or "") or None,
        )
    finally:
        planning.reset(token)
    if not planned:
        raise ValidationError("; ".join(result.get("reasons") or ["this cannot be promoted"]))
    notes = ("A rule: assistants in that group will follow it",) if channel == "directive" else ()
    return _Plan(title=planned[0].title, changes=planned[0].items, unit_id=item.to, notes=notes, context=planned[0].context)


def _why(item: ProposalItem, origin: str | None) -> str:
    """The reason stored with the change: the assistant's words, then its evidence."""
    return "\n".join(p for p in (item.reason.strip(), origin or "") if p)


def _origin(item: ProposalItem, quote: Quote | None, *, show: bool = True) -> str | None:
    """Where an item comes from, saying whether anyone checked. The assistant's reason is not evidence.

    ``show`` is False when some who will read this could not open the page the quote is from."""
    parts = []
    if quote is not None:
        parts.append(f"{QUOTED}{quote.line()}" if show else "Checked against a page of the lake that not everyone who reads this can open")
    if item.evidence.strip():
        parts.append(f"{UNCHECKED}{item.evidence.strip()}")
    return "\n".join(parts) or None


async def _quoted(runtime: Any, principal: Principal, item: ProposalItem) -> Quote | None:
    if not item.quote.strip() and not item.quote_from.strip():
        return None
    return await find_quote(_store_of(runtime), principal, quote=item.quote, source=item.quote_from)


def _may_show(org: OrgDirectory | None, quote: Quote, cs: ChangeSet) -> bool:
    """Whether the words can be kept with the change. Refused altogether if members could not open their source."""
    change = cs.items[0]
    own = quote.source.claim_id if isinstance(quote.source, Claim) else quote.source.entity_id
    if own in ((change.before or {}).get("claim_id"), change.record_id):
        raise ValidationError("Quote something other than what this item changes")
    if change.owner_user_id is not None:
        return True
    rec = change.after or change.before or {}
    groups = change.read_acl_after or (rec.get("acl") or {}).get("read_acl_groups") or []
    if not quote.open_to(groups, change.wall_side_after or "public_side", org):
        raise ValidationError(f"Not everyone who would read this can open {quote.id}, so it cannot be quoted here")
    return quote.open_to_viewers(groups)


async def _check(runtime: Any, principal: Principal, item: ProposalItem, *, slot: str, record_id: str | None) -> tuple[_Plan, ChangeSet]:
    """Everything a real change would be checked for, without writing it."""
    reasons = _clean_reasons(item)
    if reasons:
        raise ValidationError("; ".join(reasons))
    quote = await _quoted(runtime, principal, item)

    async def planned(origin: str | None) -> tuple[_Plan, ChangeSet]:
        plan = await _plan(runtime, principal, item, slot=slot, record_id=record_id, origin=origin)
        plan.quote, plan.origin = quote, origin
        with _as_assistant(item, plan):
            return plan, await _versions(runtime).preview(
                title=plan.title, items=plan.changes, principal=principal, reason=_why(item, origin), source=SOURCE
            )

    plan, shown = await planned(_origin(item, quote))
    if quote is not None and not _may_show(org_of(runtime), quote, shown):
        plan, shown = await planned(_origin(item, quote, show=False))
    # Words can also come from the record an item shares, so check what would be saved and not only what was sent
    hidden = [r for t in (_texts(shown)[1], *_strings(plan.record)) for r in hidden_reasons(t)]
    if hidden:
        raise ValidationError("; ".join(dict.fromkeys(hidden)))
    return plan, shown


async def _with_text(runtime: Any, principal: Principal, item: ProposalItem) -> ProposalItem:
    """A promotion without words takes them from its source now, so that a later change there is not what gets saved."""
    if item.kind != "promote" or item.text.strip() or not item.based_on:
        return item
    store = _store_of(runtime)
    note = await store.get_memory(item.based_on, principal=principal)
    claim = None if note is not None else await store.get_claim(item.based_on, principal=principal)
    text = note.content if note is not None and note.user_id == principal.user_id else str(claim.object_value) if claim is not None else ""
    return item.model_copy(update={"text": plain_statement(text)[:TEXT_MAX]})


class _as_assistant:
    """A person agreeing to a fact is one note's worth of support, whoever else holds a similar one."""

    def __init__(self, item: ProposalItem, plan: _Plan) -> None:
        self._context = plan.context or PromotionContext(corroborators=0, source_memory_type="note" if item.kind == "fact" else None)

    def __enter__(self) -> None:
        self._token = promotion_context.set(self._context)

    def __exit__(self, *_: Any) -> None:
        promotion_context.reset(self._token)


def _slot(principal: Principal, skill: str, key: str) -> str:
    return PROPOSED_PURPOSE + _sha([principal.user_id, skill, key])[:16]


# ---------------------------------------------------------------------------
# Filing
# ---------------------------------------------------------------------------


async def file_proposal(
    runtime: Any, principal: Principal, *, title: str, items: list[ProposalItem], reason: str = "", skill: str = "", join: bool = False
) -> dict[str, Any]:
    """Check and keep what an assistant asks for. Nothing in the lake changes.

    ``join`` adds the items to a proposal from the same skill that is still waiting, so that many small calls make one list.
    """
    principal = decorated(runtime, principal)
    store = _proposals_of(runtime)
    _versions(runtime)
    if principal.viewer_only:
        raise ValidationError("Viewers have read-only access")
    if not runtime_allows_personal(runtime, principal):
        raise ValidationError("Proposals need a person to approve them, so they are off for shared and service sign-ins")
    title, skill = plain_statement(title)[:160], plain_statement(skill)[:80]
    if not title:
        raise ValidationError("Give the proposal a title")
    if not 1 <= len(items) <= MAX_ITEMS:
        raise ValidationError(f"A proposal holds 1 to {MAX_ITEMS} items")
    if len({i.key for i in items}) != len(items):
        raise ValidationError("Each item needs its own key")
    if any(hidden_reasons(t) or find_secrets(t) for t in (title, reason, skill)):
        raise ValidationError("The title, reason or skill holds a secret or hidden text")
    if content_reasons(skill, _as_words(skill)):  # stewards see which skill asked
        raise ValidationError("The skill's name touches a sensitive topic")

    rows = await store.list_proposals(principal.user_id)
    for row in rows:
        _reconcile(runtime, row)
    before = _last_by_key(rows, skill)
    kept: list[dict[str, Any]] = []
    answers: list[dict[str, Any]] = []
    replaced: list[tuple[dict[str, Any], dict[str, Any]]] = []
    targets: set[str] = set()
    for item in items:
        if item.kind not in KINDS and item.text:
            # A record keeps its fields, so its text must be one of them or the person would approve words that are not saved
            item = item.model_copy(update={"text": "", "fields": {"summary": item.text, **item.fields}})
        item = await _with_text(runtime, principal, item)
        data = item.model_dump()
        digest = _digest(data)
        row, was = before.get(item.key, (None, None))
        state = await _state_now(runtime, principal, was) if was is not None else None
        if was is not None and was["digest"] == digest:
            if state == "ready" and row is not None and _open(row):
                answers.append({"key": item.key, "status": "already_waiting", "proposal_id": row["proposal_id"],
                                "review_url": links.proposal_url(row["proposal_id"])})
                continue
            if state == "declined":
                answers.append({"key": item.key, "status": "declined_before", "reasons": ["the person already said no to exactly this"]})
                continue
            if state in ("saved", "waiting_for_steward"):
                answers.append({"key": item.key, "status": "unchanged"})
                continue
        if was is not None and was["status"] == "ready" and row is not None and row["status"] == "applying" and not _open(row):
            answers.append({"key": item.key, "status": "refused", "reasons": ["the person is approving an earlier version right now"]})
            continue
        entry = data | {"digest": digest, "status": "ready", "record_id": was.get("record_id") if was else None}
        if was is not None:
            entry["replaces_change_set"] = was.get("replaces_change_set")
        if was is not None and was["status"] == "submitted" and state != "saved":
            # Not in the lake yet, so what it became is not a record to update; its earlier wording is taken back
            entry["replaces_change_set"], entry["record_id"] = was["change_set_id"], was.get("updates")
        try:
            _, shown = await _check(runtime, principal, item, slot=_slot(principal, skill, item.key), record_id=entry["record_id"])
            target = shown.items[0].record_id if shown.items[0].before is not None else None
            if target is not None and target in targets:
                raise ValidationError("Another item in this proposal changes the same thing")
            if target is not None:
                targets.add(target)
        except (ContextLakeError, PermissionError) as exc:
            answers.append({"key": item.key, "status": "refused", "reasons": [getattr(exc, "message", str(exc))]})
            continue
        if was is not None and row is not None and was["status"] == "ready" and _open(row):
            replaced.append((row, was))
        kept.append(entry)
        answers.append({"key": item.key, "status": "ready"})

    if not kept:
        elsewhere = next((a["proposal_id"] for a in answers if a["status"] == "already_waiting"), None)
        return {"proposal_id": elsewhere, "status": "waiting_for_you" if elsewhere else "nothing_to_approve",
                "review_url": links.proposal_url(elsewhere) if elsewhere else None, "items": answers}
    onto = next((r for r in rows if join and _joinable(r, skill, principal, kept)), None)
    emptied = {r["proposal_id"] for r, _ in replaced if _would_empty(r, replaced)}
    if onto is None and sum(1 for r in rows if _open(r) and r["proposal_id"] not in emptied) >= MAX_WAITING:
        raise ValidationError(f"{MAX_WAITING} proposals are already waiting for this person. Ask them to decide those first: {links.inbox_url()}")

    for row in {id(r): r for r, _ in replaced}.values():
        for r, was in replaced:
            if r is row:
                was["status"] = "replaced"
                _forget(was)
        # An approval cut short goes back to waiting, for whatever the person still has to decide
        left = any(i["status"] == "ready" for i in row["body"]["items"])
        row["status"] = "waiting" if left else "replaced" if row["status"] == "waiting" else "decided"
        row["updated_at"] = format_utc(utc_now())
        if not await store.save_proposal(row):
            raise OptimisticConcurrencyError("The person is deciding an earlier version of this right now. Try again in a minute")
    for row in rows:
        if _expired(row):
            await _close(store, row, "expired")
    if onto is not None and onto["status"] == "waiting":
        taken = {i["key"] for i in kept}
        onto["body"]["items"] = [i for i in onto["body"]["items"] if i["key"] not in taken] + kept
        onto["updated_at"] = format_utc(utc_now())
        if not await store.save_proposal(onto):
            raise OptimisticConcurrencyError("The person is deciding this right now. Try again in a minute")
        return {"proposal_id": onto["proposal_id"], "status": "waiting_for_you", "review_url": links.proposal_url(onto["proposal_id"]),
                "expires_at": onto["expires_at"], "items": answers}

    now = utc_now()
    expires = format_utc(now + timedelta(days=KEEP_DAYS))
    row = {
        "proposal_id": f"prop-{uuid.uuid4().hex}",
        "user_id": principal.user_id,
        "status": "waiting",
        "rev": 1,
        "body": {"title": title, "reason": reason.strip()[:1000], "skill": skill, "wall_side": principal.wall_side.value, "items": kept},
        "created_at": format_utc(now),
        "updated_at": format_utc(now),
        "expires_at": expires,
    }
    await store.add_proposal(row)
    return {"proposal_id": row["proposal_id"], "status": "waiting_for_you", "review_url": links.proposal_url(row["proposal_id"]),
            "expires_at": expires, "items": answers}


def runtime_allows_personal(runtime: Any, principal: Principal) -> bool:
    policy = getattr(runtime, "policy", None) or runtime.registry.policy
    return bool(policy.is_memory_allowed(principal))


def _joinable(row: dict[str, Any], skill: str, principal: Principal, new: list[dict[str, Any]]) -> bool:
    body = row["body"]
    return (
        row["status"] == "waiting" and _open(row) and body["skill"] == skill and body["wall_side"] == principal.wall_side.value
        and len(body["items"]) + len(new) <= MAX_ITEMS
    )


def _would_empty(row: dict[str, Any], replaced: list[tuple[dict[str, Any], dict[str, Any]]]) -> bool:
    going = {id(i) for r, i in replaced if r is row}
    return all(id(i) in going or i["status"] != "ready" for i in row["body"]["items"])


def _last_by_key(rows: list[dict[str, Any]], skill: str) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    """The newest thing that happened to each key this skill has used (rows come newest first)."""
    out: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for row in rows:
        if row["body"]["skill"] != skill:
            continue
        for item in row["body"]["items"]:
            out.setdefault(item["key"], (row, item))
    return out


async def _close(store: Any, row: dict[str, Any], status: str) -> None:
    for item in row["body"]["items"]:
        if item["status"] == "ready":
            item["status"] = "declined" if status == "declined" else status
            _forget(item)
    row["status"], row["updated_at"] = status, format_utc(utc_now())
    await store.save_proposal(row)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


async def _state_now(runtime: Any, principal: Principal, item: dict[str, Any]) -> str:
    """An item's state, following the change it became: a steward may have decided it since."""
    if item["status"] != "submitted":
        return str(item["status"])
    cs = _versions(runtime).ledger.get_change_set(item["change_set_id"])
    if cs is None:
        return "failed"
    if cs.status == "proposed" and cs.approval == "auto":
        return "saved"  # written, and stopped before it was marked so
    return {"merged": "saved", "proposed": "waiting_for_steward", "rejected": "turned_down_by_steward"}.get(cs.status, "failed")


async def _load(runtime: Any, principal: Principal, proposal_id: str) -> dict[str, Any]:
    row = await _proposals_of(runtime).get_proposal(proposal_id, user_id=principal.user_id)
    # Someone who has moved to the public side no longer opens what they were sent on the private side
    if row is None or principal.viewer_only or not wall_allows(principal.wall_side, row["body"]["wall_side"]):
        raise NotFoundError("Proposal not found")
    _reconcile(runtime, row)
    return row


def _change_id(proposal_id: str, key: str) -> str:
    """The id of the change an item becomes, fixed in advance so that a restart cannot file it twice."""
    return f"cs-{_sha([proposal_id, key])[:20]}"


def _reconcile(runtime: Any, row: dict[str, Any]) -> None:
    """After a restart in the middle of an approval, an item may have been filed without being marked as such."""
    if row["status"] != "applying":
        return
    ledger = _versions(runtime).ledger
    for item in row["body"]["items"]:
        cs = ledger.get_change_set(_change_id(row["proposal_id"], item["key"])) if item["status"] == "ready" else None
        if cs is None:
            continue
        if cs.status == "proposed" and cs.approval == "auto":
            if not ledger.versions_for_change(cs.change_id):
                continue  # filed but never written: approving again files it afresh under the same id
        _filed(item, cs)
        _forget(item)
    if _cut_short(row) and not any(i["status"] == "ready" for i in row["body"]["items"]):
        row["status"] = "decided"  # everything was done but the last line


def _filed(entry: dict[str, Any], cs: ChangeSet) -> None:
    entry.update(status="submitted", change_set_id=cs.change_id, updates=entry["record_id"], record_id=_saved_as(cs))


def _who(org: OrgDirectory | None, groups: Iterable[str]) -> str:
    names = []
    for g in groups:
        uid = FIRM_UNIT_ID if g == FIRM_STEWARD_GROUP else g.removeprefix("unit:").removesuffix(":stewards")
        name = org.units[uid].name if org is not None and uid in org.units else "the firm" if uid == FIRM_UNIT_ID else uid
        names.append(name)
    return " or ".join(dict.fromkeys(names)) or "the firm"


def _yours_alone(cs: ChangeSet) -> bool:
    """A small fix by a steward's own assistant: their approval on the signed-in page is the steward's (ADR-021)."""
    return bool(cs.small_fixes) and cs.allow_self_approval and cs.min_approvals <= 1


def _next_step(org: OrgDirectory | None, cs: ChangeSet) -> str:
    if cs.approval == "auto" or _yours_alone(cs):
        return "Saved as soon as you approve"
    steward = f"a steward of {_who(org, cs.items[0].steward_groups)}" + ("" if cs.allow_self_approval else ", other than you")
    return f"Then waits for compliance and {steward}" if "group:compliance-oversight" in cs.approvers else f"Then waits for {steward}"


def _readers(org: OrgDirectory | None, cs: ChangeSet) -> str:
    item = cs.items[0]
    if item.owner_user_id is not None:
        return "Only you"
    rec = item.after or item.before or {}
    groups = item.read_acl_after or (rec.get("acl") or {}).get("read_acl_groups") or []
    names = [
        "everyone in the firm" if g == "firm-all" else org.units[uid].name if org is not None and (uid := g.removeprefix("unit:")) in org.units else g
        for g in groups
    ]
    side = "" if item.wall_side_after in (None, "public_side") else ", private side only"
    return ", ".join(names) + side


def _texts(cs: ChangeSet) -> tuple[str, str]:
    """The words before and after, for the kinds whose content is one text."""
    item = cs.items[0]
    field = {"claim": "object_value", "memory": "content", "entity": "description"}.get(item.record_type, "")
    after = item.after or {}
    now = "" if after.get("epistemic_status") == "revoked" else str(after.get(field) or "")
    return str((item.before or {}).get(field) or ""), now


async def _open_item(runtime: Any, principal: Principal, skill: str, item: dict[str, Any]) -> dict[str, Any]:
    """An item still to be decided, as the person will see it. Checked again: the lake may have changed since."""
    asked = ProposalItem(**{k: item[k] for k in ProposalItem.model_fields if k in item})
    out = {k: item[k] for k in ("key", "kind", "to", "title", "reason", "evidence", "fields")}
    try:
        plan, cs = await _check(runtime, principal, asked, slot=_slot(principal, skill, item["key"]), record_id=item["record_id"])
    except (ContextLakeError, PermissionError) as exc:
        return out | {"status": "refused", "text": item["text"], "reasons": [getattr(exc, "message", str(exc))]}
    before, after = _texts(cs)
    is_record = plan.record is not None
    return out | {
        "fields": plan.record if is_record else item["fields"],
        "status": "ready",
        "proof": {"quote": plan.quote.text, "id": plan.quote.id, "title": plan.quote.page.display_name, "page": plan.quote.page.canonical_key} if plan.quote else None,
        "label": plan.title,
        "text": "" if is_record else after,
        "before": before or None,
        "redline": redline_text(before, after) if before and not is_record else None,
        "is_record": is_record,
        "can_edit": item["kind"] != "retire",
        "readers": _readers(org_of(runtime), cs),
        "next_step": _next_step(org_of(runtime), cs),
        "personal": cs.items[0].owner_user_id is not None,
        "notes": [*(f"Small fix. {f}" for f in cs.small_fixes), *plan.notes],
        "base": cs.items[0].base_version,
    }


async def read_proposal(runtime: Any, principal: Principal, proposal_id: str) -> dict[str, Any]:
    """One proposal for the person it was made for, or their assistant."""
    principal = decorated(runtime, principal)
    row = await _load(runtime, principal, proposal_id)
    body, undecided = row["body"], _open(row)
    items = []
    for item in body["items"]:
        if item["status"] == "ready" and undecided:
            items.append(await _open_item(runtime, principal, body["skill"], item))
            continue
        state = await _state_now(runtime, principal, item)
        if state == "ready":
            state = "saving" if _saving(row) else "expired" if _expired(row) else state
        out = {"key": item["key"], "kind": item["kind"], "to": item["to"], "status": state,
               "label": item.get("label") or _label(item)}
        out |= {k: item[k] for k in ("change_set_id", "reasons", "edited") if item.get(k)}
        items.append(out)
    status = "waiting_for_you" if undecided else "saving" if _saving(row) else "expired" if _expired(row) else row["status"]
    out = {
        "proposal_id": row["proposal_id"], "title": body["title"], "reason": body["reason"], "skill": body["skill"],
        "status": status, "created_at": row["created_at"], "expires_at": row["expires_at"],
        "review_url": links.proposal_url(row["proposal_id"]), "items": items,
    }
    # Approving names this version, so nobody approves something other than what was on their screen
    out["version"] = _sha([row["rev"], [{k: i.get(k) for k in ("key", "status", "text", "title", "fields", "before", "base", "readers", "next_step", "reason", "evidence", "proof")} for i in items]])
    return out


async def list_waiting(runtime: Any, principal: Principal) -> list[dict[str, Any]]:
    """What is waiting for this person or still being saved, newest first, without the texts."""
    principal = decorated(runtime, principal)
    if principal.viewer_only:
        return []
    rows = await _proposals_of(runtime).list_proposals(principal.user_id)
    for row in rows:
        _reconcile(runtime, row)
    left = {r["proposal_id"]: sum(1 for i in r["body"]["items"] if i["status"] == "ready") for r in rows}
    return [
        {"proposal_id": r["proposal_id"], "status": "saving" if _saving(r) else "waiting_for_you", "title": r["body"]["title"], "skill": r["body"]["skill"], "created_at": r["created_at"],
         "expires_at": r["expires_at"], "item_count": left[r["proposal_id"]],
         "review_url": links.proposal_url(r["proposal_id"])}
        for r in rows
        if (_open(r) or _saving(r) and left[r["proposal_id"]]) and wall_allows(principal.wall_side, r["body"]["wall_side"])
    ]


_STATUS_WORDS = {
    "ready": "waiting for the user to approve",
    "waiting_for_you": "waiting for the user to approve",
    "saving": "approved by the user, still being saved",
    "decided": "decided by the user",
    "saved": "saved",
    "waiting_for_steward": "approved by the user, waiting for a steward",
    "turned_down_by_steward": "turned down by a steward",
    "declined": "declined by the user",
    "nothing_to_approve": "nothing to approve",
}


def status_words(status: str) -> str:
    return _STATUS_WORDS.get(status, status.replace("_", " "))


def as_markdown(proposal: dict[str, Any]) -> str:
    lines = [f"# {proposal['title']}", "", f"Status: **{status_words(proposal['status'])}**", ""]
    if proposal["status"] == "waiting_for_you":
        lines += [f"Only the user can approve this, signed in at {proposal['review_url']}", ""]
    for i in proposal["items"]:
        why = f" ({'; '.join(i['reasons'])})" if i.get("reasons") else ""
        lines.append(f"- {i['key']}: {status_words(i['status'])}{why}. {i.get('label') or _label(i)}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Deciding
# ---------------------------------------------------------------------------


async def withdraw(runtime: Any, principal: Principal, proposal_id: str, *, by_person: bool) -> dict[str, Any]:
    """Turn the whole proposal down (the person), or take it back (their assistant). Saying no needs no proof."""
    principal = decorated(runtime, principal)
    row = await _load(runtime, principal, proposal_id)
    _undecided(row)
    await _close(_proposals_of(runtime), row, "declined" if by_person else "withdrawn")
    return await read_proposal(runtime, principal, proposal_id)


async def approve(
    runtime: Any, principal: Principal, proposal_id: str, *, version: str, decisions: list[ItemDecision]
) -> dict[str, Any]:
    """The person's decision on every item. Call this only for someone signed in, never for an assistant's token."""
    principal = decorated(runtime, principal)
    store = _proposals_of(runtime)
    row = await _load(runtime, principal, proposal_id)
    _undecided(row)
    skill = row["body"]["skill"]
    shown = await read_proposal(runtime, principal, proposal_id)
    if shown["version"] != version:
        raise OptimisticConcurrencyError("Something here changed after you opened it. Look at it again before you approve")
    on_screen = {i["key"]: i for i in shown["items"] if i["status"] == "ready"}
    ready = set(on_screen)
    chosen = {d.key: d for d in decisions}
    if len(chosen) != len(decisions) or set(chosen) != ready:
        raise ValidationError("Decide every item once")

    # Check everything as it will be sent, edits included, before anything is written
    todo: list[tuple[dict[str, Any], ProposalItem, _Plan]] = []
    for entry in row["body"]["items"]:
        d = chosen.get(entry["key"])
        if entry["status"] != "ready":
            continue
        if d is None or not d.include:
            continue
        asked = ProposalItem(**{k: entry[k] for k in ProposalItem.model_fields if k in entry})
        edit = {k: v for k, v in (("title", d.title), ("text", d.text), ("fields", d.fields)) if v is not None and v != getattr(asked, k)}
        if "text" in edit and (asked.kind not in KINDS or asked.kind == "retire") or "fields" in edit and asked.kind in KINDS:
            raise ValidationError(f"{_label(entry)}: that part cannot be edited here")
        final = asked.model_copy(update=edit)
        try:
            if "fields" in edit and asked.add:  # they changed the whole record they were shown, so that is what is saved
                _, now = await _check(runtime, principal, asked, slot=_slot(principal, skill, entry["key"]), record_id=entry["record_id"])
                on_file = now.items[0].record_id if now.items[0].before is not None else None
                final = final.model_copy(update={"add": False, "page": on_file or ""})
            plan, change = await _check(runtime, principal, final, slot=_slot(principal, skill, entry["key"]), record_id=entry["record_id"])
        except ContextLakeError as exc:
            raise ValidationError(f"{_label(entry)}: {exc.message}") from None
        seen = on_screen[entry["key"]]
        if edit:
            entry["edited"] = True
        elif (seen["fields"] != plan.record) if plan.record is not None else (seen["text"] != _texts(change)[1]):
            raise OptimisticConcurrencyError("Something here changed after you opened it. Look at it again before you approve")
        todo.append((entry, final, plan))

    now = format_utc(utc_now())
    row["body"]["decided_by"], row["body"]["decided_at"] = principal.user_id, now
    row["status"], row["updated_at"] = "applying", now
    if not await store.save_proposal(row):
        raise OptimisticConcurrencyError("This proposal was decided or changed a moment ago. Look at it again")

    going = {id(e) for e, _, _ in todo}
    for entry in row["body"]["items"]:
        if entry["status"] == "ready" and id(entry) not in going:
            refused = entry["key"] not in ready
            entry["status"] = "failed" if refused else "declined"
            if why := next((i.get("reasons") for i in shown["items"] if refused and i["key"] == entry["key"]), None):
                entry["reasons"] = why
            _forget(entry)
            await _take_back(_versions(runtime), principal, _change_id(proposal_id, entry["key"]))
    for entry, final, plan in todo:
        await _submit(runtime, principal, proposal_id, skill, entry, final, plan)
        row["updated_at"] = format_utc(utc_now())
        if not await store.save_proposal(row):  # item by item, so a restart cannot repeat what was already sent
            raise OptimisticConcurrencyError("This proposal changed while it was being saved. Look at it again")
    row["status"] = "decided"
    await store.save_proposal(row)
    return await read_proposal(runtime, principal, proposal_id)


async def _submit(
    runtime: Any, principal: Principal, proposal_id: str, skill: str, entry: dict[str, Any], item: ProposalItem, plan: _Plan
) -> None:
    """File one approved item as a change of its own, so each one is decided, kept and undone separately.

    ``plan`` is the one that was compared with the screen. It is not worked out again, so nothing can slip in between."""
    from context_core.curation import mark_accepted, notifier

    versions = _versions(runtime)
    token = current_attribution.set(Attribution(source=SOURCE, agent_id=skill or None, run_id=proposal_id))
    cs = None
    try:
        await _take_back(versions, principal, entry.get("replaces_change_set"))
        with _as_assistant(item, plan):
            cs = await versions.propose(
                title=plan.title, items=plan.changes, principal=principal, reason=_why(item, plan.origin), source=SOURCE,
                agent_id=skill or None, run_id=proposal_id, change_id=_change_id(proposal_id, entry["key"]),
            )
        _filed(entry, cs)
        if cs.status == "proposed" and _yours_alone(cs):
            cs = await versions.approve(cs.change_id, principal)
            _filed(entry, cs)
        await mark_accepted(runtime, principal, str(item.fields.get("suggestion_id") or ""))
        if cs.status == "merged" and plan.unit_id is not None:
            await notifier(runtime)(cs, plan.unit_id, "promotion" if item.kind == "promote" else "proposal")
    except Exception as exc:  # noqa: BLE001 - one item that fails must not lose the others
        if entry["status"] != "submitted":
            logger.warning("Proposal %s: an item could not be saved (%s)", proposal_id, type(exc).__name__)
            message = exc.message if isinstance(exc, ContextLakeError) else "it could not be saved"
            entry.update(status="failed", reasons=[message])
    finally:
        current_attribution.reset(token)
    # Remembered by the words that were saved, which can differ from the ones typed: a fact about a page gains its link
    saved = _texts(cs)[1] if cs is not None and plan.record is None else ""
    entry.update(title=item.title, text=saved or item.text)
    _forget(entry)


def _saved_as(cs: ChangeSet) -> str | None:
    """How to find the record again: a page by its key, anything else by its history id."""
    item = cs.items[0]
    return (item.after or {}).get("canonical_key") if item.record_type == "entity" else item.record_id


async def _take_back(versions: Any, principal: Principal, change_id: str | None) -> None:
    """Withdraw the earlier wording if a steward has not decided it yet."""
    old = versions.ledger.get_change_set(change_id) if change_id else None
    if old is not None and old.status == "proposed" and old.author_id == principal.user_id:
        await versions.reject(old.change_id, principal, "")
