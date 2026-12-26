"""Change sets: propose, approve, merge, revert; barrier-filtered history.

The information barrier is enforced here, in the application layer, on every version, diff and change
set (SQL Server row-level security is not assumed; see ADR-007).
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Callable

from pydantic import ValidationError as PydanticValidationError

from context_core.agents import in_reach, why_not_change
from context_core.content_checks import find_secrets, find_sensitive, refuse_unclean
from context_core.contents import current
from context_core.evidence import provenance_after
from context_core.exceptions import (
    AuthorizationError,
    NotFoundError,
    OptimisticConcurrencyError,
    PendingApprovalError,
    ValidationError,
)
from context_core.filing import knows_topic
from context_core.models import (
    Claim,
    ClaimCreateInput,
    ClaimUpdateInput,
    Entity,
    KnowledgeItem,
    MemoryUpsertInput,
    Principal,
    Topic,
    TopicPatchInput,
    WallSide,
    WatchlistUpdateInput,
)
from context_core.new_pages import guard_request
from context_core.org import FIRM_ALL_GROUP, FIRM_STEWARD_GROUP, FIRM_UNIT_ID, scope_label
from context_core.policy import PolicyEngine, wall_allows
from context_core.record_service import UNSURE_FIGURE, already_added, names_a_person, refuse_moving_numbers
from context_core.moving_numbers import maybe_moving_numbers
from context_core.records import check_page, texts as record_texts
from context_core.small_fixes import SmallFixes
from context_core.vocabulary import VocabTerm, normalize_term_key, term_id_for, validate_term_change
from context_core.versioning import (
    ASSISTANTS,
    TEXT_FIELD,
    ActiveChange,
    AgentReview,
    Approval,
    ChangeItem,
    ChangeItemInput,
    ChangeSet,
    ItemFacts,
    PlannedChange,
    RuleSet,
    VersionRecord,
    active_change,
    approver_kinds_covered,
    approvals_satisfied,
    can_view_history,
    can_view_version,
    claim_slot_id,
    combine_decisions,
    current_attribution,
    field_changes,
    planning,
    promotion_context,
    load_rules,
    match_rule,
    record_label,
    record_redline,
    without_topic_links,
    sanitize_payload,
    ts,
    wall_value,
)

PRIVILEGED_STATUSES = {"approved_fact"}

#: Page layouts are public configuration, found by this fixed id.
_TEMPLATE_ID = "kf:page-template-"

#: Kinds of page kept in step with the organisation file, never made or taken on by a change set.
_DIRECTORY_KINDS = frozenset({"org_unit", "firm", "business_unit", "team", "user"})

#: Records and claim scopes that stay with one person, so the shared-layer content check does not apply.
_PERSONAL_RECORDS = frozenset({"memory", "watchlist"})
_PERSONAL_SCOPES = frozenset({"user", "user_x_skill"})


#: Fields whose values the models or the server fix, so they cannot carry a person's words.
_NOT_TEXT = frozenset(
    {
        "claim_id", "status", "epistemic_status", "wall_side", "scope_type", "channel", "is_mandatory", "content_sha256",
        "created_by", "created_at", "updated_at", "recorded_at", "valid_from", "valid_to", "superseded_at", "superseded_by",
    }
)


def _strings(value: Any) -> list[str]:
    """Every piece of text in a value, keys included, however deeply it is nested."""
    if isinstance(value, dict):
        out: list[str] = []
        for k, v in value.items():
            inner = _strings(v)
            out += [f"{k}: {t}" for t in inner] or [str(k)]
        return out
    if isinstance(value, (list, tuple)):
        return [t for v in value for t in _strings(v)]
    return [value] if isinstance(value, str) else []


MAX_TOPICS_PER_PAGE = 30


def _filed_under(entity: dict[str, Any] | None) -> list[str]:
    """The topics a page's own record says it is filed under."""
    found = ((entity or {}).get("attributes") or {}).get("topics") or []
    return found if isinstance(found, list) else []


def _writes_down(item: ChangeItem, author: Principal) -> bool:
    """True when a private-side author changes anything the public side can read.

    It covers every field, and so the title and reason of the change too. People above the wall are the control
    function, so theirs wait for a steward like anyone else's. Topics and vocabulary terms have no side of their
    own and are read by everyone.
    """
    if author.wall_side != WallSide.private_side or item.record_type in _PERSONAL_RECORDS:
        return False
    if item.record_type == "claim" and (item.after or {}).get("scope_type") in _PERSONAL_SCOPES:
        return False
    return item.wall_side_after == WallSide.public_side.value or item.record_type in ("topic", "vocab_term")


def _check_comment(principal: Principal, cs: ChangeSet, comment: str) -> None:
    """A decision's comment is read by everyone who can read the change."""
    if not comment.strip():
        return
    if find_secrets(comment):
        raise ValidationError("Content check failed: the comment holds a secret")
    if principal.wall_side == WallSide.private_side and any(
        i.wall_side_after == WallSide.public_side.value or i.record_type in ("topic", "vocab_term") for i in cs.items
    ):
        raise ValidationError("Leave the comment empty: public-side people can read this change, and you work on the private side")


def _held_for_compliance(cs: ChangeSet) -> bool:
    """A change across the wall by a private-side author that compliance has not cleared yet."""
    if cs.status == "merged" or "wall-crossing" not in cs.rule_ids:
        return False
    if (cs.author or {}).get("wall_side") != WallSide.private_side.value:
        return False
    return not any(a.decision == "approve" and "group:compliance-oversight" in a.covers for a in cs.approvals)


def _shared_texts(item: ChangeItem) -> list[str]:
    """The text an item would add to, or raise within, a shared layer.

    Retiring a claim, or editing something other than its text or status, adds nothing: a steward can
    always remove an item that should not be there.
    """
    after, before = item.after, item.before or {}
    if after is None or item.record_type in _PERSONAL_RECORDS:
        return []
    if item.record_type == "entity" and _filed_under(after):
        # Ids of topics that exist, checked by _check_filing. They are not something the author wrote
        after = {**after, "attributes": {k: v for k, v in after["attributes"].items() if k != "topics"}}
    if item.record_type == "claim":
        if after.get("scope_type") in _PERSONAL_SCOPES or after.get("epistemic_status") == "revoked":
            return []
        if after.get("epistemic_status") != before.get("epistemic_status"):
            before = {}  # raising a claim's status vouches for all of it
        elif item.op == "claim_update":  # comes from the fact's own history; new evidence is in what was sent
            after = {k: v for k, v in after.items() if k != "provenance"}
        # What was sent as well as what will be stored: some fields only appear once it is written
        return _added(before, after) + _added(before, item.payload)
    return _added(before, after)


def _added(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Text in ``after`` that was not there before, so older wording never blocks an unrelated edit."""
    known = set(_strings(before))
    words = {k: v for k, v in after.items() if k not in _NOT_TEXT}
    return [t for t in _strings(words) if t not in known]


def _check_shared_content(items: list[ChangeItem], reason: str = "") -> list[str]:
    """Refuse secrets and sensitive topics above the personal layer, whichever path the change came by.

    Returns the text it checked."""
    texts = [t for item in items for t in _shared_texts(item)]
    if texts:
        refuse_unclean(*texts, reason)
    return texts


def _record_texts(items: list[ChangeItem]) -> list[str]:
    """New words in the records (systems, data sources, procedures, profiles) that pages would hold."""
    out: list[str] = []
    for item in items:
        if item.record_type == "entity" and item.after:
            old, new = (((side or {}).get("attributes") or {}).get("record") or {} for side in (item.before, item.after))
            known = set(record_texts(old))
            out += [t for t in record_texts(new) if t not in known]
    return out


def _figures(items: list[ChangeItem], texts: list[str], reason: str) -> list[str]:
    """Shared text to check for changing figures. A claim's name says what its value measures."""
    named = []
    for item in items:
        after = item.after or {}
        if item.record_type == "claim" and _shared_texts(item) and after.get("object_value") != (item.before or {}).get("object_value"):
            named.append(f"{after.get('predicate')}: {after.get('object_value')}")
    return [*texts, *named, *([reason] if texts else [])]


def _firm_wide(item: ChangeItem) -> bool:
    """Whether everyone in the firm can read it, before or after the change."""
    for rec in (item.before, item.after):
        readers = (rec or {}).get("read_acl_groups") or ((rec or {}).get("acl") or {}).get("read_acl_groups") or []
        if {FIRM_ALL_GROUP, f"unit:{FIRM_UNIT_ID}"}.intersection(readers) or (rec or {}).get("scope_type") == "firm":
            return True
    return item.record_type in ("topic", "vocab_term")


def _layer_facts(item: ChangeItem, reason: str) -> dict[str, Any]:
    """Layer-aware rule facts (scope, channel, mandatory, content checks, promotion context)."""
    rec = item.after or item.before or {}
    both = [r for r in (item.before, item.after) if r]  # turning a rule into a fact is still a change to a rule
    text = rec.get("object_value") if item.record_type == "claim" else rec.get("content") if item.record_type == "memory" else None
    ctx = promotion_context.get()
    return {
        "scope_type": rec.get("scope_type") if item.record_type in ("claim", "memory") else None,
        "channel": ("directive" if any(r.get("channel") == "directive" for r in both) else rec.get("channel")) if item.record_type == "claim" else None,
        "mandatory": any(r.get("is_mandatory") for r in both),
        "content_clean": not (find_secrets(str(text or "")) or find_sensitive(str(text or ""))),
        "lasting": not any(maybe_moving_numbers(t) for t in _figures([item], _shared_texts(item), reason)),
        "corroborators": ctx.corroborators if ctx is not None else 0,
        "source_memory_type": ctx.source_memory_type if ctx is not None else None,
    }


def _rule_authority(principal: Principal, cs: ChangeSet, rules: RuleSet) -> Principal:
    """Apply an auto-approved change set with steward authority only when a rule explicitly grants it.

    Only rules marked ``grants_steward_authority`` (e.g. corroborated team facts) lift the author to the
    record's steward groups, and only when every rule that decided the change set is one of them or one
    where the author already holds that authority. Every other auto merge runs as the author.
    """
    by_id = {r.id: r for r in rules.rules}
    granted: set[str] = set()
    for item in cs.items:
        rule = by_id.get(item.rule_id or "")
        if rule is None:
            return principal
        if rule.grants_steward_authority:
            granted.update(item.steward_groups)
        elif not (rule.match.author_is_steward or rule.match.author_is_owner):
            return principal
    if not granted:
        return principal
    return principal.model_copy(
        update={"groups": principal.groups | granted, "viewer_groups": principal.viewer_groups - granted}
    )


def new_record_stewards(read_acl_groups: list[str] | None) -> list[str]:
    """Who approves a record that does not exist yet: the stewards of the one unit that will read it.

    Anything read more widely, or by a group that is not a unit, goes to the firm's stewards.
    """
    groups = set(read_acl_groups or [])
    if len(groups) == 1:
        group = groups.pop()
        if group.startswith("unit:") and group.count(":") == 1 and group != f"unit:{FIRM_UNIT_ID}":
            return [f"{group}:stewards"]
    return [FIRM_STEWARD_GROUP]


def _principal_snapshot(p: Principal) -> dict[str, Any]:
    return p.model_dump(mode="json")


def _principal_from(snapshot: dict[str, Any] | None) -> Principal | None:
    return Principal.model_validate(snapshot) if snapshot else None


class ChangeSetService:
    """Application service behind the /api/v1 change-set and history endpoints."""

    def __init__(
        self,
        *,
        get_store: Callable[[], Any],
        ledger: Any,
        policy: PolicyEngine,
        rules: RuleSet | None = None,
        get_org: Callable[[], Any] = lambda: None,
    ) -> None:
        self._get_store = get_store
        self.get_org = get_org
        self.ledger = ledger
        self.policy = policy
        self.rules = rules or load_rules()
        #: True when the organisation file defines the hierarchies, so topics are not made in the app (ADR-018)
        self.topics_from_file = False
        self._merge_lock = asyncio.Lock()

    @property
    def store(self) -> Any:
        return self._get_store()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    async def _as_filed(self, page: VersionRecord, author: Principal) -> VersionRecord:
        """The page with the topics it is really filed under, as its author may see them.

        The list on the page can name topics that were unknown when it was written. Filing it under one of them
        now is a new filing, however long the name has been there, so it is compared with the links that exist.
        """
        slugs = {t.topic_id: t.slug for t in await self.store.list_topics(principal=author, include_archived=True)}
        links = await self.store.list_topic_attachments(principal=author, target_id=page.record_id)
        filed = sorted({slugs[a.topic_id] for a in links if a.topic_id in slugs and a.target_type != "claim"})
        payload = page.payload or {}
        attributes = payload.get("attributes") or {}
        if filed == sorted(_filed_under(payload)):
            return page
        return page.model_copy(update={"payload": {**payload, "attributes": {**attributes, "topics": filed}}})

    async def _check_filing(self, after: dict[str, Any], before: dict[str, Any] | None, author: Principal) -> None:
        """Tidy the topics a page is filed under, and refuse new ones that do not exist or are retired."""
        attributes = after.get("attributes") or {}
        if "topics" not in attributes or attributes["topics"] == _filed_under(before):
            return
        raw = attributes["topics"] or []
        if not isinstance(raw, list) or len(raw) > MAX_TOPICS_PER_PAGE or not all(isinstance(t, str) for t in raw):
            raise ValidationError(f"attributes.topics must be a list of at most {MAX_TOPICS_PER_PAGE} topic ids")
        topics = await self.store.list_topics(principal=author, include_archived=True)  # a hidden one is unknown
        by_slug = {t.slug: t for t in topics}
        filed: list[str] = []
        for name in raw:
            slug = name.strip().lower().removeprefix("topic:")
            topic = by_slug.get(slug)
            topic = current(topics, topic) if topic else None
            if slug in _filed_under(before) and (topic is None or topic.status != "active"):
                filed.append(slug)  # it was there already, and this change is about something else
            elif topic is None:
                raise ValidationError(f"There is no topic '{slug}'")
            elif topic.status != "active":
                raise ValidationError(f"'{topic.pref_label}' is no longer used, so pages cannot be filed under it")
            else:
                filed.append(topic.slug)
        after["attributes"] = {**attributes, "topics": sorted(set(filed))}

    async def _still_fileable(self, item: ChangeItemInput) -> ChangeItemInput:
        """For undo: leave out topics that were retired since, so an older page can still be put back."""
        if item.record_type != "entity":
            return item
        attributes = item.payload.get("attributes") or {}
        usable = {t.slug for t in await self.store.all_topics() if t.status in ("active", "merged")}
        # Always a list, so undoing the first filing takes the page out of its topics again
        kept = [t for t in attributes.get("topics") or [] if t in usable]
        return item.model_copy(update={"payload": {**item.payload, "attributes": {**attributes, "topics": kept}}})

    async def _steward_groups(self, record_type: str, after: dict[str, Any] | None, before: dict[str, Any] | None) -> list[str]:
        rec = after or before or {}
        if record_type in ("entity", "knowledge_item"):
            # The record as it stands decides who approves, never the groups named in the change itself:
            # otherwise anyone could write a group they hold into it and approve their own edit.
            if not before:
                return new_record_stewards(rec.get("read_acl_groups"))
            owners = sorted(before.get("write_acl_groups") or []) or [FIRM_STEWARD_GROUP]
            was, now = [_filed_under(r) if record_type == "entity" else r.get("topics") or [] for r in (before, rec)]
            filed_anew = set(now) - set(was)
            if filed_anew or any(rec.get(f) != before.get(f) for f in ("read_acl_groups", "write_acl_groups", "owner_group")):
                # Moving a page to other readers or owners: its stewards decide only while it stays theirs.
                # Filing counts too, because a topic can be shared with people outside the firm (ADR-013).
                return [g for g in new_record_stewards(rec.get("read_acl_groups")) if g in owners] or [FIRM_STEWARD_GROUP]
            return owners
        if record_type in ("topic", "vocab_term"):
            owner = (before or {}).get("owner_group")
            return [owner if owner and rec.get("owner_group") == owner else FIRM_STEWARD_GROUP]
        if record_type == "claim":
            scope_type, scope_id = rec.get("scope_type"), rec.get("scope_id")
            readers = (rec.get("acl") or {}).get("read_acl_groups") or []
            if scope_type in ("team", "bu") and readers != [f"unit:{scope_id}"]:
                return [FIRM_STEWARD_GROUP]  # read outside the unit, so not the unit's to decide
            if scope_type in ("team", "bu", "firm") and scope_id:
                # Layer claims are reviewed by the stewards of their own unit (WP3.5)
                groups = [f"unit:{FIRM_UNIT_ID if scope_type == 'firm' else scope_id}:stewards"]
                is_directive = "directive" in {rec.get("channel"), (before or {}).get("channel")}
                if scope_type == "firm" and is_directive:
                    # Firm directives reach every user's generated CLAUDE.md: only firm stewards review them,
                    # never the subject entity's writers (who may be team or BU stewards).
                    groups.append("fund-stewards")
                elif scope_type == "firm":
                    subject_ent = rec.get("subject_id")
                    ent0 = await self.store.get_entity_raw(subject_ent) if subject_ent else None
                    writers = list(ent0.write_acl_groups) if ent0 is not None else []
                    # A team's stewards decide a firm fact only when nobody outside the team can read it,
                    # nor the fact it would replace
                    if before and ((before.get("acl") or {}).get("read_acl_groups") or []) != readers:
                        readers = []
                    groups += [w for w in writers if not w.startswith("unit:") or readers == [w.removesuffix(":stewards")]]
                    groups.append(FIRM_STEWARD_GROUP)
                return list(dict.fromkeys(groups))
            subject = rec.get("subject_id")
            ent = await self.store.get_entity_raw(subject) if subject else None
            writers = list(ent.write_acl_groups) if ent is not None else []
            return [w for w in writers if not w.startswith("unit:") or readers == [w.removesuffix(":stewards")]] or [FIRM_STEWARD_GROUP]
        return []

    async def _check_scope(self, scope_type: str, scope_id: str) -> None:
        """A layer claim names a unit of its own kind, so nobody can file a firm claim under their team."""
        if scope_type not in ("team", "bu", "firm"):
            return
        unit = await self.store.get_entity_raw(f"unit:{scope_id}")
        kind = unit.attributes.get("unit_kind") if unit is not None else None
        if (scope_type == "firm" and scope_id != FIRM_UNIT_ID) or (kind is not None and kind != scope_type):
            raise ValidationError(f"'{scope_id}' is not a {scope_label(scope_type)}")

    async def authorize_conflict(self, principal: Principal, claim_ids: list[str]) -> None:
        """Settling a disagreement sets an approved fact, so it takes a steward of every claim involved."""
        for claim_id in claim_ids:
            claim = await self.store.get_claim_raw(claim_id)
            if claim is None:
                continue
            groups = await self._steward_groups("claim", None, claim.model_dump(mode="json"))
            if not principal.own_groups.intersection(groups):
                raise AuthorizationError("Only a steward of the layer these facts belong to can settle this disagreement")
            if principal.wall_side == WallSide.private_side and wall_value(claim.acl.wall_side) == WallSide.public_side.value:
                raise AuthorizationError("Information barrier: a public-side steward settles this disagreement")

    async def check_known(self, record_type: str, record_id: str, principal: Principal) -> None:
        """Before reading a record's history: a topic the caller may not know about looks like no topic at all."""
        if record_type == "topic" and not principal.viewer_only and not await self._sees_topic(principal, record_id):
            raise NotFoundError(f"No history for {record_type} {record_id}")

    async def _sees_topic(self, principal: Principal, topic_id: str) -> bool:
        return any(t.topic_id == topic_id for t in await self.store.list_topics(principal=principal, include_archived=True))

    def _may_follow(self, principal: Principal, record_type: str, record_id: str | None, payload: dict[str, Any] | None) -> bool:
        """Whether changes to a topic made in the app are listed for someone.

        Only for its stewards and whoever proposed one: a past change could name a topic that now holds only
        things others may not read. Its history is open to anyone who sees the topic. Every other record has
        readers of its own.
        """
        if record_type != "topic":
            return True
        if not payload:  # a direct write keeps the record in its version, not in the change
            latest = self.ledger.latest_version(record_type, record_id or "")
            payload = (latest.payload if latest else None) or {}
        return knows_topic(self.ledger, principal, record_id or "", managed=bool(payload.get("managed")), owner_group=payload.get("owner_group"))

    def _visible(self, principal: Principal, v: VersionRecord | None, current: VersionRecord | None) -> bool:
        if v is None:
            return can_view_version(self.policy, principal, current)
        return can_view_history(self.policy, principal, v, current)

    def _item_visible(self, principal: Principal, item: ChangeItem) -> bool:
        if principal.revoked:
            return False
        if item.owner_user_id is not None:
            return item.owner_user_id == principal.user_id
        for payload, wall, acl in (
            (item.before, item.wall_side_before, None),
            (item.after, item.wall_side_after, item.read_acl_after),
        ):
            if payload is None:
                continue
            if item.record_type == "claim":
                if not self.policy.can_read_claim(principal, Claim.model_validate(payload)):
                    return False
                continue
            groups = acl if acl is not None and payload is item.after else payload.get("read_acl_groups")
            if groups is None and principal.viewer_only:
                return False
            if wall is not None and not wall_allows(principal.wall_side, wall):
                return False
            if groups is not None and not self.policy.can_read_record(
                principal, wall_side=wall or "public_side", read_acl_groups=groups
            ):
                return False
        waiting_as_new = item.before is None and item.applied_version is None
        if item.record_id and not waiting_as_new:
            current = self.ledger.latest_version(item.record_type, item.record_id)
            if current is not None and not can_view_version(self.policy, principal, current):
                return False
        return True

    def can_view_change_set(self, principal: Principal, cs: ChangeSet) -> bool:
        if principal.viewer_only:  # pending work belongs to the people who can act on it
            return False
        if principal.revoked:
            return False
        if _held_for_compliance(cs) and not wall_allows(principal.wall_side, WallSide.private_side):
            return False
        if cs.author_id != principal.user_id and not all(
            self._may_follow(principal, i.record_type, i.record_id, i.before or i.after) for i in cs.items
        ):
            return False
        if cs.items:
            return all(self._item_visible(principal, i) for i in cs.items)
        versions = self.ledger.versions_for_change(cs.change_id)
        return all(
            self._may_follow(principal, v.record_type, v.record_id, v.payload)
            and can_view_history(self.policy, principal, v, self.ledger.latest_version(v.record_type, v.record_id))
            for v in versions
        )

    def _redact_change_set(self, principal: Principal, cs: ChangeSet) -> dict[str, Any]:
        """Serialize a change set for a viewer: drop the principal snapshot, sanitize claim evidence."""
        body = cs.model_dump(mode="json", exclude={"author"})
        for item in body["items"]:
            for key in ("before", "after"):
                payload = item.get(key)
                if payload and item["record_type"] == "claim":
                    clean = self.policy.sanitize_claim_for_principal(principal, Claim.model_validate(payload))
                    item[key] = clean.model_dump(mode="json") if clean is not None else None
                    if clean is None or clean.evidence_redacted:
                        item["payload"] = {k: v for k, v in item["payload"].items() if k not in ("evidence", "provenance")}
            if item["record_type"] == "topic":
                for key in ("before", "after", *(["payload"] if item["op"] == "upsert" else [])):
                    if item.get(key):
                        item[key] = without_topic_links(item[key], principal)
            item["changes"] = field_changes(item.get("before"), item.get("after"))
            if item["record_type"] in TEXT_FIELD:
                item["redline"] = record_redline(item["record_type"], item.get("before"), item.get("after"))
        body["can_approve"] = False
        body["by_agent"] = cs.by_agent
        # For whoever decides, and never as reassurance beside a warning from the lake's own checks
        deciding = principal.agent_id is None and bool(approver_kinds_covered(principal, cs))
        body["agent_reviews"] = [
            r for r in body["agent_reviews"] if deciding and (r["verdict"] == "concerns" or not cs.notes)
        ]
        for r in body["agent_reviews"]:
            r["evidence"] = self._evidence_pages(principal, r["evidence"])
        body["agent_evidence"] = self._evidence_pages(principal, cs.agent_evidence)
        return body

    def _evidence_pages(self, principal: Principal, evidence: list[dict[str, str]]) -> list[dict[str, str]]:
        """The pages that what an agent relied on is on, as far as this reader may open both."""
        pages: dict[str, str] = {}
        for e in evidence:
            seen = self.ledger.latest_version(e["record_type"], e["record_id"])
            if seen is not None and seen.record_type == "claim" and seen.payload and can_view_version(self.policy, principal, seen):
                seen = self.ledger.latest_version("entity", str(seen.payload.get("subject_id")))
            if seen is not None and seen.record_type == "entity" and seen.payload and can_view_version(self.policy, principal, seen):
                pages[str(seen.payload["canonical_key"])] = str(seen.payload["display_name"])
        return [{"page": key, "title": title} for key, title in pages.items()]

    # ------------------------------------------------------------------
    # Preparing items (before image, preview of after image, facts for rules)
    # ------------------------------------------------------------------

    async def _prepare_item(self, seq: int, raw: ChangeItemInput, author: Principal) -> ChangeItem:
        rt, op = raw.record_type, raw.op
        payload = dict(raw.payload)
        record_id = raw.record_id
        before_v: VersionRecord | None = None
        after: dict[str, Any] | None
        owner: str | None = None

        if rt == "claim":
            if op == "claim_create":
                payload = {k: v for k, v in payload.items() if k in ClaimCreateInput.model_fields}
                payload.pop("claim_id", None)  # the server names claims, or one could be written over another
                inp = ClaimCreateInput.model_validate(payload)
                guard_request(inp.predicate)
                subject = inp.subject_id or inp.subject_canonical_key or ""
                ent = await self.store.get_entity_raw(subject)
                if ent is None or self.policy.hides_entity(author, ent):  # the same answer for both
                    raise NotFoundError(f"Subject entity not found: {subject}")
                await self._check_scope(inp.scope_type, inp.scope_id)
                preview = Claim(
                    claim_id="(new)",
                    subject_id=ent.entity_id,
                    predicate=inp.predicate,
                    object_value=inp.object_value,
                    object_entity_id=inp.object_entity_id,
                    context_purpose=inp.context_purpose,
                    scope_type=inp.scope_type,
                    scope_id=inp.scope_id,
                    channel=inp.channel,
                    epistemic_status=inp.epistemic_status,
                    is_mandatory=inp.is_mandatory,
                    facets=inp.facets,
                    provenance=inp.provenance or Claim.model_fields["provenance"].default_factory(),  # type: ignore[misc]
                    acl=inp.acl or Claim.model_fields["acl"].default_factory(),  # type: ignore[misc]
                )
                record_id = claim_slot_id(preview)
                before_v = self.ledger.latest_version("claim", record_id)
                after = preview.model_dump(mode="json")
            elif op == "claim_update":
                claim_id = payload.pop("claim_id", None) or (record_id if record_id and "|" not in record_id else None)
                if not claim_id:
                    raise ValidationError("claim_update needs payload.claim_id")
                existing = await self.store.get_claim_raw(claim_id)
                if existing is None or not self.policy.can_read_claim(author, existing):
                    raise NotFoundError(f"Claim not found: {claim_id}")
                if existing.superseded_at is not None:
                    raise OptimisticConcurrencyError(f"Claim {claim_id} was already superseded")
                patch = ClaimUpdateInput.model_validate(payload)
                guard_request(existing.predicate, patch)
                record_id = claim_slot_id(existing)
                before_v = self.ledger.latest_version("claim", record_id)
                upd = {k: v for k, v in patch.model_dump(exclude_none=True).items() if k in {"object_value", "epistemic_status", "valid_from", "valid_to", "is_mandatory", "facets"}}
                upd["provenance"] = provenance_after(existing, patch, self.ledger.list_versions("claim", record_id))
                after = existing.model_copy(update=upd).model_dump(mode="json")
                payload = {"claim_id": claim_id, **patch.model_dump(mode="json", exclude_none=True)}
                before_payload = existing.model_dump(mode="json")
                before_v = before_v.model_copy(update={"payload": before_payload}) if before_v else None
            else:
                raise ValidationError(f"Unsupported op {op} for claims")
        elif rt == "topic" and op == "patch":
            # Rename, nest, merge or archive: applied through update_topic, which also keeps the
            # parent/child links of neighbouring topics consistent.
            record_id = record_id or payload.get("topic_id")
            payload.pop("topic_id", None)
            if not record_id:
                raise ValidationError("topic patch needs record_id")
            fields = TopicPatchInput.model_validate(payload).model_dump(mode="json", exclude_none=True)
            before_v = self.ledger.latest_version("topic", record_id)
            if before_v is not None and not await self._sees_topic(author, record_id):
                before_v = None  # answers like an unknown id
            if before_v is None or before_v.payload is None:
                raise NotFoundError(f"Topic not found: {record_id}")
            after = Topic.model_validate({**before_v.payload, **fields}).model_dump(mode="json")
            payload = {"topic_id": record_id, **fields}
        elif rt == "vocab_term":
            # Steward edits to the editable taxonomy (ADR-008): add a term, re-parent, relabel,
            # approve a proposed term (status active), merge it into another, or deprecate it.
            if op != "upsert":
                raise ValidationError("vocab_term supports op 'upsert' only (deprecate with status instead of deleting)")
            if not record_id:
                vocab, key = payload.get("vocab"), payload.get("key")
                if not vocab or not key:
                    raise ValidationError("vocab_term upsert needs record_id (<vocab>:<key>) or payload.vocab and payload.key")
                record_id = term_id_for(normalize_term_key(vocab), normalize_term_key(key))
            vocab, _, key = record_id.partition(":")
            before_v = self.ledger.latest_version("vocab_term", record_id)
            base = before_v.payload if before_v and before_v.payload else None
            if base is None:
                current = await self.store.get_vocab_term(record_id)
                base = current.model_dump(mode="json") if current else None
            term = VocabTerm.model_validate({**(base or {}), **payload, "vocab": vocab, "key": key})
            if base is None:
                term.owner_group = FIRM_STEWARD_GROUP
            validate_term_change(term, await self.store.vocabulary_index())
            after = term.model_dump(mode="json")
            payload = after
        elif rt in ("entity", "knowledge_item", "topic"):
            if rt == "topic" and self.topics_from_file and not await self._sees_topic(author, record_id or payload.get("topic_id") or ""):
                raise ValidationError("Topics come from the organisation file. Ask its owner to add this one there")
            model = {"entity": Entity, "knowledge_item": KnowledgeItem, "topic": Topic}[rt]
            key = {"entity": "entity_id", "knowledge_item": "item_id", "topic": "topic_id"}[rt]
            if op != "upsert":
                raise ValidationError(f"{rt} supports op 'upsert' only (archive with status instead of deleting)")
            record_id = record_id or payload.get(key)
            if not record_id:
                raise ValidationError(f"{rt} upsert needs {key}")
            payload[key] = record_id
            before_v = self.ledger.latest_version(rt, record_id)
            if before_v is not None and (not can_view_version(self.policy, author, before_v) or (rt == "topic" and not await self._sees_topic(author, record_id))):
                # Never tell someone that a record they cannot read exists: to them this id is new.
                # It cannot overwrite anything, because the merge checks the version the change was based on.
                before_v = None
            unique = {"entity": "canonical_key", "knowledge_item": "slug"}.get(rt)
            if before_v is not None and unique and unique in payload:
                if str(payload[unique]).strip().lower() != str((before_v.payload or {}).get(unique) or "").lower():
                    raise ValidationError("The key of a page or note cannot be changed")
            if before_v is None and unique and not (rt == "knowledge_item" and str(record_id).startswith(_TEMPLATE_ID)):
                # The server finishes the id and key of a new record, so neither can meet one already in use
                ending = uuid.uuid4().hex[:8]
                record_id = payload[key] = f"{record_id}-{ending}"
                if payload.get(unique):
                    payload[unique] = f"{payload[unique]}-{ending}"
            merged = {**(before_v.payload if before_v and before_v.payload else {}), **payload}
            try:
                after = model.model_validate(merged).model_dump(mode="json")
            except PydanticValidationError as exc:
                if before_v is None and all(e["type"] == "missing" for e in exc.errors()):
                    raise NotFoundError(f"Not found: {record_id}") from None  # an edit to a record that is not there
                raise
            if rt == "topic":
                # Only the organisation file places a topic in a hierarchy
                was = before_v.payload or {} if before_v else {}
                if any(t.slug == after["slug"] and t.topic_id != record_id for t in await self.store.list_topics(principal=author, include_archived=True)):
                    raise ValidationError(f"There is already a topic '{after['slug']}'")
                after |= {"managed": False, "hierarchy": was.get("hierarchy") or "topics", "position": was.get("position") or 0}
            if rt == "entity" and before_v is not None:
                written = (before_v.payload or {}).get("attributes") or {}
                before_v = await self._as_filed(before_v, author)
                listed = after["attributes"].get("topics")
                if "topics" in written and listed in (None, written["topics"]):
                    # An edit to something else on the page leaves it where it is filed
                    after["attributes"] = {**after["attributes"], "topics": _filed_under(before_v.payload)}
            if rt == "entity":
                await self._check_filing(after, before_v.payload if before_v else None, author)
            if before_v is None and rt == "topic":
                after["owner_group"] = FIRM_STEWARD_GROUP
            elif before_v is None:
                # A new record belongs to the stewards who approve it, whatever the request names
                after["write_acl_groups"] = new_record_stewards(after["read_acl_groups"])
                after["owner_group"] = after["write_acl_groups"][0]
            if rt == "entity" and after["entity_type"] in _DIRECTORY_KINDS:
                was = (before_v.payload or {}).get("entity_type") if before_v else None
                if was != after["entity_type"]:
                    raise ValidationError("Teams, business units and people who sign in come from the organisation file")
            if rt == "entity":
                after["attributes"] = check_page(after["entity_type"], after["attributes"])
            payload = after
        elif rt == "memory":
            owner = author.user_id
            if op == "delete":
                if not record_id:
                    raise ValidationError("memory delete needs record_id")
                before_v = self.ledger.latest_version("memory", record_id)
                after = None
            elif op == "upsert":
                inp = MemoryUpsertInput.model_validate({**payload, "memory_id": record_id or payload.get("memory_id")})
                record_id = inp.memory_id or f"mem-{uuid.uuid4().hex[:12]}"
                payload = {**inp.model_dump(mode="json"), "memory_id": record_id}
                before_v = self.ledger.latest_version("memory", record_id)
                after = {**(before_v.payload if before_v and before_v.payload else {}), **payload, "user_id": owner}
            else:
                raise ValidationError(f"Unsupported op {op} for memory")
            if before_v is not None and before_v.owner_user_id not in (None, owner):
                raise NotFoundError(f"Memory not found: {record_id}")
        elif rt == "watchlist":
            if op != "upsert":
                raise ValidationError("watchlist supports op 'upsert' only")
            owner = author.user_id
            record_id = owner
            inp_w = WatchlistUpdateInput.model_validate(payload)
            payload = inp_w.model_dump(mode="json")
            before_v = self.ledger.latest_version("watchlist", owner)
            after = {**payload, "user_id": owner}
        else:  # pragma: no cover - guarded by the RecordType literal
            raise ValidationError(f"Unknown record type {rt}")

        before = before_v.payload if before_v else None
        if rt == "topic" and (before or {}).get("managed"):
            raise ValidationError("This topic comes from the organisation file, so it can only be changed there")
        if rt in ("entity", "knowledge_item"):
            self.policy.refuse_view_only(author, (before or after or {})["read_acl_groups"])
        if rt == "claim" and author.viewer_groups:
            # Even a suggestion a steward would review: viewing another team is read-only
            for state in (before, after):
                if state:
                    self.policy.refuse_view_only(author, (state.get("acl") or {}).get("read_acl_groups") or [])
                    subject = await self.store.get_entity_raw(state["subject_id"])
                    if subject is not None:
                        self.policy.refuse_view_only(author, subject.read_acl_groups)
        wall_before = wall_value((before or {}).get("wall_side") or ((before or {}).get("acl") or {}).get("wall_side")) if before else None
        wall_after = wall_value((after or {}).get("wall_side") or ((after or {}).get("acl") or {}).get("wall_side")) if after else None
        read_after: list[str] | None = None
        if after is not None:
            read_after = after.get("read_acl_groups") if rt in ("entity", "knowledge_item") else (
                (after.get("acl") or {}).get("read_acl_groups") if rt == "claim" else None
            )
        if raw.base_version is not None and before_v is not None and raw.base_version != before_v.version_no:
            raise OptimisticConcurrencyError(
                f"{rt} {record_id} is at version {before_v.version_no}, not {raw.base_version}; refresh and retry"
            )

        item = ChangeItem(
            seq=seq,
            record_type=rt,
            op=op,
            record_id=record_id,
            base_version=before_v.version_no if before_v else None,
            payload=payload,
            label=record_label(rt, after or before),
            before_version=before_v.version_no if before_v else None,
            before=before,
            after=after,
            wall_side_before=wall_before,
            wall_side_after=wall_after,
            read_acl_after=read_after,
            owner_user_id=owner,
        )
        item.steward_groups = await self._steward_groups(rt, after, before)
        # The author must be able to see what they change, before and after (no writing across the wall)
        if owner is None and not self._item_visible(author, item):
            raise AuthorizationError("Information barrier: you cannot propose a change to a record you cannot read")
        return item

    async def _still_small(self, cs: ChangeSet, author: Principal) -> bool:
        """Whether what let the author approve this alone is still true: pages and names may have changed since."""
        relied = {r.id for r in self.rules.rules if r.match.small_fix}
        check = SmallFixes(self.store, author)
        return all([bool(await check.found(i.before, i.after)) for i in cs.items if i.rule_id in relied])

    def _facts(self, item: ChangeItem, *, kind: str, source: str, author: Principal, reason: str = "", small_fix: bool = False) -> ItemFacts:
        status = (item.after or {}).get("epistemic_status") if item.record_type == "claim" else None
        privileged = item.record_type == "claim" and (
            item.op == "claim_update"
            or status in PRIVILEGED_STATUSES
            or bool((item.after or {}).get("is_mandatory"))
        )
        return ItemFacts(
            kind=kind,
            record_type=item.record_type,
            op=item.op,
            source=source,
            wall_side=item.wall_side_after or item.wall_side_before,
            epistemic_status=status,
            privileged=privileged,
            crosses_wall=bool(
                item.wall_side_before and item.wall_side_after and item.wall_side_before != item.wall_side_after
            )
            or _writes_down(item, author),
            author_is_owner=item.owner_user_id is not None and item.owner_user_id == author.user_id,
            is_new=item.before is None,
            small_fix=small_fix,
            firm_wide=_firm_wide(item),
            author_is_steward=bool(author.own_groups.intersection(item.steward_groups)),
            **_layer_facts(item, reason) | ({"lasting": True} if kind == "revert" else {}),
        )

    # ------------------------------------------------------------------
    # Propose / approve / reject / merge
    # ------------------------------------------------------------------

    async def propose(
        self,
        *,
        title: str,
        items: list[ChangeItemInput],
        principal: Principal,
        reason: str = "",
        kind: str = "change",
        source: str | None = None,
        agent_id: str | None = None,
        run_id: str | None = None,
        reverts_change_id: str | None = None,
        change_id: str | None = None,
        agent_evidence: list[dict[str, str]] | None = None,
    ) -> ChangeSet:
        """File a change and save it if the rules allow. ``change_id`` lets a caller find it again after a restart."""
        cs = await self._build(
            title=title, items=items, principal=principal, reason=reason, kind=kind, source=source,
            agent_id=agent_id, run_id=run_id, reverts_change_id=reverts_change_id,
        )
        if (planned := planning.get()) is not None:
            planned.append(PlannedChange(title, items, reason, promotion_context.get()))
            return cs
        if change_id is not None:
            earlier = self.ledger.get_change_set(change_id)
            unfinished = earlier is not None and earlier.status == "proposed" and earlier.approval == "auto"
            if earlier is not None and (not unfinished or self.ledger.versions_for_change(change_id)):
                raise OptimisticConcurrencyError("This change has already been filed")
            cs.change_id = change_id
        cs.agent_evidence = agent_evidence or []
        self.ledger.save_change_set(cs)
        if cs.approval == "auto":
            cs = await self._merge(cs, merger=_rule_authority(principal, cs, self.rules))
        return cs

    async def preview(self, *, title: str, items: list[ChangeItemInput], principal: Principal, reason: str = "", source: str) -> ChangeSet:
        """What ``propose`` would file, with every check run and the rules applied. Nothing is written."""
        return await self._build(title=title, items=items, principal=principal, reason=reason, source=source)

    async def gate_direct_write(self, *, title: str, items: list[ChangeItemInput], principal: Principal) -> None:
        """Check a write from an existing endpoint (REST, MCP, agents) against the approval rules.

        Returns quietly when the rules auto-approve it, and the caller writes straight through as before
        (still recorded in history). Otherwise the edit is filed as a proposed change set and
        PendingApprovalError is raised, which the API returns as 202 with the change set.
        """
        if principal.agent_id is not None:
            raise AuthorizationError("Agents propose changes; they never write to the wiki")
        cs = await self._build(title=title, items=items, principal=principal)
        if cs.approval == "auto":
            return
        self.ledger.save_change_set(cs)
        raise PendingApprovalError(
            f"This change needs approval ({', '.join(cs.rule_ids)}). It was filed as change set {cs.change_id}.",
            change_set=self.view(cs, principal),
        )

    async def _build(
        self,
        *,
        title: str,
        items: list[ChangeItemInput],
        principal: Principal,
        reason: str = "",
        kind: str = "change",
        source: str | None = None,
        agent_id: str | None = None,
        run_id: str | None = None,
        reverts_change_id: str | None = None,
    ) -> ChangeSet:
        if principal.viewer_only:
            raise AuthorizationError("Viewers have read-only access")
        if principal.revoked:
            raise AuthorizationError("Revoked principal cannot propose changes")
        if not items:
            raise ValidationError("A change set needs at least one item")
        attr = current_attribution.get()
        src = source or (attr.source if attr else "api")
        if principal.agent_id is not None:
            src, agent_id = "agent", principal.agent_id
            if kind != "change":
                raise AuthorizationError("Agents cannot undo changes")
        try:
            prepared = [await self._prepare_item(i, raw, principal) for i, raw in enumerate(items)]
        except PydanticValidationError as exc:
            fields = sorted({".".join(str(p) for p in e["loc"]) or "values" for e in exc.errors()})
            raise ValidationError(f"Missing or invalid: {', '.join(fields)}") from None
        if principal.agent_id is not None:
            for item in prepared:
                if item.record_type == "claim" and item.payload.get("evidence") is not None:
                    raise AuthorizationError("Agents point at evidence in a proposal, and do not write it onto a fact")
                if why := why_not_change(principal, item.record_type, item.before, item.after):
                    raise AuthorizationError(why)
        texts = _check_shared_content(prepared, reason)
        notes: list[str] = []
        if kind != "revert":  # undoing a change puts back what was there
            figures = _figures(prepared, texts, reason)
            await refuse_moving_numbers(self.store, principal, figures)
            if any(maybe_moving_numbers(t) for t in figures):
                notes.append(UNSURE_FIGURE)
            if names_a_person(self.get_org(), _record_texts(prepared)):
                raise ValidationError("Shared pages name teams and roles, not people. Use the team or role and a shared mailbox")
        rules = []
        fixes: list[str] = []
        check = SmallFixes(self.store, principal)
        for item in prepared:
            # A hosted agent is never a steward; whether the person who made its key still is one is checked when they approve
            asks_a_person = src in ASSISTANTS - {"agent"} and bool(principal.own_groups.intersection(item.steward_groups))
            own = principal.agent_id is not None or asks_a_person
            small = await check.found(item.before, item.after) if own and kind == "change" and item.record_type == "entity" else []
            rule = match_rule(self.rules, self._facts(item, kind=kind, source=src, author=principal, reason=reason, small_fix=bool(small)))
            item.rule_id = rule.id
            rules.append(rule)
            fixes += small
        decision = combine_decisions(rules)
        if principal.agent_id is not None:
            # Whatever the rules file says: a steward decides on everything a hosted agent proposes (ADR-020), and not
            # the one who made its key, unless it is only small fixes (ADR-021)
            decision.approval = "review"
            decision.allow_self_approval = decision.allow_self_approval and all(r.match.small_fix for r in rules)
            decision.min_approvals = max(decision.min_approvals, 1)
            decision.approvers = list(dict.fromkeys([*decision.approvers, "steward"]))
            decision.rule_ids = list(dict.fromkeys([*decision.rule_ids, "hosted-agent"]))
        cs = ChangeSet(
            change_id=f"cs-{uuid.uuid4().hex[:12]}",
            title=title.strip() or "Untitled change",
            reason=reason,
            kind=kind,  # type: ignore[arg-type]
            source=src,
            author_id=principal.user_id,
            author_name=principal.display_name,
            author=_principal_snapshot(principal),
            agent_id=agent_id or (attr.agent_id if attr else None),
            run_id=run_id or (attr.run_id if attr else None),
            approval=decision.approval,
            rule_ids=decision.rule_ids,
            approvers=decision.approvers,
            min_approvals=decision.min_approvals,
            allow_self_approval=decision.allow_self_approval,
            items=prepared,
            notes=notes,
            small_fixes=fixes if all(r.match.small_fix for r in rules) else [],
            reverts_change_id=reverts_change_id,
        )
        return cs

    def get(self, change_id: str, principal: Principal) -> ChangeSet:
        cs = self.ledger.get_change_set(change_id)
        if cs is None or not self.can_view_change_set(principal, cs):
            raise NotFoundError(f"Change set not found: {change_id}")
        return cs

    def view(self, cs: ChangeSet, principal: Principal) -> dict[str, Any]:
        body = self._redact_change_set(principal, cs)
        body["can_approve"] = self._can_approve(principal, cs)[0]
        body["approver_kinds_you_cover"] = approver_kinds_covered(principal, cs) if cs.status == "proposed" else []
        return body

    def list_visible(self, principal: Principal, *, statuses: list[str] | None = None, include_implicit: bool = False, limit: int = 100, mine: bool = False) -> list[ChangeSet]:
        out = []
        author_id = principal.user_id if mine else None
        for cs in self.ledger.list_change_sets(statuses=statuses, include_implicit=include_implicit, limit=limit * 3, author_id=author_id):
            if self.can_view_change_set(principal, cs):
                out.append(cs)
            if len(out) >= limit:
                break
        return out

    def _can_approve(self, principal: Principal, cs: ChangeSet) -> tuple[bool, str, list[str]]:
        if cs.status != "proposed":
            return False, f"Change set is {cs.status}", []
        if principal.revoked:
            return False, "Revoked principal", []
        if principal.agent_id is not None:
            return False, "Agents never approve changes", []
        if cs.on_behalf_of is None:
            return False, "Nobody can tell who made this agent's key. Turn it down and make the change yourself", []
        if principal.user_id == cs.on_behalf_of and not cs.allow_self_approval:
            why = "You made this agent's key, so another steward decides" if cs.by_agent else "Authors cannot approve their own change set"
            return False, why, []
        if any(a.approver_id == principal.user_id and a.decision == "approve" and a.covers for a in cs.approvals):
            return False, "You have already approved this change set", []
        if not self.can_view_change_set(principal, cs):
            return False, "Not visible", []
        covers = approver_kinds_covered(principal, cs)
        if not covers:
            return False, f"Needs approval from: {', '.join(cs.approvers)}", []
        return True, "", covers

    async def approve(self, change_id: str, principal: Principal, comment: str = "") -> ChangeSet:
        cs = self.get(change_id, principal)
        for item in cs.items:  # whoever is steward now, not when it was proposed
            if item.owner_user_id is None:
                item.steward_groups = await self._steward_groups(item.record_type, item.after, item.before)
        if cs.by_agent:
            await self._drop_lapsed_approvals(cs)
        ok, why, covers = self._can_approve(principal, cs)
        if not ok:
            raise AuthorizationError(why)
        if principal.user_id == cs.on_behalf_of and not await self._still_small(cs, principal):
            cs.allow_self_approval, cs.small_fixes = False, []
            self.ledger.save_change_set(cs)
            raise AuthorizationError("The wiki has changed since, so this is no longer a small fix. Another steward decides")
        _check_comment(principal, cs, comment)
        _check_shared_content(cs.items)  # it may have been proposed before the check existed
        cs.approvals.append(
            Approval(approver_id=principal.user_id, approver_name=principal.display_name, decision="approve", comment=comment, covers=covers)
        )
        self.ledger.save_change_set(cs)
        if approvals_satisfied(cs):
            cs.decided_at = ts()
            cs = await self._merge(cs, merger=principal)
        return cs

    async def _drop_lapsed_approvals(self, cs: ChangeSet) -> None:
        """Stop counting a steward's earlier approval of an agent's change once they are no longer its steward.

        Such a change is applied with the authority of the steward who approved, not of whoever approves last, so that
        authority must still be there. Anyone the organisation file does not show as a steward today has to approve again.
        """
        org = self.get_org()
        for a in cs.approvals:
            if a.decision != "approve" or "steward" not in a.covers:
                continue
            now = Principal(user_id=a.approver_id, display_name=a.approver_name, email=a.approver_id)
            now = await self.store.effective_principal(org.decorate(now) if org is not None else now)
            if now.revoked or "steward" not in approver_kinds_covered(now, cs):
                a.covers = []

    async def reject(self, change_id: str, principal: Principal, comment: str = "") -> ChangeSet:
        cs = self.get(change_id, principal)
        if cs.status != "proposed":
            raise ValidationError(f"Change set is {cs.status}")
        is_author = principal.user_id == cs.author_id
        if principal.agent_id is not None and not is_author:
            raise AuthorizationError("Agents never decide on other people's changes")
        if not is_author and not approver_kinds_covered(principal, cs):
            raise AuthorizationError(f"Needs one of: {', '.join(cs.approvers)} (or the author, to withdraw)")
        _check_comment(principal, cs, comment)
        cs.approvals.append(
            Approval(approver_id=principal.user_id, approver_name=principal.display_name, decision="reject", comment=comment or ("Withdrawn" if is_author else ""))
        )
        cs.status = "rejected"
        cs.decided_at = ts()
        self.ledger.save_change_set(cs)
        return cs

    def review_by_agent(self, change_id: str, principal: Principal, *, verdict: str, note: str, evidence: list[dict[str, str]], run_id: str | None) -> ChangeSet | None:
        """Leave an agent's opinion beside a waiting change, for the steward who decides. None if it already has one.

        It counts towards nothing. Reading and saving happen in one go, so a decision made meanwhile is never undone.
        """
        cs = self.get(change_id, principal)
        if not self.reviewable_by(principal, cs):
            raise NotFoundError(f"Change set not found: {change_id}")
        if any(r.agent_id == principal.agent_id for r in cs.agent_reviews):
            return None
        review = {"agent_id": principal.agent_id, "agent_name": principal.display_name, "verdict": verdict, "note": note, "evidence": evidence, "run_id": run_id}
        cs.agent_reviews.append(AgentReview.model_validate(review))
        self.ledger.save_change_set(cs)
        return cs

    def reviewable_by(self, principal: Principal, cs: ChangeSet) -> bool:
        """A waiting change that is wholly about what this agent looks after, and that somebody else made.

        Never one that crosses the barrier: whether that is allowed is for compliance alone.
        """
        if principal.agent_id is None or cs.status != "proposed" or not cs.items or "wall-crossing" in cs.rule_ids:
            return False
        if cs.by_agent:
            return False  # one agent vouching for another would look like a second pair of eyes
        return all(
            in_reach(principal, i.record_type, side) for i in cs.items for side in (i.before, i.after) if side is not None
        )

    async def _apply_item(self, item: ChangeItem, *, author: Principal, merger: Principal) -> None:
        store = self.store
        rt, op, p = item.record_type, item.op, item.payload
        # Privileged claim edits are applied with the approver's authority; personal records as the owner.
        applier = merger if merger.own_groups.intersection(item.steward_groups) else author
        if author.agent_id is not None:
            # An agent has no authority to lend. A steward has approved and still is one (_drop_lapsed_approvals),
            # though the last to approve may be someone else
            applier = merger.model_copy(update={"groups": merger.groups | set(item.steward_groups)})
        if rt == "entity":
            holder = await store.get_entity_raw(p["canonical_key"])
            if holder is not None and holder.entity_id != p["entity_id"]:
                raise ValidationError("This page cannot be saved under this key")
            await store.upsert_entity(Entity.model_validate({**p, "updated_at": ts()}))
        elif rt == "knowledge_item":
            await store.upsert_knowledge_item(KnowledgeItem.model_validate({**p, "recorded_at": ts()}))
        elif rt == "topic" and op == "patch":
            body = {k: v for k, v in p.items() if k != "topic_id"}
            await store.update_topic(item.record_id, TopicPatchInput.model_validate(body), principal=applier)
        elif rt == "topic":
            await store.upsert_topic(Topic.model_validate(p))
        elif rt == "vocab_term":
            await store.upsert_vocab_term(VocabTerm.model_validate(p))
        elif rt == "claim" and op == "claim_create":
            await store.write_claim(ClaimCreateInput.model_validate(p), principal=applier)
        elif rt == "claim" and op == "claim_update":
            body = dict(p)
            claim_id = body.pop("claim_id")
            body["force_supersede"] = True
            patch, existing = ClaimUpdateInput.model_validate(body), await store.get_claim_raw(claim_id)
            history = self.ledger.list_versions("claim", claim_slot_id(existing)) if existing is not None else []
            await store.update_claim(
                claim_id, patch, principal=applier, provenance=provenance_after(existing, patch, history) if existing is not None else None
            )
        elif rt == "memory" and op == "upsert":
            await store.upsert_memory(MemoryUpsertInput.model_validate(p), principal=author)
        elif rt == "memory" and op == "delete":
            await store.delete_memory(item.record_id, principal=author)
        elif rt == "watchlist":
            await store.put_watchlist(WatchlistUpdateInput.model_validate(p), principal=author)
        else:  # pragma: no cover
            raise ValidationError(f"Cannot apply {rt}/{op}")

    async def _merge(self, cs: ChangeSet, *, merger: Principal) -> ChangeSet:
        author = _principal_from(cs.author) or merger
        async with self._merge_lock:
            # Optimistic concurrency: every record must still be at the version the change was based on
            stale = []
            slugs = {t.slug: t.topic_id for t in await self.store.all_topics()} if any(i.record_type == "topic" for i in cs.items) else {}
            for item in cs.items:
                if not item.record_id:
                    continue
                latest = self.ledger.latest_version(item.record_type, item.record_id)
                now_no = latest.version_no if latest else None
                taken = now_no is not None and item.base_version is None and item.record_type in ("entity", "knowledge_item", "topic")
                if item.record_type == "topic" and item.op == "upsert" and item.after:
                    taken = taken or slugs.setdefault(item.after["slug"], item.record_id) != item.record_id
                if taken:
                    cs.status = "conflict"
                    cs.error = "This cannot be saved under this id"
                    self.ledger.save_change_set(cs)
                    raise OptimisticConcurrencyError(cs.error)
                if now_no != item.base_version:
                    stale.append(f"{item.record_type} {item.label or item.record_id} (v{item.base_version} -> v{now_no})")
            if stale:
                cs.status = "conflict"
                cs.error = "Changed since proposed: " + "; ".join(stale)
                self.ledger.save_change_set(cs)
                raise OptimisticConcurrencyError(cs.error)
            for item in cs.items:
                if item.record_type != "entity" or item.base_version is not None or not item.after:
                    continue
                other = await already_added(self.store, Entity.model_validate(item.after), merger)
                if other is not None:
                    cs.status = "conflict"
                    cs.error = f"{other.display_name} was added while this was waiting. Send it again to add to that page"
                    self.ledger.save_change_set(cs)
                    raise OptimisticConcurrencyError(cs.error)
            token = active_change.set(ActiveChange(cs.change_id))
            try:
                for item in cs.items:
                    await self._apply_item(item, author=author, merger=merger)
                    if item.record_id:
                        latest = self.ledger.latest_version(item.record_type, item.record_id)
                        item.applied_version = latest.version_no if latest and latest.change_id == cs.change_id else None
            except Exception as exc:
                # Items applied before the failure stay applied and are visible in history under this
                # change set (prototype: not one transaction across stores; see ADR-007).
                cs.status = "failed"
                cs.error = f"{type(exc).__name__}: {exc}"
                self.ledger.save_change_set(cs)
                raise
            finally:
                active_change.reset(token)
            cs.status = "merged"
            cs.merged_at = ts()
            cs.merged_by = merger.user_id
            cs.decided_at = cs.decided_at or cs.merged_at
            self.ledger.save_change_set(cs)
            if cs.reverts_change_id:
                original = self.ledger.get_change_set(cs.reverts_change_id)
                if original is not None:
                    original.reverted_by_change_id = cs.change_id
                    self.ledger.save_change_set(original)
        return cs

    # ------------------------------------------------------------------
    # Revert
    # ------------------------------------------------------------------

    def _version_before(self, record_type: str, record_id: str, version_no: int) -> VersionRecord | None:
        """The version before this one. Numbers can have gaps where one claim history was split in two."""
        earlier = [v for v in self.ledger.list_versions(record_type, record_id) if v.version_no < version_no]
        return earlier[-1] if earlier else None

    def _inverse_item(self, v: VersionRecord) -> ChangeItemInput:
        latest = self.ledger.latest_version(v.record_type, v.record_id)
        if latest is None or latest.version_no != v.version_no:
            raise OptimisticConcurrencyError(
                f"{v.record_type} {v.label or v.record_id} has changed since (now v{latest.version_no if latest else 0}); "
                "revert the later change first or edit it directly"
            )
        prev = self._version_before(v.record_type, v.record_id, v.version_no)
        rt = v.record_type
        if rt in ("entity", "topic", "knowledge_item"):
            if prev is None or prev.payload is None:
                if rt == "knowledge_item":
                    raise ValidationError("Reverting the creation of a note is not supported yet; archive it instead")
                return ChangeItemInput(record_type=rt, op="upsert", record_id=v.record_id, payload={**(v.payload or {}), "status": "archived"})  # type: ignore[arg-type]
            return ChangeItemInput(record_type=rt, op="upsert", record_id=v.record_id, payload=dict(prev.payload))  # type: ignore[arg-type]
        if rt == "vocab_term":
            # Undoing a new term deprecates it; anything else restores the previous version
            if prev is None or prev.payload is None:
                return ChangeItemInput(record_type=rt, op="upsert", record_id=v.record_id, payload={**(v.payload or {}), "status": "deprecated"})  # type: ignore[arg-type]
            return ChangeItemInput(record_type=rt, op="upsert", record_id=v.record_id, payload=dict(prev.payload))  # type: ignore[arg-type]
        if rt == "claim":
            current = Claim.model_validate(v.payload)
            if prev is None or prev.payload is None:
                return ChangeItemInput(record_type="claim", op="claim_update", payload={"claim_id": current.claim_id, "epistemic_status": "revoked", "rationale": "revert"})
            old = prev.payload
            return ChangeItemInput(
                record_type="claim",
                op="claim_update",
                payload={
                    "claim_id": current.claim_id,
                    "object_value": old.get("object_value"),
                    "epistemic_status": old.get("epistemic_status"),
                    "valid_from": old.get("valid_from"),
                    "valid_to": old.get("valid_to"),
                    "is_mandatory": old.get("is_mandatory"),
                    "facets": old.get("facets"),
                    "rationale": "revert",
                },
            )
        if rt == "memory":
            if v.payload is None:  # revert a deletion
                return ChangeItemInput(record_type="memory", op="upsert", record_id=v.record_id, payload=dict(prev.payload or {}) if prev else {})
            if prev is None or prev.payload is None:
                return ChangeItemInput(record_type="memory", op="delete", record_id=v.record_id)
            return ChangeItemInput(record_type="memory", op="upsert", record_id=v.record_id, payload=dict(prev.payload))
        if rt == "watchlist":
            payload = dict(prev.payload) if prev and prev.payload else {"entity_ids": [], "topic_ids": [], "source_ids": []}
            return ChangeItemInput(record_type="watchlist", op="upsert", record_id=v.record_id, payload=payload)
        raise ValidationError(f"Cannot revert {rt}")

    async def revert(self, change_id: str, principal: Principal, reason: str = "") -> ChangeSet:
        if principal.agent_id is not None:
            raise AuthorizationError("Agents cannot undo changes")
        original = self.get(change_id, principal)
        if original.status != "merged":
            raise ValidationError("Only merged change sets can be reverted")
        if original.reverted_by_change_id:
            raise ValidationError(f"Already reverted by {original.reverted_by_change_id}")
        versions = self.ledger.versions_for_change(change_id)
        if not versions:
            raise ValidationError("This change set recorded no versions to revert")
        latest_per_record: dict[tuple[str, str], VersionRecord] = {}
        explicit_terms = {i.record_id for i in original.items if i.record_type == "vocab_term"}
        for v in versions:
            # A term first seen in the data was registered as "proposed" as a side effect. Undoing the data
            # leaves the term registered (other records may use it), so a steward can revert their own unit's
            # change without a vocabulary steward.
            if v.record_type == "vocab_term" and v.record_id not in explicit_terms and v.version_no == 1:
                continue
            latest_per_record[(v.record_type, v.record_id)] = v
        if not latest_per_record:
            raise ValidationError("This change set recorded no versions to revert")
        items = [await self._still_fileable(self._inverse_item(v)) for v in latest_per_record.values()]
        return await self.propose(
            title=f"Revert: {original.title}",
            reason=reason or f"Revert {change_id}",
            items=items,
            principal=principal,
            kind="revert",
            reverts_change_id=change_id,
        )

    # ------------------------------------------------------------------
    # History and diffs
    # ------------------------------------------------------------------

    def _visible_versions(self, record_type: str, record_id: str, principal: Principal) -> list[VersionRecord]:
        versions = self.ledger.list_versions(record_type, record_id)
        if not versions:
            raise NotFoundError(f"No history for {record_type} {record_id}")
        current = versions[-1]
        visible = [v for v in versions if self._visible(principal, v, current)]
        if not visible:
            raise NotFoundError(f"No history for {record_type} {record_id}")
        return visible

    def history(self, record_type: str, record_id: str, principal: Principal) -> dict[str, Any]:
        visible = self._visible_versions(record_type, record_id, principal)
        change_cache: dict[str, ChangeSet | None] = {}

        def _cs(cid: str) -> ChangeSet | None:
            if cid not in change_cache:
                change_cache[cid] = self.ledger.get_change_set(cid)
            return change_cache[cid]

        latest_no = self.ledger.latest_version(record_type, record_id).version_no  # type: ignore[union-attr]
        out_versions = []
        for v in reversed(visible):
            cs = _cs(v.change_id)
            out_versions.append(
                {
                    "version_no": v.version_no,
                    "op": v.op,
                    "recorded_at": v.recorded_at,
                    "label": v.label,
                    "change_id": v.change_id,
                    "title": cs.title if cs else "",
                    "reason": cs.reason if cs else "",
                    "author_id": cs.author_id if cs else "system",
                    "author_name": cs.author_name if cs else "",
                    "source": cs.source if cs else "system",
                    "agent_id": cs.agent_id if cs else None,
                    "run_id": cs.run_id if cs else None,
                    "kind": cs.kind if cs else "direct",
                    "approvals": [a.model_dump() for a in cs.approvals] if cs else [],
                    "reverted_by_change_id": cs.reverted_by_change_id if cs else None,
                    "reverts_change_id": cs.reverts_change_id if cs else None,
                    "is_head": v.version_no == latest_no,
                }
            )
        proposals = []
        for cs in self.ledger.change_sets_for_record(record_type, record_id):
            if cs.status not in ("proposed", "rejected", "conflict") or cs.implicit:
                continue
            if not self.can_view_change_set(principal, cs):
                continue
            base = next((i.base_version for i in cs.items if i.record_id == record_id), None)
            proposals.append(
                {
                    "change_id": cs.change_id,
                    "title": cs.title,
                    "status": cs.status,
                    "base_version": base,
                    "author_name": cs.author_name,
                    "source": cs.source,
                    "created_at": cs.created_at,
                    "approvers": cs.approvers,
                    "approvals": [a.model_dump() for a in cs.approvals],
                }
            )
        return {
            "record_type": record_type,
            "record_id": record_id,
            "label": visible[-1].label,
            "head_version": visible[-1].version_no if visible[-1].version_no == latest_no else None,
            "versions": out_versions,
            "proposals": proposals,
        }

    def get_version(self, record_type: str, record_id: str, version_no: int, principal: Principal) -> dict[str, Any]:
        current = self.ledger.latest_version(record_type, record_id)
        v = self.ledger.get_version(record_type, record_id, version_no)
        if v is None or not self._visible(principal, v, current):
            raise NotFoundError(f"Version not found: {record_type} {record_id} v{version_no}")
        body = v.model_dump(mode="json", exclude={"read_acl_groups", "owner_user_id", "content_hash"})
        body["payload"] = sanitize_payload(self.policy, principal, v)
        return body

    def diff(self, record_type: str, record_id: str, from_no: int | None, to_no: int | None, principal: Principal) -> dict[str, Any]:
        current = self.ledger.latest_version(record_type, record_id)
        if current is None:
            raise NotFoundError(f"No history for {record_type} {record_id}")
        to_no = to_no or current.version_no
        if from_no is None:
            earlier = self._version_before(record_type, record_id, to_no)
            from_no = earlier.version_no if earlier else 0
        b = self.ledger.get_version(record_type, record_id, from_no) if from_no >= 1 else None
        a = self.ledger.get_version(record_type, record_id, to_no)
        if a is None or not self._visible(principal, a, current):
            raise NotFoundError(f"No history for {record_type} {record_id}")
        restricted = b is not None and not self._visible(principal, b, current)
        before = None if (b is None or restricted) else sanitize_payload(self.policy, principal, b)
        after = sanitize_payload(self.policy, principal, a)
        return {
            "record_type": record_type,
            "record_id": record_id,
            "from_version": from_no if b is not None else None,
            "to_version": to_no,
            "restricted": restricted,
            "message": "Changed, details restricted" if restricted else None,
            "changes": [] if restricted else field_changes(before, after),
            "redline": [] if restricted else record_redline(record_type, before, after),
            "text_field": TEXT_FIELD.get(record_type),
        }

    def subject_claim_slots(self, subject_id: str, principal: Principal) -> list[dict[str, Any]]:
        """Claim histories about one entity (each slot is one evolving piece of context)."""
        out = []
        for v in self.ledger.latest_versions_with_prefix("claim", f"{subject_id}|"):
            if can_view_version(self.policy, principal, v):
                out.append({"record_id": v.record_id, "label": v.label, "version_no": v.version_no, "recorded_at": v.recorded_at})
        return sorted(out, key=lambda s: s["label"])

