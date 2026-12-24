"""Pure renderer for the layered directive file (CLAUDE.md / AGENTS.md fragment)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from context_core.models import Claim, Principal
from context_core.org import FIRM_UNIT_ID, OrgDirectory

# Epistemic statuses allowed to render per layer. Anything else (unverified, candidate,
# disputed, revoked) never reaches an always-loaded instruction file.
UNIT_STATUSES = frozenset({"convention", "approved_fact"})
USER_STATUSES = frozenset({"personal_preference", "convention"})
_UNIT_SCOPES = ("firm", "bu", "team")

RULE_LINE = "Lower sections override higher ones, except [MANDATORY] lines, which always apply."
#: Said wherever people and assistants read the lake. Nothing in it is marked as cleared to leave the firm.
INTERNAL_ONLY = "Internal only: nothing in the lake is cleared for use outside the firm."


_MANDATORY_TAG = re.compile(r"\[\s*mandatory\s*\]", re.IGNORECASE)
_LEADING_MARKUP = re.compile(r"^(?:[#>]+\s*|-{3,}\s*|`{3,}\s*)+")


def _text(claim: Claim) -> str:
    """Claim text as one inert line: only the renderer marks [MANDATORY] lines or adds headings."""
    text = " ".join(str(claim.object_value).split())
    text = " ".join(_MANDATORY_TAG.sub(" ", text).split())
    return _LEADING_MARKUP.sub("", text).strip() or "(empty)"


def _short_id(claim: Claim) -> str:
    return claim.claim_id[:12]


def _eligible(claim: Claim, principal: Principal) -> bool:
    if claim.channel != "directive" or claim.epistemic_status == "revoked":
        return False
    if claim.scope_type in _UNIT_SCOPES:
        if claim.epistemic_status not in UNIT_STATUSES:
            return False
        if claim.scope_type == "firm":
            return claim.scope_id == FIRM_UNIT_ID
        return claim.scope_id in principal.unit_ids
    if claim.scope_type == "user":
        return claim.epistemic_status in USER_STATUSES and claim.scope_id == principal.user_id
    return False


def _sections(
    principal: Principal, directives: Iterable[Claim], org: OrgDirectory | None
) -> list[dict[str, Any]]:
    """Ordered sections widest to narrowest, each with sorted eligible directives."""
    claims = [c for c in directives if _eligible(c, principal)]
    by_scope: dict[tuple[str, str], list[Claim]] = {}
    for c in claims:
        by_scope.setdefault((c.scope_type, c.scope_id), []).append(c)

    def name_of(scope_type: str, scope_id: str) -> str:
        if org is not None and scope_id in org.units:
            return org.units[scope_id].name
        return "Firm" if scope_type == "firm" else scope_id

    order: list[tuple[str, str]] = [("firm", FIRM_UNIT_ID)]
    units_wide_to_narrow = list(principal.unit_ids)  # kinds are emitted widest first; order within a kind is chain order
    for kind in ("bu", "team"):
        for uid in units_wide_to_narrow:
            if org is not None:
                unit = org.units.get(uid)
                if unit is None or unit.kind != kind:
                    continue
            else:
                # without an org directory fall back to claim scope types
                if not any(k == (kind, uid) for k in by_scope):
                    continue
            order.append((kind, uid))
    order.append(("user", principal.user_id))

    sections: list[dict[str, Any]] = []
    for scope_type, scope_id in order:
        items = by_scope.get((scope_type, scope_id), [])
        items = sorted(items, key=lambda c: (0 if c.is_mandatory else 1, c.claim_id))
        sections.append(
            {
                "scope_type": scope_type,
                "scope_id": scope_id,
                "name": "Personal" if scope_type == "user" else name_of(scope_type, scope_id),
                "claims": items,
            }
        )
    return sections


def _heading(section: dict[str, Any]) -> str:
    st = section["scope_type"]
    if st == "firm":
        return f"# Firm ({section['name']})" if section["name"] != "Firm" else "# Firm"
    if st == "user":
        return "# Personal"
    return f"# {section['name']} ({'BU' if st == 'bu' else 'Team'})"


def _bullet(claim: Claim) -> str:
    tag = "[MANDATORY] " if claim.is_mandatory else ""
    return f"- {tag}{_text(claim)} ({_short_id(claim)})"


def render_layers_markdown(
    principal: Principal,
    directives: Iterable[Claim],
    org: OrgDirectory | None,
    *,
    generated_at: datetime,
    char_budget: int = 6000,
) -> tuple[str, str]:
    """Return ``(markdown, etag)``. The etag excludes the header line, so it is
    stable for identical content regardless of ``generated_at``."""
    sections = _sections(principal, directives, org)

    used = 0
    omitted = 0
    exhausted = False
    rendered: list[tuple[dict[str, Any], list[str]]] = []
    for section in sections:
        lines: list[str] = []
        heading_cost = len(_heading(section)) + 1
        for claim in section["claims"]:
            line = _bullet(claim)
            cost = len(line) + 1 + (heading_cost if not lines else 0)
            if claim.is_mandatory:
                include = True
            elif exhausted:
                include = False
            elif used + cost > char_budget:
                exhausted = True
                include = False
            else:
                include = True
            if include:
                used += cost
                lines.append(line)
            else:
                omitted += 1
        if lines:
            rendered.append((section, lines))

    body: list[str] = [INTERNAL_ONLY, RULE_LINE, ""]
    for section, lines in rendered:
        body.append(_heading(section))
        body.extend(lines)
        body.append("")
    if omitted:
        body.append(f"{omitted} more directives not shown; find them with search or in the web app")
        body.append("")
    body_text = "\n".join(body).rstrip("\n") + "\n"
    etag = hashlib.sha256(body_text.encode("utf-8")).hexdigest()
    stamp = generated_at.isoformat()
    header = f"<!-- generated by Enterprise Context Lake · etag {etag[:12]} · {stamp} · do not edit -->"
    return header + "\n" + body_text, etag


def layer_summary(principal: Principal, directives: Iterable[Claim], org: OrgDirectory | None) -> dict[str, Any]:
    """JSON-able description of the caller's units and the directives at each layer."""
    units = org.unit_chain_info(principal.unit_ids) if org is not None else []
    sections = []
    for s in _sections(principal, directives, org):
        sections.append(
            {
                "scope_type": s["scope_type"],
                "scope_id": s["scope_id"],
                "name": s["name"],
                "directives": [
                    {
                        "claim_id": c.claim_id,
                        "text": _text(c),
                        "mandatory": bool(c.is_mandatory),
                        "epistemic_status": c.epistemic_status,
                    }
                    for c in s["claims"]
                ],
            }
        )
    return {"units": units, "sections": sections}
