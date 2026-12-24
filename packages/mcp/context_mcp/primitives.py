"""Caller-bound building blocks behind the MCP tools: layered briefing, personal memory and gap reports."""

from __future__ import annotations

import uuid
from typing import Any

from context_core.compression import utc_now
from context_core.exceptions import (
    AuthenticationError,
    NotFoundError,
    SurfacePolicyError,
    ValidationError,
)
from context_core.layer_service import (
    decorated,
    effective_directives,
    org_of,
)
from context_core.layers import layer_summary, render_layers_markdown
from context_core.models import (
    Claim,
    ClaimCreateInput,
    ClaimFacets,
    MemoryUpsertInput,
    Principal,
    WallSide,
)
from context_core.org import FIRM_UNIT_ID
from context_core.policy import most_restrictive_wall

from context_mcp.runtime import LakeRuntime, make_receipt
from context_mcp.security import sanitize_uri_secrets, validate_safe_uri

VALID_GAP_KINDS = frozenset({"gap", "stale", "wrong", "observation", "contradiction"})


def _dump_claim(claim: Claim) -> dict[str, Any]:
    data = claim.model_dump(mode="json")
    if claim.provenance.evidence_uri:
        data["provenance"]["evidence_uri"] = sanitize_uri_secrets(claim.provenance.evidence_uri)
    return data


async def tool_flag_knowledge_gap(
    runtime: LakeRuntime,
    principal: Principal,
    *,
    subject_key_or_topic: str,
    kind: str = "gap",
    description: str,
    severity: str = "medium",
    suggested_source: str | None = None,
) -> dict[str, Any]:
    """Record a quarantined unverified_observation for a missing mapping, stale source, or wrong value."""
    norm_kind = (kind or "gap").strip().lower()
    if norm_kind not in VALID_GAP_KINDS:
        raise ValidationError(f"Invalid kind '{kind}'; expected one of {sorted(VALID_GAP_KINDS)}")

    safe_source = validate_safe_uri(suggested_source, field_name="suggested_source")

    # Route to the narrowest team unit when the caller belongs to one (WP3.10)
    principal = decorated(runtime, principal)
    unit_target = None
    gap_scope_type, gap_scope_id = "firm", "firm"
    unit_id = _narrowest_team_unit(runtime, principal)
    if unit_id is not None:
        unit_target = await runtime.store.get_entity(f"unit:{unit_id}", principal=principal)
        if unit_target is not None:
            gap_scope_type, gap_scope_id = "team", unit_id

    # The team's page, else the page named, else the firm's: never an unrelated one, whose readers would then read this.
    # The firm's is not for people beyond the public side, because their whole side would learn what they are missing.
    target = unit_target or await runtime.store.get_entity(subject_key_or_topic, principal=principal)
    if target is None and principal.wall_side is WallSide.public_side:
        target = await runtime.store.get_entity(f"unit:{FIRM_UNIT_ID}", principal=principal)
    if target is None:
        raise NotFoundError("Name a page you can read, or ask to be added to a team: there is nowhere to put this gap")

    payload = ClaimCreateInput(
        subject_id=target.entity_id,
        subject_canonical_key=target.canonical_key,
        predicate=f"knowledge_{norm_kind}",
        object_value=f"[{severity.upper()}] {subject_key_or_topic}: {description}",
        context_purpose=f"knowledge_factory:{uuid.uuid4().hex[:12]}",  # each is its own; two do not disagree
        scope_type=gap_scope_type,
        scope_id=gap_scope_id,
        channel="fact",
        epistemic_status="unverified_observation",
        kind=norm_kind,
        is_mandatory=False,
        facets=ClaimFacets(
            domain_nature="non_financial",
            modality="qualitative",
            epistemic_temporal="actual",
            periodicity="point_in_time",
            ingestion_channel="agent_extracted",
        ),
        source_system="agent:flag_knowledge_gap",
        evidence_uri=safe_source,
        excerpt=description[:400],
        # On the writer's own side: what a deal team is missing would tell the public side that there is a deal
        wall_side=most_restrictive_wall(principal.wall_side, target.wall_side),
        read_acl_groups=list(target.read_acl_groups),
        write_acl_groups=list(target.write_acl_groups),
        force_supersede=False,
    )
    res = await runtime.store.write_claim(payload, principal=principal)
    epochs = await runtime.store.get_epochs()
    receipt = make_receipt(
        principal=principal,
        data_epoch=res.data_epoch,
        policy_epoch=epochs.policy_epoch,
        tool_or_endpoint="mcp.flag_knowledge_gap",
        claim_ids=[res.claim.claim_id],
    )
    await runtime.store.record_receipt(receipt)
    return {
        "quarantined": True,
        "kind": norm_kind,
        "severity": severity,
        "claim": _dump_claim(res.claim),
        "conflict_detected": res.conflict_detected,
        "conflict_set_id": res.conflict_set_id,
        "data_epoch": res.data_epoch,
        "policy_epoch": epochs.policy_epoch,
        "receipt_id": receipt.receipt_id,
    }


async def tool_memory_upsert(
    runtime: LakeRuntime,
    principal: Principal,
    *,
    key: str,
    content: str,
    scope_type: str = "user",
    skill_id: str | None = None,
    tags: list[str] | None = None,
    linked_entity_ids: list[str] | None = None,
    linked_topic_ids: list[str] | None = None,
    memory_type: str = "note",
    description: str = "",
    external_key: str | None = None,
) -> dict[str, Any]:
    """Write or update caller's personal memory; strictly blocked on shared/service surfaces."""
    if not runtime.policy.is_memory_allowed(principal):
        raise SurfacePolicyError(
            "Personal memory is disabled on shared channels or service identities",
            code="surface_policy_blocked",
            status_code=403,
        )
    if scope_type not in ("user", "user_x_skill", "run"):
        raise ValidationError(f"Unsupported personal memory scope_type: {scope_type}")

    record = await runtime.store.upsert_memory(
        MemoryUpsertInput(
            scope_type=scope_type,  # type: ignore[arg-type]
            skill_id=skill_id,
            key=key,
            content=content,
            tags=list(tags or []),
            linked_entity_ids=list(linked_entity_ids or []),
            linked_topic_ids=list(linked_topic_ids or []),
            memory_type=memory_type,  # type: ignore[arg-type]
            description=description,
            origin="mcp",
            external_key=external_key,
        ),
        principal=principal,
    )
    epochs = await runtime.store.get_epochs()
    receipt = make_receipt(
        principal=principal,
        data_epoch=epochs.data_epoch,
        policy_epoch=epochs.policy_epoch,
        tool_or_endpoint="mcp.memory_upsert",
        memory_ids=[record.memory_id],
    )
    await runtime.store.record_receipt(receipt)
    return {
        "memory": record.model_dump(mode="json"),
        "data_epoch": epochs.data_epoch,
        "policy_epoch": epochs.policy_epoch,
        "receipt_id": receipt.receipt_id,
    }


async def read_memory_me_resource(runtime: LakeRuntime, principal: Principal) -> dict[str, Any]:
    """Read FastMCP resource `context://memory/me` respecting OBO + direct channel gating."""
    if principal.revoked or await runtime.store.is_principal_revoked(principal.user_id):
        raise AuthenticationError("Principal has been revoked")

    if not runtime.policy.is_memory_allowed(principal):
        reason = (
            "Personal context disabled in shared channel"
            if principal.channel_mode == "shared"
            else "Personal context disabled for service identity"
        )
        return {
            "memory_enabled": False,
            "disabled_reason": reason,
            "notes": [],
            "watchlist": None,
            "alerts": [],
        }

    notes = await runtime.store.list_memories(principal=principal)
    watchlist = await runtime.store.get_watchlist(principal=principal)
    return {
        "memory_enabled": True,
        "disabled_reason": None,
        "notes": [n.model_dump(mode="json") for n in notes],
        "watchlist": watchlist.model_dump(mode="json"),
        "alerts": [a.model_dump(mode="json") for a in watchlist.alerts],
    }


def _narrowest_team_unit(runtime: LakeRuntime, principal: Principal) -> str | None:
    org = org_of(runtime)
    for uid in principal.unit_ids:
        if uid == "firm":
            continue
        if org is None or (uid in org.units and org.units[uid].kind == "team"):
            return uid
    return None


async def tool_get_layer_context(
    runtime: LakeRuntime, principal: Principal, *, task: str | None = None
) -> dict[str, Any]:
    """CLAUDE.md-style layered directives for the caller, plus the caller's unit chain."""
    principal = decorated(runtime, principal)
    org = org_of(runtime)
    directives = await effective_directives(runtime, principal)
    markdown, etag = render_layers_markdown(principal, directives, org, generated_at=utc_now())
    return {"markdown": markdown, "etag": etag, "units": layer_summary(principal, directives, org)["units"], "task": task}
