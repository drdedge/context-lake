"""Promotion ladder (WP3.4): memory -> team -> business unit -> firm, one step at a time, and
corrections that move knowledge back down (correct, retire, demote, personalise).

A promotion never writes directly. It builds one ``claim_create`` item at the target
scope and hands it to the change-set service, so the approval rules decide: the unit's
stewards review it, or (for assistant proposals that meet the auto-merge policy in
approval_rules.yaml) it merges at once and the stewards are notified.
"""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from context_core.change_service import ChangeSetService
from context_core.content_checks import content_reasons, plain_statement, statement_reasons
from context_core.exceptions import NotFoundError, ValidationError
from context_core.layer_service import _store_of, decorated, org_of, versions_of
from context_core.models import Claim, ClaimCreateInput, MemoryRecord, Principal, Provenance, WallSide
from context_core.org import FIRM_ALL_GROUP, FIRM_UNIT_ID, OrgDirectory
from context_core.policy import most_restrictive_wall
from context_core.versioning import PROPOSED_PURPOSE, ChangeItemInput, ChangeSet, PromotionContext, promotion_context

Outcome = Literal["auto_merged", "awaiting", "rejected"]
#: Called after an item merged automatically at a unit layer: notify(change_set, unit_id, kind).
Notify = Callable[[ChangeSet, str, str], Awaitable[None]]

PROMOTABLE_STATUSES = frozenset({"approved_fact", "convention"})


def memory_origin_ref(memory: MemoryRecord) -> str:
    return f"memory:{memory.memory_id}@{hashlib.sha256(memory.content.encode('utf-8')).hexdigest()}"


def _next_target_text(scope_type: str, scope_id: str) -> str:
    return f"{scope_type} '{scope_id}'" if scope_type != "firm" else "firm"


async def promote(
    *,
    store: Any,
    versions: ChangeSetService,
    org: OrgDirectory | None,
    principal: Principal,
    source_kind: Literal["memory", "claim"],
    source_id: str,
    target_scope_type: str,
    target_scope_id: str,
    channel: Literal["fact", "directive"],
    predicate: str | None,
    statement: str | None,
    rationale: str,
    evidence_uri: str | None = None,
    source: str = "api",
    suggestion_id: str | None = None,
    corroborators: int = 0,
    notify: Notify | None = None,
) -> PromotionResult:
    """Validate the ladder rules and open a change set.

    Raises ValidationError (422) on a ladder breach. Text that fails the secret scan or the
    sensitive-topic check is rejected before any change set exists (outcome ``rejected``).
    ``corroborators`` must be computed server-side (see ``curation.count_corroborators``).
    """
    if org is None:
        raise ValidationError("Promotions need an organisation directory (ECL_ORG_CONFIG)")
    if not (rationale or "").strip():
        raise ValidationError("A rationale is required")
    if target_scope_type not in ("team", "bu", "firm"):
        raise ValidationError("Promotion target scope_type must be team, bu or firm")
    if target_scope_type == "firm":
        target_scope_id = FIRM_UNIT_ID
    unit = org.units.get(target_scope_id)
    if unit is None or unit.kind != target_scope_type:
        raise ValidationError(f"Unknown {target_scope_type} unit '{target_scope_id}'")

    source_memory_type: str | None = None
    if source_kind == "memory":
        memory = await store.get_memory(source_id, principal=principal)
        if memory is None or memory.user_id != principal.user_id:
            raise NotFoundError("Source memory not found")
        if memory.memory_type == "user":
            raise ValidationError("Memories of type 'user' (personal role or preferences) cannot be promoted")
        # one step: memory -> one of the caller's own teams
        own_teams = [u for u in principal.unit_ids if u in org.units and org.units[u].kind == "team"]
        if target_scope_type != "team" or target_scope_id not in own_teams:
            allowed = ", ".join(own_teams) or "none (you are not on a team)"
            raise ValidationError(f"A memory can only be promoted to one of your own teams; allowed targets: {allowed}")
        default_text = memory.content
        source_memory_type = memory.memory_type
        origin_ref = memory_origin_ref(memory)
        origin_scope = f"user:{principal.user_id}"
        source_wall: Any = principal.wall_side
    else:
        src = await store.get_claim(source_id, principal=principal)
        if src is None:
            raise NotFoundError("Source claim not found")
        if src.scope_type not in ("team", "bu"):
            raise ValidationError("Only team or business-unit claims can be promoted to a wider layer")
        if src.epistemic_status not in PROMOTABLE_STATUSES:
            raise ValidationError("Only approved_fact or convention claims can be promoted")
        if src.scope_type == "team":
            next_type, next_id = "bu", (org.units[src.scope_id].parent if src.scope_id in org.units else None)
        else:
            next_type, next_id = "firm", FIRM_UNIT_ID
        if src.scope_id not in principal.steward_unit_ids:
            raise ValidationError(f"Only a steward of {src.scope_type} '{src.scope_id}' can promote its claims")
        if target_scope_type != next_type or target_scope_id != next_id:
            raise ValidationError(f"Promote one step at a time; the next allowed target is {_next_target_text(next_type, str(next_id))}")
        default_text = str(src.object_value)
        origin_ref = f"claim:{src.claim_id}"
        origin_scope = f"{src.scope_type}:{src.scope_id}"
        source_wall = src.acl.wall_side

    text = plain_statement(statement) or plain_statement(default_text)
    reasons = statement_reasons(text) + content_reasons(text) + [f"rationale: {r}" for r in content_reasons(rationale)]
    if reasons:
        return PromotionResult(outcome="rejected", reasons=reasons)

    subject_key = f"unit:{target_scope_id}"
    ent = await store.get_entity_raw(subject_key)
    if ent is None:
        raise ValidationError(f"Target unit entity '{subject_key}' is missing")

    directive = channel == "directive"
    payload = ClaimCreateInput(
        subject_id=ent.entity_id,
        predicate=(predicate or "").strip() or ("convention" if directive else "observation"),
        object_value=text,
        # each statement has a history of its own; two facts about one team are not two versions of one fact
        context_purpose="general" if (predicate or "").strip() else PROPOSED_PURPOSE + hashlib.sha256(text.casefold().encode()).hexdigest()[:16],
        scope_type=target_scope_type,  # type: ignore[arg-type]
        scope_id=target_scope_id,
        channel=channel,
        epistemic_status="convention" if directive else "approved_fact",
        is_mandatory=False,
        provenance=Provenance(
            source_system="promotion",
            evidence_uri=evidence_uri,
            excerpt=rationale.strip()[:400],
            origin_ref=origin_ref,
            origin_scope=origin_scope,
            promoted_by=principal.user_id,
            suggestion_id=suggestion_id,
        ),
        wall_side=most_restrictive_wall(source_wall, ent.wall_side),
        read_acl_groups=[FIRM_ALL_GROUP] if target_scope_type == "firm" else [f"unit:{target_scope_id}"],
        write_acl_groups=[f"unit:{target_scope_id}:stewards"],
    )
    item = ChangeItemInput(record_type="claim", op="claim_create", payload=payload.model_dump(mode="json"))
    token = promotion_context.set(PromotionContext(corroborators=max(0, int(corroborators)), source_memory_type=source_memory_type))
    try:
        cs = await versions.propose(
            title=f"Promote to {target_scope_type} {unit.name}: {text[:60]}",
            items=[item],
            principal=principal,
            reason=rationale.strip(),
            source=source,
        )
    finally:
        promotion_context.reset(token)
    return await _result(cs, target_scope_id, "promotion", notify)


def approvers_of(cs: ChangeSet) -> list[str]:
    return sorted({g for it in cs.items for g in it.steward_groups})


@dataclass
class PromotionResult:
    """What happened to a promotion or correction (the MCP/REST ``outcome`` shape)."""

    outcome: Outcome
    change_set: ChangeSet | None = None
    reasons: list[str] = field(default_factory=list)
    related: list[ChangeSet] = field(default_factory=list)

    @property
    def change_set_id(self) -> str | None:
        return self.change_set.change_id if self.change_set is not None else None

    @property
    def approvers(self) -> list[str]:
        sets = [cs for cs in (self.change_set, *self.related) if cs is not None and cs.status == "proposed"]
        return sorted({g for cs in sets for g in approvers_of(cs)})

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"outcome": self.outcome}
        if self.change_set is not None:
            out["change_set_id"] = self.change_set.change_id
            out["status"] = self.change_set.status
            out["approvers"] = self.approvers if self.outcome == "awaiting" else []
            out["rule_ids"] = list(self.change_set.rule_ids)
        if self.related:
            out["related_change_set_ids"] = [cs.change_id for cs in self.related]
        if self.reasons:
            out["reasons"] = list(self.reasons)
        return out


async def _result(cs: ChangeSet, unit_id: str, kind: str, notify: Notify | None, related: list[ChangeSet] | None = None) -> PromotionResult:
    sets = [cs, *(related or [])]
    merged = all(c.status == "merged" for c in sets)
    if notify is not None and cs.status == "merged" and any(i.record_type == "claim" for i in cs.items):
        await notify(cs, unit_id, kind)
    return PromotionResult(outcome="auto_merged" if merged else "awaiting", change_set=cs, related=list(related or []))


# ---------------------------------------------------------------------------
# Corrections: correct, retire, demote, personalise
# ---------------------------------------------------------------------------

CorrectionAction = Literal["correct", "retire", "demote", "personalise"]
CORRECTION_ACTIONS = ("correct", "retire", "demote", "personalise")


def _retire_item(claim: Claim, rationale: str) -> ChangeItemInput:
    return ChangeItemInput(
        record_type="claim",
        op="claim_update",
        payload={"claim_id": claim.claim_id, "epistemic_status": "revoked", "rationale": rationale[:400]},
    )


def _lower_target(org: OrgDirectory, claim: Claim, target_unit: str | None) -> str | None:
    """Validate one step down: firm -> a BU, BU -> one of its teams, team -> personal (None)."""
    if claim.scope_type == "team":
        if target_unit not in (None, "", "personal", "user"):
            raise ValidationError("A team claim can only be demoted to personal memory (leave target_unit empty)")
        return None
    if not target_unit:
        raise ValidationError("target_unit is required to demote a business-unit or firm claim")
    unit = org.units.get(target_unit)
    if claim.scope_type == "firm":
        if unit is None or unit.kind != "bu":
            raise ValidationError("A firm claim can only be demoted to a business unit")
    elif claim.scope_type == "bu":
        if unit is None or unit.kind != "team" or unit.parent != claim.scope_id:
            raise ValidationError(f"A business-unit claim can only be demoted to one of its teams ('{claim.scope_id}')")
    return target_unit


async def propose_correction(
    runtime: Any,
    principal: Principal,
    claim_id: str,
    action: str,
    new_statement: str | None = None,
    target_unit: str | None = None,
    rationale: str = "",
    source: str = "api",
    *,
    suggestion_id: str | None = None,
    notify: Notify | None = None,
) -> PromotionResult:
    """Open the change set(s) for a correction of a team, BU or firm claim.

    - correct: replace the claim's text (secret and sensitive-topic checks apply).
    - retire: revoke the claim.
    - demote: create it one layer down (firm -> BU, BU -> team; team -> the proposer's personal
      memory) and retire it at its current layer.
    - personalise: copy it into the proposer's personal memory and retire it at its layer.

    Demote and personalise open two change sets (the new copy, routed to the lower layer's
    stewards or merged at once for personal memory, and the retirement, routed to the current
    layer's stewards); the outcome is ``auto_merged`` only when both merged.
    """
    if action not in CORRECTION_ACTIONS:
        raise ValidationError(f"action must be one of {', '.join(CORRECTION_ACTIONS)}")
    if not (rationale or "").strip():
        raise ValidationError("A rationale is required")
    principal = decorated(runtime, principal)
    store = _store_of(runtime)
    versions = versions_of(runtime)
    org = org_of(runtime)
    if versions is None:
        raise ValidationError("Version control is not enabled for this runtime")
    claim = await store.get_claim(claim_id, principal=principal)
    if claim is None:
        raise NotFoundError("Claim not found")
    if claim.scope_type not in ("team", "bu", "firm"):
        raise ValidationError("Only team, business-unit or firm claims can be corrected here")
    if claim.superseded_at is not None or claim.epistemic_status == "revoked":
        raise ValidationError("This claim is no longer current")
    reason = rationale.strip()
    unit_id = claim.scope_id

    if action == "correct":
        text = plain_statement(new_statement)
        if not text:
            raise ValidationError("new_statement is required to correct a claim")
        reasons = statement_reasons(text) + content_reasons(text) + [f"rationale: {r}" for r in content_reasons(reason)]
        if reasons:
            return PromotionResult(outcome="rejected", reasons=reasons)
        item = ChangeItemInput(
            record_type="claim",
            op="claim_update",
            payload={"claim_id": claim.claim_id, "object_value": text, "rationale": reason[:400]},
        )
        cs = await versions.propose(
            title=f"Correct {claim.scope_type} claim: {text[:60]}", items=[item], principal=principal, reason=reason, source=source
        )
        return await _result(cs, unit_id, "correction", notify)

    if action == "retire":
        cs = await versions.propose(
            title=f"Retire {claim.scope_type} claim: {str(claim.object_value)[:60]}",
            items=[_retire_item(claim, reason)], principal=principal, reason=reason, source=source,
        )
        return await _result(cs, unit_id, "correction", notify)

    # demote / personalise: first the lower copy, then the retirement
    if org is None:
        raise ValidationError("Corrections between layers need an organisation directory (ECL_ORG_CONFIG)")
    lower = None if action == "personalise" else _lower_target(org, claim, target_unit)
    text = str(claim.object_value)
    if lower is None:
        mem_item = ChangeItemInput(
            record_type="memory",
            op="upsert",
            payload={
                "scope_type": "user",
                "key": f"personalised/{claim.claim_id[:16]}",
                "content": text,
                "memory_type": "feedback",
                "description": f"Moved from {claim.scope_type} '{claim.scope_id}' ({claim.claim_id})",
                "origin": "mcp" if source == "harness" else "lake-ui",
            },
        )
        copy_cs = await versions.propose(
            title=f"Keep as personal memory: {text[:60]}", items=[mem_item], principal=principal, reason=reason, source=source
        )
    else:
        ent = await store.get_entity_raw(f"unit:{lower}")
        if ent is None:
            raise ValidationError(f"Target unit entity 'unit:{lower}' is missing")
        payload = ClaimCreateInput(
            subject_id=ent.entity_id,
            predicate=claim.predicate,
            object_value=text,
            context_purpose=claim.context_purpose,
            scope_type=org.units[lower].kind,  # type: ignore[arg-type]
            scope_id=lower,
            channel=claim.channel,
            epistemic_status=claim.epistemic_status if claim.epistemic_status in PROMOTABLE_STATUSES else "convention",
            is_mandatory=False,
            provenance=Provenance(
                source_system="correction",
                excerpt=reason[:400],
                origin_ref=f"claim:{claim.claim_id}",
                origin_scope=f"{claim.scope_type}:{claim.scope_id}",
                promoted_by=principal.user_id,
                suggestion_id=suggestion_id,
            ),
            wall_side=most_restrictive_wall(claim.acl.wall_side, ent.wall_side),
            read_acl_groups=[f"unit:{lower}"],
            write_acl_groups=[f"unit:{lower}:stewards"],
        )
        copy_cs = await versions.propose(
            title=f"Demote to {org.units[lower].kind} {org.units[lower].name}: {text[:60]}",
            items=[ChangeItemInput(record_type="claim", op="claim_create", payload=payload.model_dump(mode="json"))],
            principal=principal, reason=reason, source=source,
        )
    retire_cs = await versions.propose(
        title=f"Retire after {action}: {text[:60]}", items=[_retire_item(claim, reason)], principal=principal, reason=reason, source=source,
    )
    if notify is not None and lower is not None and copy_cs.status == "merged":
        await notify(copy_cs, lower, "correction")
    return await _result(retire_cs, unit_id, "correction", notify, related=[copy_cs])
