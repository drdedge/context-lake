"""StorePort decorator that records a version for every write (ADR-007).

Wraps any StorePort and appends the record's new state to
the version ledger after each successful write. Writes made while a change set is merging are filed
under that change set; any other write (the existing direct REST/MCP/agent paths) gets its own
implicit, already-merged change set so it still shows in history with its author and source.

Every other StorePort method passes straight through to the wrapped store. Anything that is not in the port is
refused, so no code comes to depend on one particular database.
"""

from __future__ import annotations

import uuid
from contextvars import ContextVar
from typing import Any, Awaitable, Callable

from context_core.content_checks import find_secrets, refuse_unclean
from context_core.evidence import provenance_after
from context_core.exceptions import NotFoundError, ValidationError
from context_core.filing import end_topic_viewing, open_topics
from context_core.models import (
    Claim,
    ClaimCreateInput,
    ClaimUpdateInput,
    ClaimWriteResult,
    ConflictResolutionInput,
    ConflictSet,
    Entity,
    KnowledgeItem,
    MemoryRecord,
    MemoryUpsertInput,
    Principal,
    Topic,
    TopicPatchInput,
    WatchlistRecord,
    WatchlistUpdateInput,
    Provenance,
)
from context_core.new_pages import guard_request
from context_core.versioning import (
    ChangeItem,
    ChangeItemInput,
    ChangeSet,
    VersionRecord,
    active_change,
    claim_slot_id,
    content_hash,
    current_attribution,
    record_label,
    ts,
    wall_value,
)

from context_core.ports import LedgerPort, StorePort, port_members
from context_core.vocabulary import VocabTerm

# The authenticated caller of the current request, set by the API's principal dependency so that
# writes made without a principal argument (topics, entities) are still attributed.
current_actor: ContextVar[Principal | None] = ContextVar("vc_current_actor", default=None)


# gate(title=..., items=..., principal=...) returns when auto-approved, or raises PendingApprovalError
DirectWriteGate = Callable[..., Awaitable[None]]


_PORT = port_members(StorePort)


def new_change_id() -> str:
    return f"cs-{uuid.uuid4().hex[:12]}"


class VersionedStore:
    """Transparent StorePort wrapper that keeps a version history in a ledger."""

    def __init__(self, inner: StorePort, ledger: LedgerPort) -> None:
        self._inner = inner
        self._ledger = ledger
        self._gate: DirectWriteGate | None = None

    def set_gate(self, gate: "DirectWriteGate | None") -> None:
        """Route direct writes through the approval rules (ChangeSetService.gate_direct_write)."""
        self._gate = gate

    def __getattr__(self, name: str) -> Any:
        if name in _PORT:
            return getattr(self._inner, name)
        raise AttributeError(f"{name!r} is not part of StorePort")

    # ------------------------------------------------------------------
    # Recording helpers
    # ------------------------------------------------------------------

    def _change_id_for(
        self, *, title: str, author: Principal | None, record_type: str, record_id: str, op: str, label: str
    ) -> str:
        active = active_change.get()
        if active is not None:
            return active.change_id
        actor = author or current_actor.get()
        attr = current_attribution.get()
        now = ts()
        cs = ChangeSet(
            change_id=new_change_id(),
            title=title,
            kind="direct",
            source=attr.source if attr else "system",
            agent_id=attr.agent_id if attr else None,
            run_id=attr.run_id if attr else None,
            author_id=actor.user_id if actor else "system",
            author_name=actor.display_name if actor else "System",
            status="merged",
            approval="auto",
            rule_ids=["direct-write"],
            implicit=True,
            created_at=now,
            decided_at=now,
            merged_at=now,
            merged_by=actor.user_id if actor else "system",
            items=[ChangeItem(record_type=record_type, op="upsert" if op != "delete" else "delete", record_id=record_id, label=label)],  # type: ignore[arg-type]
        )
        self._ledger.save_change_set(cs)
        return cs.change_id

    def _record(
        self,
        record_type: str,
        record_id: str,
        payload: dict[str, Any] | None,
        *,
        wall_side: str | None,
        read_acl: list[str] | None,
        owner: str | None = None,
        op: str | None = None,
        author: Principal | None = None,
        title: str,
    ) -> VersionRecord | None:
        latest = self._ledger.latest_version(record_type, record_id)
        digest = content_hash(payload)
        if payload is not None and latest is not None and latest.content_hash == digest:
            return latest  # no-op write
        if payload is None and (latest is None or latest.payload is None):
            return latest
        vop = op or ("create" if latest is None or latest.payload is None else "update")
        label = record_label(record_type, payload) or (latest.label if latest else record_id)
        change_id = self._change_id_for(
            title=title, author=author, record_type=record_type, record_id=record_id, op=vop, label=label
        )
        return self._ledger.append_version(
            VersionRecord(
                record_type=record_type,
                record_id=record_id,
                version_no=0,
                change_id=change_id,
                op=vop,  # type: ignore[arg-type]
                recorded_at=ts(),
                wall_side=wall_side,
                read_acl_groups=read_acl,
                owner_user_id=owner,
                label=label,
                payload=payload,
                content_hash=digest,
            )
        )

    def _record_entity(self, e: Entity, *, author: Principal | None = None, op: str | None = None) -> None:
        self._record(
            "entity", e.entity_id, e.model_dump(mode="json"), wall_side=wall_value(e.wall_side),
            read_acl=list(e.read_acl_groups), author=author, op=op, title=f"Update entity {e.display_name}",
        )

    def _record_item(self, k: KnowledgeItem, *, author: Principal | None = None, op: str | None = None) -> None:
        self._record(
            "knowledge_item", k.item_id, k.model_dump(mode="json"), wall_side=wall_value(k.wall_side),
            read_acl=list(k.read_acl_groups), author=author, op=op, title=f"Update note {k.display_name}",
        )

    def _record_topic(self, t: Topic, *, author: Principal | None = None, op: str | None = None) -> None:
        self._record(
            "topic", t.topic_id, t.model_dump(mode="json"), wall_side=None, read_acl=None,
            author=author, op=op, title=f"Update topic {t.pref_label}",
        )

    def _record_claim(self, c: Claim, *, author: Principal | None = None, op: str | None = None) -> None:
        self._record(
            "claim", claim_slot_id(c), c.model_dump(mode="json"), wall_side=wall_value(c.acl.wall_side),
            read_acl=list(c.acl.read_acl_groups), author=author, op=op,
            title=f"{c.predicate} on {c.subject_id}",
        )

    def _record_vocab_term(self, t: VocabTerm, *, author: Principal | None = None, op: str | None = None) -> None:
        self._record(
            "vocab_term", t.term_id, t.model_dump(mode="json"), wall_side=None, read_acl=None,
            author=author, op=op,
            title=f"Propose term {t.vocab}:{t.key}" if t.status == "proposed" else f"Update term {t.vocab}:{t.key}",
        )

    def _record_new_terms(self, author: Principal | None = None) -> None:
        """Record terms the store registered as proposed while handling the last write (ADR-008)."""
        for term in self._inner.drain_new_vocab_terms():
            self._record_vocab_term(term, author=author)

    def _record_memory(self, m: MemoryRecord, *, author: Principal | None = None, op: str | None = None) -> None:
        self._record(
            "memory", m.memory_id, m.model_dump(mode="json"), wall_side=None, read_acl=None,
            owner=m.user_id, author=author, op=op, title=f"Update memory {m.key}",
        )

    def _record_watchlist(self, w: WatchlistRecord, *, author: Principal | None = None, op: str | None = None) -> None:
        payload = w.model_dump(mode="json", exclude={"alerts"})
        self._record(
            "watchlist", w.user_id, payload, wall_side=None, read_acl=None, owner=w.user_id,
            author=author, op=op, title="Update watchlist",
        )

    async def _raw_claim(self, claim: Claim) -> Claim:
        return await self._inner.get_claim_raw(claim.claim_id) or claim

    # ------------------------------------------------------------------
    # Approval gate for direct writes
    # ------------------------------------------------------------------

    def _gated(self) -> bool:
        """Gate only writes made inside an API/MCP request, and never the writes of a merge itself."""
        return self._gate is not None and current_attribution.get() is not None and active_change.get() is None

    async def _authorize_claim(self, principal: Principal, *, subject: str, scope_type: str, status: str,
                               force_supersede: bool, is_mandatory: bool) -> None:
        """Run the store's own write check first, so a write the caller may not make still fails (403)
        rather than being parked as a proposal."""
        target = await self._inner.get_entity_raw(subject)
        if target is None:
            return  # the store raises its own NotFoundError
        eff = await self._inner.effective_principal(principal)
        if not eff.revoked and self._inner.policy.hides_entity(eff, target):
            raise NotFoundError(f"Subject entity not found: {subject}")
        self._inner.policy.authorize_write(
            eff, target_entity=target, scope_type=scope_type,
            epistemic_status=status, force_supersede=force_supersede, is_mandatory=is_mandatory,
        )

    # ------------------------------------------------------------------
    # Wrapped writes
    # ------------------------------------------------------------------

    async def upsert_entity(self, entity: Entity) -> Entity:
        result = await self._inner.upsert_entity(entity)
        self._record_entity(result)
        self._record_new_terms()
        return result

    async def upsert_vocab_term(self, term: VocabTerm) -> VocabTerm:
        actor = current_actor.get()
        if self._gated() and actor is not None:
            assert self._gate is not None
            await self._gate(
                title=f"Term: {term.vocab}:{term.key}",
                items=[ChangeItemInput(record_type="vocab_term", op="upsert", record_id=term.term_id, payload=term.model_dump(mode="json"))],
                principal=actor,
            )
        result = await self._inner.upsert_vocab_term(term)
        self._record_vocab_term(result, author=actor)
        return result

    async def upsert_identifier(self, ident: Any) -> Any:
        result = await self._inner.upsert_identifier(ident)
        self._record_new_terms()
        return result

    async def add_lineage_event(self, event: Any) -> Any:
        result = await self._inner.add_lineage_event(event)
        self._record_new_terms()
        return result

    async def upsert_position(self, pos: Any) -> Any:
        result = await self._inner.upsert_position(pos)
        self._record_new_terms()
        return result

    async def upsert_coverage(self, cov: Any) -> Any:
        result = await self._inner.upsert_coverage(cov)
        self._record_new_terms()
        return result

    async def upsert_knowledge_item(self, item: KnowledgeItem) -> KnowledgeItem:
        result = await self._inner.upsert_knowledge_item(item)
        self._record_item(result)
        return result

    async def list_topics(self, *, principal: Principal, include_archived: bool = False) -> list[Topic]:
        """The topics whose names this person may see, whichever database is underneath."""
        # Archived ones too: a page can sit in a topic whose parent was archived
        found = await self._inner.list_topics(principal=principal, include_archived=True)
        shown = await open_topics(self._inner, self._ledger, found, principal)
        return shown if include_archived else [t for t in shown if t.status != "archived"]

    async def upsert_topic(self, topic: Topic) -> Topic:
        actor = current_actor.get()
        if self._gated() and actor is not None:
            assert self._gate is not None
            await self._gate(
                title=f"Topic: {topic.pref_label}",
                items=[ChangeItemInput(record_type="topic", op="upsert", record_id=topic.topic_id, payload=topic.model_dump(mode="json"))],
                principal=actor,
            )
        result = await self._inner.upsert_topic(topic)
        self._record_topic(result)
        await self._end_viewing_if_retired(result, actor)
        return result

    async def update_topic(self, topic_id: str, patch: TopicPatchInput, *, principal: Principal) -> Topic:
        if self._gated():
            assert self._gate is not None
            await self._gate(
                title=f"Edit topic {topic_id}",
                items=[ChangeItemInput(record_type="topic", op="patch", record_id=topic_id, payload=patch.model_dump(mode="json", exclude_none=True))],
                principal=principal,
            )
        result = await self._inner.update_topic(topic_id, patch, principal=principal)
        self._record_topic(result, author=principal)
        await self._end_viewing_if_retired(result, principal)
        return result

    async def _end_viewing_if_retired(self, topic: Topic, by: Principal | None) -> None:
        """End what was shared through a topic that is no longer used, so bringing it back does not share it again."""
        if topic.status == "archived":
            await end_topic_viewing(self._inner, {topic.topic_id}, ended_by=by.user_id if by else "system:topic-retired")

    async def seed_claim_raw(self, claim: Claim) -> Claim:
        result = await self._inner.seed_claim_raw(claim)
        self._record_claim(result, op="baseline")
        self._record_new_terms()
        return result

    async def write_claim(self, payload: ClaimCreateInput, *, principal: Principal) -> ClaimWriteResult:
        guard_request(payload.predicate)
        if current_attribution.get() is not None:
            # The server names claims made in a request, or one could be written over another
            payload = payload.model_copy(update={"claim_id": None})
        if self._gated():
            assert self._gate is not None
            await self._authorize_claim(
                principal, subject=payload.subject_id or payload.subject_canonical_key or "",
                scope_type=payload.scope_type, status=payload.epistemic_status,
                force_supersede=payload.force_supersede, is_mandatory=payload.is_mandatory,
            )
            await self._gate(
                title=f"New claim: {payload.predicate}",
                items=[ChangeItemInput(record_type="claim", op="claim_create", payload=payload.model_dump(mode="json", exclude={"expected_data_epoch"}))],
                principal=principal,
            )
        result = await self._inner.write_claim(payload, principal=principal)
        self._record_claim(await self._raw_claim(result.claim), author=principal)
        self._record_new_terms(author=principal)
        return result

    async def update_claim(
        self, claim_id: str, patch: ClaimUpdateInput, *, principal: Principal, provenance: Provenance | None = None
    ) -> ClaimWriteResult:
        existing = await self._inner.get_claim_raw(claim_id)
        if existing is not None and self._inner.policy.can_read_claim(await self._inner.effective_principal(principal), existing):
            guard_request(existing.predicate, patch)
            if self._gated():
                assert self._gate is not None
                await self._authorize_claim(
                    principal, subject=existing.subject_id, scope_type=existing.scope_type,
                    status=patch.epistemic_status or existing.epistemic_status,
                    force_supersede=patch.force_supersede,
                    is_mandatory=patch.is_mandatory if patch.is_mandatory is not None else existing.is_mandatory,
                )
                await self._gate(
                    title=f"Edit claim: {existing.predicate}",
                    items=[ChangeItemInput(record_type="claim", op="claim_update", record_id=claim_id,
                                           payload={"claim_id": claim_id, **patch.model_dump(mode="json", exclude_none=True, exclude={"expected_data_epoch"})})],
                    principal=principal,
                )
        if provenance is None and existing is not None:
            provenance = provenance_after(existing, patch, self._ledger.list_versions("claim", claim_slot_id(existing)))
        result = await self._inner.update_claim(claim_id, patch, principal=principal, provenance=provenance)
        self._record_claim(await self._raw_claim(result.claim), author=principal, op="update")
        self._record_new_terms(author=principal)
        return result

    async def resolve_conflict(
        self, resolution: ConflictResolutionInput, *, principal: Principal
    ) -> ConflictSet:
        refuse_unclean(resolution.replacement_object_value)
        # The rationale explains the choice and may name its evidence (a side letter, say), but never a secret.
        if secrets := find_secrets(resolution.rationale):
            raise ValidationError("Content check failed: " + "; ".join(secrets))
        result = await self._inner.resolve_conflict(resolution, principal=principal)
        if result.winning_claim_id:
            winner = await self._inner.get_claim_raw(result.winning_claim_id)
            if winner is not None:
                self._record_claim(winner, author=principal, op="update")
        return result

    async def seed_memory_raw(self, memory: MemoryRecord) -> MemoryRecord:
        result = await self._inner.seed_memory_raw(memory)
        self._record_memory(result, op="baseline")
        return result

    async def upsert_memory(self, record: MemoryUpsertInput, *, principal: Principal) -> MemoryRecord:
        # Every way of saving a note comes through here. History keeps old wording, so a secret must not get in at all.
        if secrets := [r for text in (record.key, record.content, record.description) for r in find_secrets(text or "")]:
            raise ValidationError("; ".join(dict.fromkeys(secrets)))
        result = await self._inner.upsert_memory(record, principal=principal)
        self._record_memory(result, author=principal)
        return result

    async def delete_memory(self, memory_id: str, *, principal: Principal) -> bool:
        deleted = await self._inner.delete_memory(memory_id, principal=principal)
        if deleted:
            self._record(
                "memory", memory_id, None, wall_side=None, read_acl=None, owner=principal.user_id,
                op="delete", author=principal, title="Delete memory",
            )
        return deleted

    async def seed_watchlist_raw(self, wl: WatchlistRecord) -> WatchlistRecord:
        result = await self._inner.seed_watchlist_raw(wl)
        self._record_watchlist(result, op="baseline")
        return result

    async def put_watchlist(self, watchlist: WatchlistUpdateInput, *, principal: Principal) -> WatchlistRecord:
        result = await self._inner.put_watchlist(watchlist, principal=principal)
        self._record_watchlist(result, author=principal)
        return result

    @staticmethod
    def _describe(record_type: str, rec: Any) -> tuple[str, dict[str, Any], str | None, list[str] | None, str | None]:
        """(record_id, payload, wall_side, read_acl, owner) for a domain record."""
        if record_type == "entity":
            return rec.entity_id, rec.model_dump(mode="json"), wall_value(rec.wall_side), list(rec.read_acl_groups), None
        if record_type == "knowledge_item":
            return rec.item_id, rec.model_dump(mode="json"), wall_value(rec.wall_side), list(rec.read_acl_groups), None
        if record_type == "topic":
            return rec.topic_id, rec.model_dump(mode="json"), None, None, None
        if record_type == "claim":
            return claim_slot_id(rec), rec.model_dump(mode="json"), wall_value(rec.acl.wall_side), list(rec.acl.read_acl_groups), None
        if record_type == "memory":
            return rec.memory_id, rec.model_dump(mode="json"), None, None, rec.user_id
        if record_type == "watchlist":
            return rec.user_id, rec.model_dump(mode="json", exclude={"alerts"}), None, None, rec.user_id
        if record_type == "vocab_term":
            return rec.term_id, rec.model_dump(mode="json"), None, None, None
        raise ValueError(record_type)

    async def import_state(self, state: dict[str, Any], *, reset_epochs: bool = False) -> None:
        """Bulk import (seeding, adapter swap). Records a version only where the ledger differs.

        Written to the ledger in one transaction, so seeding thousands of records stays fast.
        """
        await self._inner.import_state(state, reset_epochs=reset_epochs)
        sources = {
            "entity": state.get("entities", []),
            "knowledge_item": state.get("knowledge_items", []),
            "topic": state.get("topics", []),
            "memory": state.get("memories", []),
            "watchlist": state.get("watchlists", []),
            "claim": state.get("claims", []),
            # Every term after the import: the defaults, imported terms and terms proposed for
            # values first seen in this import
            "vocab_term": await self._inner.list_vocab_terms(),
        }
        self._inner.drain_new_vocab_terms()  # already in the sources above
        if not any(sources.values()):
            return
        first_time = not any(self._ledger.latest_hashes(rt) for rt in sources)
        op = "baseline" if first_time else "import"
        cs_id = new_change_id()
        now = ts()
        versions: list[VersionRecord] = []
        for rt, records in sources.items():
            if first_time:
                seen_latest: dict[str, str | None] = {}
                seen_any: set[tuple[str, str | None]] = set()
            elif rt == "claim":
                seen_latest, seen_any = {}, self._ledger.all_hashes("claim")
            else:
                seen_latest, seen_any = self._ledger.latest_hashes(rt), set()
            for rec in records:
                rid, payload, wall, acl, owner = self._describe(rt, rec)
                digest = content_hash(payload)
                if (rid, digest) in seen_any or (rid in seen_latest and seen_latest[rid] == digest):
                    continue
                if rt == "claim":
                    seen_any.add((rid, digest))
                else:
                    seen_latest[rid] = digest
                versions.append(
                    VersionRecord(
                        record_type=rt, record_id=rid, version_no=0, change_id=cs_id, op=op, recorded_at=now,  # type: ignore[arg-type]
                        wall_side=wall, read_acl_groups=acl, owner_user_id=owner,
                        label=record_label(rt, payload), payload=payload, content_hash=digest,
                    )
                )
        if not versions:
            return
        actor = current_actor.get()
        self._ledger.save_change_set(
            ChangeSet(
                change_id=cs_id,
                title="Initial import (baseline)" if first_time else "Import",
                kind="import",
                source="import",
                author_id=actor.user_id if actor else "system",
                author_name=actor.display_name if actor else "System",
                status="merged",
                approval="auto",
                rule_ids=["import"],
                implicit=True,
                created_at=now,
                decided_at=now,
                merged_at=now,
                merged_by=actor.user_id if actor else "system",
            )
        )
        self._ledger.append_versions(versions)


__all__ = ["VersionedStore", "current_actor", "new_change_id"]
