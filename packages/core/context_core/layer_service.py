"""Effective directives and CLAUDE.md rendering for one principal (WP3.3, WP3.8)."""

from __future__ import annotations

from typing import Any

from context_core.bitemporal import resolve_stratified_claims
from context_core.layers import layer_summary, render_layers_markdown
from context_core.models import Claim, Principal
from context_core.org import OrgDirectory
from context_core.compression import utc_now


def _store_of(runtime: Any) -> Any:
    store = getattr(runtime, "store", None)
    if store is not None:
        return store
    return runtime.registry.store


def org_of(runtime: Any) -> OrgDirectory | None:
    org = getattr(runtime, "org", None)
    if org is None:
        extra = getattr(runtime, "extra", None)
        if isinstance(extra, dict):
            org = extra.get("org")
            if callable(org):
                org = org()
    return org


def versions_of(runtime: Any) -> Any:
    """The ChangeSetService of an AppRuntimeContext or an MCP LakeRuntime (None if not enabled)."""
    registry = getattr(runtime, "registry", None)
    versions = getattr(registry, "versions", None) if registry is not None else None
    if versions is None:
        extra = getattr(runtime, "extra", None)
        if isinstance(extra, dict):
            versions = extra.get("versions")
            if callable(versions):
                versions = versions()
    return versions


def decorated(runtime: Any, principal: Principal) -> Principal:
    """Apply the org directory to a principal that has not been decorated yet."""
    org = org_of(runtime)
    if org is not None and not principal.unit_ids:
        return org.decorate(principal)
    return principal


async def effective_directives(runtime: Any, principal: Principal) -> list[Claim]:
    """Directives that apply to the principal across firm, bu, team and user scope."""
    principal = decorated(runtime, principal)
    store = _store_of(runtime)
    now = utc_now()
    claims = await store.query_claims(
        principal=principal,
        scope_types=["firm", "bu", "team", "user"],
        channels=["directive"],
        as_of=now,
        recorded_as_of=now,
        include_superseded=False,
    )
    _, directives, _ = resolve_stratified_claims(claims, principal=principal, include_shared=True)
    return directives


async def render_for_principal(runtime: Any, principal: Principal) -> tuple[str, str]:
    principal = decorated(runtime, principal)
    directives = await effective_directives(runtime, principal)
    return render_layers_markdown(principal, directives, org_of(runtime), generated_at=utc_now())


async def summary_for_principal(runtime: Any, principal: Principal) -> dict[str, Any]:
    principal = decorated(runtime, principal)
    directives = await effective_directives(runtime, principal)
    out = layer_summary(principal, directives, org_of(runtime))
    _, etag = render_layers_markdown(principal, directives, org_of(runtime), generated_at=utc_now())
    out["etag"] = etag
    return out
