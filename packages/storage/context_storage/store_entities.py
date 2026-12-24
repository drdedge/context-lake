"""Entities and what hangs off them: identifiers, lineage, positions, coverage and skill bindings."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from typing import Any, Sequence

from context_core.bitemporal import is_identifier_visible
from context_core.compression import format_utc
from context_core.models import (
    Coverage,
    Entity,
    EntityIdentifier,
    EntityLineageEvent,
    Position,
    Principal,
    SkillBinding,
    WallSide,
    clone_model,
)
from context_core.policy import sanitize_uri_secrets
from sqlalchemy import delete, select

from context_storage._store_common import topic_subtree, without_filing
from context_storage.store_base import StoreBase
from context_storage.store_schema import (
    t_claims,
    t_coverages,
    t_entities,
    t_entity_identifiers,
    t_entity_lineage_events,
    t_positions,
    t_skill_bindings,
    t_topic_attachments,
    t_topics,
)

#: The same order from every database: the main identifier of an entity first, then the oldest.
_IDENTIFIER_ORDER = (t_entity_identifiers.c.is_primary.desc(), t_entity_identifiers.c.recorded_at, t_entity_identifiers.c.id)


class EntityRecords(StoreBase):
    """Entities and what hangs off them: identifiers, lineage, positions, coverage and skill bindings."""

    @staticmethod
    def _row_to_entity(row: Any) -> Entity:
        return Entity(
            entity_id=row.entity_id,
            entity_type=row.entity_type,
            canonical_key=row.canonical_key,
            display_name=row.display_name,
            aliases=json.loads(row.aliases_json),
            description=row.description,
            owner_group=row.owner_group,
            wall_side=WallSide(row.wall_side),
            read_acl_groups=json.loads(row.read_acl_groups_json),
            write_acl_groups=json.loads(row.write_acl_groups_json),
            attributes=json.loads(row.attributes_json),
            status=row.status,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _row_to_identifier(row: Any) -> EntityIdentifier:
        return EntityIdentifier(
            id=row.id,
            entity_id=row.entity_id,
            scheme=row.scheme,
            identifier_value=row.identifier_value,
            authority=row.authority,
            is_primary=bool(row.is_primary),
            valid_from=row.valid_from,
            valid_to=row.valid_to,
            recorded_at=row.recorded_at,
            superseded_at=row.superseded_at,
        )

    @staticmethod
    def _row_to_lineage(row: Any) -> EntityLineageEvent:
        return EntityLineageEvent(
            event_id=row.event_id,
            source_entity_id=row.source_entity_id,
            target_entity_id=row.target_entity_id,
            event_type=row.event_type,
            effective_date=row.effective_date,
            recorded_at=row.recorded_at,
            summary=row.summary,
            evidence_uri=row.evidence_uri,
            evidence_acl_groups=json.loads(row.evidence_acl_groups_json),
            wall_side=WallSide(row.wall_side),
            read_acl_groups=json.loads(row.read_acl_groups_json),
        )

    @staticmethod
    def _row_to_position(row: Any) -> Position:
        return Position(
            position_id=row.position_id,
            vehicle_entity_id=row.vehicle_entity_id,
            instrument_entity_id=row.instrument_entity_id,
            issuer_entity_id=row.issuer_entity_id,
            position_type=row.position_type,
            quantity=row.quantity,
            market_value=row.market_value,
            currency=row.currency,
            weight_bps=row.weight_bps,
            as_of_date=date.fromisoformat(row.as_of_date),
            recorded_at=row.recorded_at,
            source_system=row.source_system,
            wall_side=WallSide(row.wall_side),
            read_acl_groups=json.loads(row.read_acl_groups_json),
        )

    @staticmethod
    def _row_to_coverage(row: Any) -> Coverage:
        return Coverage(
            coverage_id=row.coverage_id,
            analyst_entity_id=row.analyst_entity_id,
            issuer_entity_id=row.issuer_entity_id,
            coverage_role=row.coverage_role,
            coverage_status=row.coverage_status,
            valid_from=row.valid_from,
            valid_to=row.valid_to,
            wall_side=WallSide(row.wall_side),
            read_acl_groups=json.loads(row.read_acl_groups_json),
        )

    @staticmethod
    def _row_to_skill_binding(row: Any) -> SkillBinding:
        return SkillBinding(
            binding_id=row.binding_id,
            skill_entity_id=row.skill_entity_id,
            target_entity_id=row.target_entity_id,
            mapping_purpose=row.mapping_purpose,
            read_mode=row.read_mode,
            required_predicates=json.loads(row.required_predicates_json),
            active=bool(row.active),
        )

    @staticmethod
    def _entity_row(entity: Entity, acl_set_id: int | None = None) -> dict[str, Any]:
        return dict(
            acl_set_id=acl_set_id,
            entity_id=entity.entity_id,
            entity_type=entity.entity_type,
            canonical_key=entity.canonical_key,
            display_name=entity.display_name,
            aliases_json=json.dumps(entity.aliases),
            description=entity.description,
            owner_group=entity.owner_group,
            wall_side=entity.wall_side.value,
            read_acl_groups_json=json.dumps(entity.read_acl_groups),
            write_acl_groups_json=json.dumps(entity.write_acl_groups),
            attributes_json=json.dumps(entity.attributes),
            status=entity.status,
            created_at=format_utc(entity.created_at),
            updated_at=format_utc(entity.updated_at),
        )

    async def _upsert_entity_conn(self, conn: Any, entity: Entity) -> None:
        await conn.execute(delete(t_entities).where(t_entities.c.entity_id == entity.entity_id))
        acl_id = await self._acl_set_id_conn(conn, entity.wall_side, entity.read_acl_groups)
        await conn.execute(t_entities.insert().values(**self._entity_row(entity, acl_id)))
        await self._file_under_topics(conn, entity)

    async def _file_under_topics(self, conn: Any, entity: Entity) -> None:
        """Keep the page's topic links the same as the list on the page, with the page's own readers."""
        listed = "topics" in entity.attributes
        slugs = list(dict.fromkeys(entity.attributes.get("topics") or []))
        rows = (await conn.execute(select(t_topics.c.topic_id).where(t_topics.c.slug.in_(slugs)))).fetchall() if slugs else []
        old = (t_topic_attachments.c.target_id == entity.entity_id) & (t_topic_attachments.c.target_type != "claim")
        if not listed:  # links made some other way stay until the page has a list of its own
            old &= t_topic_attachments.c.attachment_source == "page"
        await conn.execute(delete(t_topic_attachments).where(old))
        for r in rows:
            await conn.execute(
                t_topic_attachments.insert().values(
                    attachment_id=f"filed:{uuid.uuid4().hex}",
                    topic_id=r.topic_id,
                    target_type="entity",
                    target_id=entity.entity_id,
                    attachment_source="page",
                    confidence=1.0,
                    wall_side=entity.wall_side.value,
                    read_acl_groups_json=json.dumps(entity.read_acl_groups),
                )
            )

    async def upsert_entity(self, entity: Entity) -> Entity:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await self._upsert_entity_conn(conn, entity)
                await self._bump_data_epoch_conn(conn, reason=f"upsert_entity:{entity.entity_id}", actor="system")
        await self._register_record_terms("entities", entity)
        return entity

    async def _get_entity_raw(self, conn: Any, entity_id_or_key: str) -> Entity | None:
        row = (
            await conn.execute(
                select(t_entities).where(
                    (t_entities.c.entity_id == entity_id_or_key)
                    | (t_entities.c.canonical_key == entity_id_or_key.lower())
                )
            )
        ).first()
        return self._row_to_entity(row) if row is not None else None

    async def get_entity(self, entity_id_or_key: str, *, principal: Principal) -> Entity | None:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        async with self._engine.connect() as conn:
            ent = await self._get_entity_raw(conn, entity_id_or_key)
        if ent is None or not self.policy.can_read_entity(eff, ent):
            return None
        return without_filing(ent) if eff.viewer_only else ent

    async def list_entities(
        self,
        *,
        principal: Principal,
        entity_types: Sequence[str] | None = None,
        topic_slug: str | None = None,
        limit: int | None = 200,
        offset: int = 0,
        shared: bool = False,
    ) -> list[Entity]:
        """Pages the caller may read, by key. ``shared`` skips the copies, for callers that only look and never change one."""
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return []

        # A broad type also returns its narrower types (party -> organisation -> issuer ...)
        type_set = await self.expand_entity_types(entity_types)
        readable = self._candidate_acl_sets_query(eff)

        # A topic viewer's page can only be filled after the policy check, so they take the second path
        if topic_slug is None and limit is not None and not eff.viewer_record_ids:
            # Paged read: access, type, order and page all run inside the query, so a page is
            # always full and the cost follows what the caller can see (ADR-008).
            stmt = select(t_entities).where(t_entities.c.acl_set_id.in_(readable))
            if type_set is not None:
                stmt = stmt.where(t_entities.c.entity_type.in_(sorted(type_set)))
            stmt = stmt.order_by(t_entities.c.canonical_key.asc()).limit(limit).offset(offset)
            async with self._engine.connect() as c:
                rows = (await c.execute(stmt)).fetchall()
            # Defence in depth: the policy engine still checks every row it hands out
            page = [ent for r in rows if self.policy.can_read_entity(eff, (ent := self._row_to_entity(r)))]
            return [without_filing(ent) for ent in page] if eff.viewer_only else page

        # Whole-list reads (graph, retrieval) reuse the shared scan cache; the caller's readable ACL
        # sets still come from the database, so the access decision is the same one the query makes.
        async def _load_entities() -> list[tuple[int | None, Entity]]:
            async with self._engine.connect() as c:
                stmt = select(t_entities).order_by(t_entities.c.canonical_key.asc())
                rows = (await c.execute(stmt)).fetchall()
            return [(r.acl_set_id, ent) for r, ent in zip(rows, self._convert_rows("entities", rows, self._row_to_entity))]

        all_entities = await self._cached_scan("entities", _load_entities)
        async with self._engine.connect() as c:
            readable_ids = {int(r[0]) for r in (await c.execute(readable)).fetchall()}
        authorized = [
            ent
            for acl_id, ent in all_entities
            if acl_id in readable_ids
            and (type_set is None or ent.entity_type in type_set)
            and self.policy.can_read_entity(eff, ent)
        ]
        if topic_slug:
            async with self._engine.connect() as conn:
                slug_l = topic_slug.strip().lower()
                topic_rows = (await conn.execute(select(t_topics))).fetchall()
                all_topics = [self._row_to_topic(r) for r in topic_rows]
                t_by_slug = {t.slug: t for t in all_topics}
                root_t = t_by_slug.get(slug_l)
                live = [t for t in all_topics if t.status != "archived" or t is root_t]
                matching_tids = topic_subtree(live, [root_t.topic_id] if root_t else [])
                att_rows = (await conn.execute(select(t_topic_attachments))).fetchall()
                filed = sorted({r.target_id for r in att_rows if r.topic_id in matching_tids and r.target_type == "claim"})
                claim_rows = [
                    row for n in range(0, len(filed), 500)
                    for row in (await conn.execute(select(t_claims).where(t_claims.c.claim_id.in_(filed[n : n + 500])))).fetchall()
                ]
                claim_subj = {
                    c.claim_id: c.subject_id
                    for r in claim_rows
                    if self.policy.can_read_claim(eff, (c := self._row_to_claim(r)))
                }
                matched_eids: set[str] = set()
                for r in att_rows:
                    att = self._row_to_attachment(r)
                    if att.topic_id not in matching_tids:
                        continue
                    if not self.policy.can_read_attachment(eff, att):
                        continue
                    if att.target_type == "claim":
                        if att.target_id in claim_subj:
                            matched_eids.add(claim_subj[att.target_id])
                    else:
                        matched_eids.add(att.target_id)
                authorized = [e for e in authorized if e.entity_id in matched_eids]
        page = authorized[offset:] if limit is None else authorized[offset : offset + limit]
        if eff.viewer_only:
            return [without_filing(ent) for ent in page]
        # Entities come from the shared scan cache, so hand out copies
        return page if shared else [clone_model(ent) for ent in page]

    async def upsert_identifier(self, ident: EntityIdentifier) -> EntityIdentifier:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(t_entity_identifiers).where(t_entity_identifiers.c.id == ident.id)
                )
                await conn.execute(
                    t_entity_identifiers.insert().values(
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
                )
                await self._bump_data_epoch_conn(conn, reason=f"upsert_identifier:{ident.entity_id}", actor="system")
        await self._register_record_terms("identifiers", ident)
        return ident

    async def list_identifiers(
        self,
        entity_id: str,
        *,
        as_of: datetime | None = None,
        recorded_as_of: datetime | None = None,
    ) -> list[EntityIdentifier]:
        await self._ensure_init()
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    select(t_entity_identifiers)
                    .where(t_entity_identifiers.c.entity_id == entity_id)
                    .order_by(*_IDENTIFIER_ORDER)
                )
            ).fetchall()
        idents = [self._row_to_identifier(r) for r in rows]
        if as_of is not None or recorded_as_of is not None:
            idents = [
                i for i in idents if is_identifier_visible(i, as_of=as_of, recorded_as_of=recorded_as_of)
            ]
        return idents

    async def list_identifiers_for(
        self,
        entity_ids: Sequence[str] | None = None,
        *,
        as_of: datetime | None = None,
        recorded_as_of: datetime | None = None,
    ) -> dict[str, list[EntityIdentifier]]:
        """Batched ``list_identifiers``: one query for many entities (``None`` = all entities).

        Returns ``{entity_id: [identifiers]}`` with the same per-entity order and bitemporal
        filtering as calling ``list_identifiers`` once per entity.
        """
        await self._ensure_init()
        wanted = None if entity_ids is None else set(entity_ids)
        if wanted is not None and not wanted:
            return {}
        async with self._engine.connect() as conn:
            stmt = select(t_entity_identifiers)
            if wanted is not None and len(wanted) <= 500:
                stmt = stmt.where(t_entity_identifiers.c.entity_id.in_(sorted(wanted)))
            rows = (await conn.execute(stmt.order_by(*_IDENTIFIER_ORDER))).fetchall()
        out: dict[str, list[EntityIdentifier]] = {}
        for r in rows:
            if wanted is not None and r.entity_id not in wanted:
                continue
            ident = self._row_to_identifier(r)
            if (as_of is not None or recorded_as_of is not None) and not is_identifier_visible(
                ident, as_of=as_of, recorded_as_of=recorded_as_of
            ):
                continue
            out.setdefault(ident.entity_id, []).append(ident)
        return out

    async def add_lineage_event(self, event: EntityLineageEvent) -> EntityLineageEvent:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(t_entity_lineage_events).where(
                        t_entity_lineage_events.c.event_id == event.event_id
                    )
                )
                await conn.execute(
                    t_entity_lineage_events.insert().values(
                        event_id=event.event_id,
                        source_entity_id=event.source_entity_id,
                        target_entity_id=event.target_entity_id,
                        event_type=event.event_type,
                        effective_date=format_utc(event.effective_date),
                        recorded_at=format_utc(event.recorded_at),
                        summary=event.summary,
                        evidence_uri=sanitize_uri_secrets(event.evidence_uri),
                        evidence_acl_groups_json=json.dumps(event.evidence_acl_groups),
                        wall_side=event.wall_side.value,
                        read_acl_groups_json=json.dumps(event.read_acl_groups),
                    )
                )
        await self._register_record_terms("lineage_events", event)
        return event

    async def list_lineage_events(
        self, entity_id: str, *, principal: Principal
    ) -> list[EntityLineageEvent]:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return []
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    select(t_entity_lineage_events).where(
                        (t_entity_lineage_events.c.source_entity_id == entity_id)
                        | (t_entity_lineage_events.c.target_entity_id == entity_id)
                    )
                )
            ).fetchall()
        out: list[EntityLineageEvent] = []
        for r in rows:
            san = self.policy.sanitize_lineage_for_principal(eff, self._row_to_lineage(r))
            if san is not None:
                out.append(san)
        out.sort(key=lambda e: (e.effective_date, e.event_id))
        return out

    async def list_lineage_events_for(
        self, entity_ids: Sequence[str] | None = None, *, principal: Principal
    ) -> list[EntityLineageEvent]:
        """Batched ``list_lineage_events``: every caller-visible event touching any of ``entity_ids``
        (``None`` = all events) in one query, sanitized and sorted by (effective_date, event_id)."""
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return []
        wanted = None if entity_ids is None else set(entity_ids)
        async with self._engine.connect() as conn:
            rows = (await conn.execute(select(t_entity_lineage_events))).fetchall()
        out: list[EntityLineageEvent] = []
        for r in rows:
            if wanted is not None and r.source_entity_id not in wanted and r.target_entity_id not in wanted:
                continue
            san = self.policy.sanitize_lineage_for_principal(eff, self._row_to_lineage(r))
            if san is not None:
                out.append(san)
        out.sort(key=lambda e: (e.effective_date, e.event_id))
        return out

    async def upsert_position(self, pos: Position) -> Position:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(delete(t_positions).where(t_positions.c.position_id == pos.position_id))
                await conn.execute(
                    t_positions.insert().values(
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
                )
        await self._register_record_terms("positions", pos)
        return pos

    async def list_positions(
        self,
        *,
        principal: Principal,
        vehicle_id: str | None = None,
        issuer_id: str | None = None,
    ) -> list[Position]:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return []
        async with self._engine.connect() as conn:
            stmt = select(t_positions)
            if vehicle_id:
                stmt = stmt.where(t_positions.c.vehicle_entity_id == vehicle_id)
            if issuer_id:
                stmt = stmt.where(t_positions.c.issuer_entity_id == issuer_id)
            rows = (await conn.execute(stmt)).fetchall()
        return [
            pos
            for r in rows
            if self.policy.can_read_record(
                eff, wall_side=(pos := self._row_to_position(r)).wall_side, read_acl_groups=pos.read_acl_groups
            )
        ]

    async def upsert_coverage(self, cov: Coverage) -> Coverage:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(delete(t_coverages).where(t_coverages.c.coverage_id == cov.coverage_id))
                await conn.execute(
                    t_coverages.insert().values(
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
                )
        await self._register_record_terms("coverages", cov)
        return cov

    async def list_coverages(
        self,
        *,
        principal: Principal,
        issuer_id: str | None = None,
        status: str | None = None,
    ) -> list[Coverage]:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return []
        async with self._engine.connect() as conn:
            stmt = select(t_coverages)
            if issuer_id:
                stmt = stmt.where(t_coverages.c.issuer_entity_id == issuer_id)
            if status:
                stmt = stmt.where(t_coverages.c.coverage_status == status)
            rows = (await conn.execute(stmt)).fetchall()
        return [
            cov
            for r in rows
            if self.policy.can_read_record(
                eff, wall_side=(cov := self._row_to_coverage(r)).wall_side, read_acl_groups=cov.read_acl_groups
            )
        ]

    async def upsert_skill_binding(self, binding: SkillBinding) -> SkillBinding:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(t_skill_bindings).where(t_skill_bindings.c.binding_id == binding.binding_id)
                )
                await conn.execute(
                    t_skill_bindings.insert().values(
                        binding_id=binding.binding_id,
                        skill_entity_id=binding.skill_entity_id,
                        target_entity_id=binding.target_entity_id,
                        mapping_purpose=binding.mapping_purpose,
                        read_mode=binding.read_mode,
                        required_predicates_json=json.dumps(binding.required_predicates),
                        active=binding.active,
                    )
                )
        return binding

    async def list_skill_bindings(
        self,
        *,
        skill_entity_id: str | None = None,
        target_entity_id: str | None = None,
    ) -> list[SkillBinding]:
        await self._ensure_init()
        async with self._engine.connect() as conn:
            stmt = select(t_skill_bindings)
            if skill_entity_id:
                stmt = stmt.where(t_skill_bindings.c.skill_entity_id == skill_entity_id)
            if target_entity_id:
                stmt = stmt.where(t_skill_bindings.c.target_entity_id == target_entity_id)
            rows = (await conn.execute(stmt)).fetchall()
        return [self._row_to_skill_binding(r) for r in rows]

    async def get_entity_raw(self, entity_id_or_key: str) -> Entity | None:
        """Unfiltered entity for internal policy decisions (steward groups). Never return it to a caller."""
        await self._ensure_init()
        async with self._engine.connect() as conn:
            return await self._get_entity_raw(conn, entity_id_or_key)
