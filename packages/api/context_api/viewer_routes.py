"""Who may view what: stewards assign viewers to their team or business unit, firm stewards also to topics and the firm."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from context_core.access import assignable_units, is_firm_steward, may_assign
from context_core.compression import utc_now
from context_core.exceptions import AuthorizationError, NotFoundError, ValidationError
from context_core.models import Principal

from context_api.deps import current_principal, get_ctx

router = APIRouter()

# People outside the organisation file leave no trace there when they stop needing access, so theirs always ends
OUTSIDER_DEFAULT_DAYS = 90
OUTSIDER_MAX_DAYS = 365


class ViewerBody(BaseModel):
    person: str = Field(min_length=3, max_length=256, description="Email they sign in with")
    target_type: Literal["unit", "topic"]
    target_id: str = Field(min_length=1, max_length=128)
    note: str = Field(default="", max_length=500, description="Why they need it")
    expires_in_days: int | None = Field(default=None, ge=1, le=3650, description="People outside the organisation file: 90 if left out, at most 365")


async def _topic_names(request: Request, principal: Principal, *, in_use: bool = False) -> dict[str, str]:
    topics = await get_ctx(request).registry.store.list_topics(principal=principal, include_archived=True)
    return {t.topic_id: t.pref_label for t in topics if not in_use or t.status == "active"}


def _view(row: dict[str, Any], org: Any, topics: dict[str, str]) -> dict[str, Any]:
    if row["target_type"] == "topic":
        name = topics.get(row["target_id"])
    else:
        name = org.units[row["target_id"]].name if org is not None and row["target_id"] in org.units else None
    ident = org.resolve_login(row["person"]) if org is not None else None
    return {
        **row,
        "target_name": name or row["target_id"],
        "person_name": ident.display_name if ident is not None else row["person"],
    }


@router.get("/api/v1/viewers")
async def list_viewers(
    request: Request, include_ended: bool = False, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    """Assignments the caller manages, and where they may assign new ones. Empty for non-stewards."""
    ctx = get_ctx(request)
    topics = await _topic_names(request, principal)
    rows = await ctx.registry.store.list_viewer_assignments(include_ended=include_ended)
    targets = assignable_units(principal, ctx.org)
    if is_firm_steward(principal):
        targets += [{"target_type": "topic", "target_id": i, "kind": "topic", "name": n} for i, n in (await _topic_names(request, principal, in_use=True)).items()]
    return {
        "assignments": [
            _view(r, ctx.org, topics) for r in rows if may_assign(principal, r["target_type"], r["target_id"])
        ],
        "can_assign": targets,
    }


@router.post("/api/v1/viewers", status_code=201)
async def add_viewer(
    body: ViewerBody, request: Request, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    ctx = get_ctx(request)
    if not may_assign(principal, body.target_type, body.target_id):
        raise AuthorizationError("Only a steward of this unit, or a firm steward, can add viewers here")
    login = body.person.strip().lower()
    if "@" not in login:
        raise ValidationError("person must be the email address they sign in with")
    org = ctx.org
    email = org.listed_email(login) if org is not None else None
    topics = await _topic_names(request, principal)
    if body.target_type == "topic":
        if body.target_id not in topics:
            raise NotFoundError(f"Topic not found: {body.target_id}")
        if body.target_id not in await _topic_names(request, principal, in_use=True):
            raise ValidationError("This topic is no longer used, so it cannot be shared")
        if email is not None:
            raise ValidationError("Colleagues in the organisation file can already read every firm-wide topic")
    else:
        if org is None or body.target_id not in org.units:
            raise NotFoundError(f"Unit not found: {body.target_id}")
        if email is not None and body.target_id in org.chain(email):
            raise ValidationError("This person already belongs to this unit")
    days = body.expires_in_days
    if email is None:
        days = days or OUTSIDER_DEFAULT_DAYS
        if days > OUTSIDER_MAX_DAYS:
            raise ValidationError(f"Access for people outside the organisation file can last at most {OUTSIDER_MAX_DAYS} days")
    row = await ctx.registry.store.add_viewer_assignment(
        person=email or login,
        as_member=email is not None,
        target_type=body.target_type,
        target_id=body.target_id,
        assigned_by=principal.user_id,
        note=body.note.strip(),
        expires_at=utc_now() + timedelta(days=days) if days else None,
    )
    return {"assignment": _view(row, org, topics)}


@router.delete("/api/v1/viewers/{assignment_id}")
async def end_viewer(
    assignment_id: str, request: Request, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    """Stop the access at once. The record stays, with who ended it and when."""
    ctx = get_ctx(request)
    rows = await ctx.registry.store.list_viewer_assignments(include_ended=True)
    row = next((r for r in rows if r["assignment_id"] == assignment_id), None)
    if row is None or not may_assign(principal, row["target_type"], row["target_id"]):
        raise NotFoundError(f"Viewer assignment not found: {assignment_id}")
    ended = await ctx.registry.store.end_viewer_assignment(assignment_id, ended_by=principal.user_id)
    return {"assignment": _view(ended, ctx.org, await _topic_names(request, principal))}
