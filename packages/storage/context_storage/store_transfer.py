"""Whole-store export and import, and the check for changed evidence files."""

from __future__ import annotations

import json
from typing import Any

from context_core.compression import format_utc, utc_now
from context_core.models import (
    ConflictSet,
    ContextAssemblyReceipt,
    PolicyEpochState,
    StalenessReport,
    WatchlistRecord,
)
from context_core.policy import sanitize_uri_secrets
from sqlalchemy import delete, select

from context_storage._store_common import compute_sha_staleness
from context_storage.store_base import StoreBase
from context_storage.store_schema import (
    t_claims,
    t_conflict_set_members,
    t_conflict_sets,
    t_coverages,
    t_entities,
    t_entity_identifiers,
    t_entity_lineage_events,
    t_knowledge_items,
    t_personal_memories,
    t_personal_watchlists,
    t_positions,
    t_receipts,
    t_revoked_principals,
    t_skill_bindings,
    t_system_epochs,
    t_topic_attachments,
    t_topics,
    t_vocab_terms,
)


class StateTransfer(StoreBase):
    """Whole-store export and import, and the check for changed evidence files."""

    async def diff_staleness(self, *, wall_side: str | None = None) -> StalenessReport:
        await self._ensure_init()
        async with self._engine.connect() as conn:
            claim_rows = (await conn.execute(select(t_claims))).fetchall()
            ki_rows = (await conn.execute(select(t_knowledge_items))).fetchall()
        claims = [self._row_to_claim(r) for r in claim_rows]
        items = [self._row_to_knowledge_item(r) for r in ki_rows]
        return compute_sha_staleness(
            claims=claims, knowledge_items=items, base_dir=self.repo_root, wall_side=wall_side
        )

    async def is_empty(self) -> bool:
        """True when the store holds no entities and no claims (safe to seed)."""
        await self._ensure_init()
        async with self._engine.connect() as conn:
            if (await conn.execute(select(t_entities.c.entity_id).limit(1))).first() is not None:
                return False
            return (await conn.execute(select(t_claims.c.claim_id).limit(1))).first() is None

    async def export_state(self) -> dict[str, Any]:
        """Export complete unfiltered store state for snapshot compilation and runtime adapter swap."""
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.connect() as conn:
                vocab_terms = [self._row_to_term(r) for r in (await conn.execute(select(t_vocab_terms))).fetchall()]
                epoch_row = (
                    await conn.execute(select(t_system_epochs).where(t_system_epochs.c.id == 1))
                ).first()
                assert epoch_row is not None
                epochs = PolicyEpochState(
                    data_epoch=epoch_row.data_epoch,
                    policy_epoch=epoch_row.policy_epoch,
                    updated_at=epoch_row.updated_at,
                    last_reason=epoch_row.last_reason,
                    last_actor=epoch_row.last_actor,
                )
                entities = [self._row_to_entity(r) for r in (await conn.execute(select(t_entities))).fetchall()]
                identifiers = [
                    self._row_to_identifier(r) for r in (await conn.execute(select(t_entity_identifiers))).fetchall()
                ]
                lineage_events = [
                    self._row_to_lineage(r) for r in (await conn.execute(select(t_entity_lineage_events))).fetchall()
                ]
                positions = [self._row_to_position(r) for r in (await conn.execute(select(t_positions))).fetchall()]
                coverages = [self._row_to_coverage(r) for r in (await conn.execute(select(t_coverages))).fetchall()]
                skill_bindings = [
                    self._row_to_skill_binding(r) for r in (await conn.execute(select(t_skill_bindings))).fetchall()
                ]
                claims = [self._row_to_claim(r) for r in (await conn.execute(select(t_claims))).fetchall()]
                cs_rows = (await conn.execute(select(t_conflict_sets))).fetchall()
                m_rows = (await conn.execute(select(t_conflict_set_members))).fetchall()
                m_map: dict[str, list[str]] = {}
                for mr in m_rows:
                    m_map.setdefault(mr.conflict_set_id, []).append(mr.claim_id)
                conflict_sets = [
                    ConflictSet(
                        conflict_set_id=r.conflict_set_id,
                        subject_id=r.subject_id,
                        predicate=r.predicate,
                        context_purpose=r.context_purpose,
                        scope_type=r.scope_type,
                        scope_id=r.scope_id,
                        status=r.status,
                        claim_ids=m_map.get(r.conflict_set_id, []),
                        winning_claim_id=r.winning_claim_id,
                        resolution_rationale=r.resolution_rationale,
                        resolved_by=r.resolved_by,
                        resolved_at=r.resolved_at,
                        created_at=r.created_at,
                        summary=r.summary,
                    )
                    for r in cs_rows
                ]
                topics = [self._row_to_topic(r) for r in (await conn.execute(select(t_topics))).fetchall()]
                attachments = [
                    self._row_to_attachment(r) for r in (await conn.execute(select(t_topic_attachments))).fetchall()
                ]
                knowledge_items = [
                    self._row_to_knowledge_item(r) for r in (await conn.execute(select(t_knowledge_items))).fetchall()
                ]
                memories = [
                    self._row_to_memory(r) for r in (await conn.execute(select(t_personal_memories))).fetchall()
                ]
                watchlists = [
                    WatchlistRecord(
                        user_id=r.user_id,
                        entity_ids=json.loads(r.entity_ids_json),
                        topic_ids=json.loads(r.topic_ids_json),
                        source_ids=json.loads(r.source_ids_json),
                        updated_at=r.updated_at,
                    )
                    for r in (await conn.execute(select(t_personal_watchlists))).fetchall()
                ]
                revoked_principals = [
                    (r.user_id, r.reason)
                    for r in (await conn.execute(select(t_revoked_principals))).fetchall()
                ]
                receipts = [
                    ContextAssemblyReceipt.model_validate_json(r.payload_json)
                    for r in (await conn.execute(select(t_receipts))).fetchall()
                ]
        return {
            "epochs": epochs,
            "entities": entities,
            "identifiers": identifiers,
            "lineage_events": lineage_events,
            "positions": positions,
            "coverages": coverages,
            "skill_bindings": skill_bindings,
            "claims": claims,
            "conflict_sets": conflict_sets,
            "topics": topics,
            "topic_attachments": attachments,
            "knowledge_items": knowledge_items,
            "memories": memories,
            "watchlists": watchlists,
            "revoked_principals": revoked_principals,
            "receipts": receipts,
            "vocab_terms": vocab_terms,
        }

    async def import_state(self, state: dict[str, Any], *, reset_epochs: bool = False) -> None:
        """Import a complete domain state dictionary atomically (used by seeder & runtime adapter swap).

        api_tokens is deliberately neither exported (secrets) nor wiped here: tokens survive a re-import.
        """
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                for tbl in (
                    t_conflict_set_members,
                    t_conflict_sets,
                    t_claims,
                    t_topic_attachments,
                    t_topics,
                    t_knowledge_items,
                    t_personal_memories,
                    t_personal_watchlists,
                    t_skill_bindings,
                    t_coverages,
                    t_positions,
                    t_entity_lineage_events,
                    t_entity_identifiers,
                    t_entities,
                    t_revoked_principals,
                    t_receipts,
                ):
                    await conn.execute(delete(tbl))

                # Batched import: rows are collected per table and written with executemany in the
                # original table order, one round trip per 1,000 rows instead of one per row.
                # Entities, claims, conflict sets and topics were written with delete+insert helpers,
                # so a repeated id keeps the last record. Every other table was a plain INSERT, so a
                # repeated id still fails the whole import with IntegrityError (rows are kept apart).
                last_wins = {
                    t_entities,
                    t_claims,
                    t_conflict_sets,
                    t_conflict_set_members,
                    t_topics,
                }
                pending: dict[Any, dict[tuple[Any, ...], dict[str, Any]]] = {}

                def _add(table: Any, **row: Any) -> None:
                    rows = pending.setdefault(table, {})
                    pk = tuple(row.get(col.name) for col in table.primary_key.columns)
                    if table in last_wins:
                        rows.pop(pk, None)
                        rows[pk] = row
                    else:
                        rows[(len(rows), *pk)] = row

                acl_memo: dict[str, int] = {}
                for e in state.get("entities", []):
                    acl_id = await self._acl_set_id_conn(conn, e.wall_side, e.read_acl_groups, acl_memo)
                    _add(t_entities, **self._entity_row(e, acl_id))
                for ident in state.get("identifiers", []):
                    _add(
                        t_entity_identifiers,
                        id=ident.id,
                        entity_id=ident.entity_id,
                        scheme=ident.scheme,
                        identifier_value=ident.identifier_value,
                        authority=ident.authority,
                        is_primary=ident.is_primary,
                        valid_from=format_utc(ident.valid_from),
                        valid_to=format_utc(ident.valid_to),
                        recorded_at=format_utc(ident.recorded_at),
                        superseded_at=format_utc(ident.superseded_at),
                    )
                for ev in state.get("lineage_events", []):
                    _add(
                        t_entity_lineage_events,
                        event_id=ev.event_id,
                        source_entity_id=ev.source_entity_id,
                        target_entity_id=ev.target_entity_id,
                        event_type=ev.event_type,
                        effective_date=format_utc(ev.effective_date),
                        recorded_at=format_utc(ev.recorded_at),
                        summary=ev.summary,
                        evidence_uri=sanitize_uri_secrets(ev.evidence_uri),
                        evidence_acl_groups_json=json.dumps(ev.evidence_acl_groups),
                        wall_side=ev.wall_side.value,
                        read_acl_groups_json=json.dumps(ev.read_acl_groups),
                    )
                for pos in state.get("positions", []):
                    _add(
                        t_positions,
                        position_id=pos.position_id,
                        vehicle_entity_id=pos.vehicle_entity_id,
                        instrument_entity_id=pos.instrument_entity_id,
                        issuer_entity_id=pos.issuer_entity_id,
                        position_type=pos.position_type,
                        quantity=pos.quantity,
                        market_value=pos.market_value,
                        currency=pos.currency,
                        weight_bps=pos.weight_bps,
                        as_of_date=pos.as_of_date.isoformat(),
                        recorded_at=format_utc(pos.recorded_at),
                        source_system=pos.source_system,
                        wall_side=pos.wall_side.value,
                        read_acl_groups_json=json.dumps(pos.read_acl_groups),
                    )
                for cov in state.get("coverages", []):
                    _add(
                        t_coverages,
                        coverage_id=cov.coverage_id,
                        analyst_entity_id=cov.analyst_entity_id,
                        issuer_entity_id=cov.issuer_entity_id,
                        coverage_role=cov.coverage_role,
                        coverage_status=cov.coverage_status,
                        valid_from=format_utc(cov.valid_from),
                        valid_to=format_utc(cov.valid_to),
                        wall_side=cov.wall_side.value,
                        read_acl_groups_json=json.dumps(cov.read_acl_groups),
                    )
                for sb in state.get("skill_bindings", []):
                    _add(
                        t_skill_bindings,
                        binding_id=sb.binding_id,
                        skill_entity_id=sb.skill_entity_id,
                        target_entity_id=sb.target_entity_id,
                        mapping_purpose=sb.mapping_purpose,
                        read_mode=sb.read_mode,
                        required_predicates_json=json.dumps(sb.required_predicates),
                        active=sb.active,
                    )
                for c in state.get("claims", []):
                    acl_id = await self._acl_set_id_conn(conn, c.acl.wall_side, c.acl.read_acl_groups, acl_memo)
                    _add(t_claims, **self._claim_row(c, acl_id))
                for cs in state.get("conflict_sets", []):
                    _add(t_conflict_sets, **self._conflict_row(cs))
                    # A repeated conflict set replaces the earlier one's members (the old helper deleted them)
                    members = pending.setdefault(t_conflict_set_members, {})
                    for pk in [pk for pk in members if pk[0] == cs.conflict_set_id]:
                        del members[pk]
                    for cid in dict.fromkeys(cs.claim_ids):
                        _add(t_conflict_set_members, conflict_set_id=cs.conflict_set_id, claim_id=cid)
                for t in state.get("topics", []):
                    _add(t_topics, **self._topic_row(t))
                for att in state.get("topic_attachments", []):
                    _add(
                        t_topic_attachments,
                        attachment_id=att.attachment_id,
                        topic_id=att.topic_id,
                        target_type=att.target_type,
                        target_id=att.target_id,
                        attachment_source=att.attachment_source,
                        confidence=att.confidence,
                        wall_side=att.wall_side.value,
                        read_acl_groups_json=json.dumps(att.read_acl_groups),
                    )
                for ki in state.get("knowledge_items", []):
                    _add(
                        t_knowledge_items,
                        item_id=ki.item_id,
                        knowledge_kind=ki.knowledge_kind,
                        display_name=ki.display_name,
                        slug=ki.slug,
                        source_path=ki.source_path,
                        body_markdown=ki.body_markdown,
                        wall_side=ki.wall_side.value,
                        read_acl_groups_json=json.dumps(ki.read_acl_groups),
                        write_acl_groups_json=json.dumps(ki.write_acl_groups),
                        topics_json=json.dumps(ki.topics),
                        related_entities_json=json.dumps(ki.related_entities),
                        metadata_json=json.dumps(ki.metadata),
                        content_sha256=ki.content_sha256,
                        valid_from=format_utc(ki.valid_from),
                        recorded_at=format_utc(ki.recorded_at),
                        okf_version=ki.okf_version,
                    )
                for m in state.get("memories", []):
                    _add(
                        t_personal_memories,
                        memory_id=m.memory_id,
                        user_id=m.user_id,
                        scope_type=m.scope_type,
                        skill_id=m.skill_id,
                        key=m.key,
                        content=m.content,
                        tags_json=json.dumps(m.tags),
                        linked_entity_ids_json=json.dumps(m.linked_entity_ids),
                        linked_topic_ids_json=json.dumps(m.linked_topic_ids),
                        created_at=format_utc(m.created_at),
                        updated_at=format_utc(m.updated_at),
                        meta_json=self._memory_meta_json(m),
                    )
                for wl in state.get("watchlists", []):
                    _add(
                        t_personal_watchlists,
                        user_id=wl.user_id,
                        entity_ids_json=json.dumps(wl.entity_ids),
                        topic_ids_json=json.dumps(wl.topic_ids),
                        source_ids_json=json.dumps(wl.source_ids),
                        updated_at=format_utc(wl.updated_at),
                    )
                for uid, reason in state.get("revoked_principals", []):
                    _add(
                        t_revoked_principals,
                        user_id=uid,
                        reason=reason,
                        actor="system:import",
                        revoked_at=format_utc(utc_now()),
                    )
                for rcpt in state.get("receipts", []):
                    _add(
                        t_receipts,
                        receipt_id=rcpt.receipt_id,
                        principal_id=rcpt.principal_id,
                        payload_json=rcpt.model_dump_json(),
                        created_at=format_utc(rcpt.timestamp),
                    )

                for table, rows in pending.items():
                    batch = list(rows.values())
                    for n in range(0, len(batch), 1000):
                        await conn.execute(table.insert(), batch[n : n + 1000])
                epochs: PolicyEpochState | None = state.get("epochs")
                if epochs is not None and not reset_epochs:
                    await conn.execute(
                        t_system_epochs.update()
                        .where(t_system_epochs.c.id == 1)
                        .values(
                            data_epoch=epochs.data_epoch,
                            policy_epoch=epochs.policy_epoch,
                            updated_at=format_utc(epochs.updated_at),
                            last_reason=epochs.last_reason,
                            last_actor=epochs.last_actor,
                        )
                    )
                elif reset_epochs:
                    await conn.execute(
                        t_system_epochs.update()
                        .where(t_system_epochs.c.id == 1)
                        .values(
                            data_epoch=1,
                            policy_epoch=1,
                            updated_at=format_utc(utc_now()),
                            last_reason="seed",
                            last_actor="system:seed",
                        )
                    )
        await self._import_vocab_state(state)
