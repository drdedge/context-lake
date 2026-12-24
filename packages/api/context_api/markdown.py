"""Markdown renderings of entities and claims for `Accept: text/markdown`."""

from __future__ import annotations

from typing import Any

from context_core.models import Claim


def render_entity_detail_markdown(detail: dict[str, Any]) -> str:
    """Render an authorized entity detail payload as clean Markdown for `Accept: text/markdown`."""
    ent = detail["entity"]
    lines = [
        f"# {ent['display_name']} (`{ent['canonical_key']}`)",
        "",
        f"- **Type:** `{ent['entity_type']}` | **Wall:** `{ent['wall_side']}` | **Status:** `{ent['status']}`",
        f"- **Receipt:** `{detail.get('receipt_id', '')}`",
    ]
    if ent.get("description"):
        lines.extend(["", ent["description"]])
    if detail.get("facts"):
        lines.extend(["", "## Facts"])
        for c in detail["facts"]:
            ev = (
                f" — *{c.get('evidence_redaction_label')}*"
                if c.get("evidence_redacted")
                else f" — `{c['provenance']['source_system']}`"
            )
            lines.append(
                f"- `{c['claim_id']}` **{c['predicate']}** ({c['context_purpose']}, {c['epistemic_status']}): `{c['object_value']}`{ev}"
            )
    if detail.get("directives"):
        lines.extend(["", "## Directives"])
        for c in detail["directives"]:
            lines.append(
                f"- `{c['claim_id']}` **{c['predicate']}** ({c['scope_type']}): {c['object_value']}"
            )
    if detail.get("conflicts"):
        lines.extend(["", "## Open Conflicts"])
        for cf in detail["conflicts"]:
            lines.append(
                f"- `{cf['conflict_set_id']}` `{cf['predicate']}` ({len(cf.get('claim_ids', []))} competing claims)"
            )
    return "\n".join(lines) + "\n"


def render_claim_markdown(claim: Claim) -> str:
    ev = (
        f"Restricted ({claim.evidence_redaction_label})"
        if claim.evidence_redacted
        else (claim.provenance.evidence_uri or claim.provenance.source_system)
    )
    return (
        f"# Claim `{claim.claim_id}`\n\n"
        f"- **Subject:** `{claim.subject_id}`\n"
        f"- **Predicate:** `{claim.predicate}` (`{claim.context_purpose}`)\n"
        f"- **Value:** `{claim.object_value}`\n"
        f"- **Status:** `{claim.epistemic_status}` (`{claim.channel}`)\n"
        f"- **Evidence:** {ev}\n"
    )
