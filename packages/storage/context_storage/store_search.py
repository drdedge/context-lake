"""What search needs from the store: the searchable text, who may read it, and bulk reads as the caller."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from context_core.bitemporal import is_claim_visible
from context_core.evidence import without_label
from context_core.models import Claim, Entity, Principal
from sqlalchemy import and_, func, or_, select

from context_storage._store_common import without_filing
from context_storage.store_base import StoreBase
from context_storage.store_schema import t_claims, t_entities, t_entity_identifiers

#: Scopes that belong to one person or one run. Their text never enters the shared search text.
_PRIVATE_SCOPES = ("user", "user_x_skill", "run")
_BATCH = 500


class SearchReads(StoreBase):
    """Reads behind text search. Only `readable_acl_sets`, `get_claims` and `get_entities` serve callers."""

    async def search_version(self) -> tuple[int, ...]:
        """Changes whenever a write may have changed the searchable text."""
        if self._being_written("claims", "entities", "entity_identifiers"):
            async with self._write_lock:
                pass  # it is counted before it commits, so let it finish first
        self._cache_key("claims")  # notices writes made by another process
        writes = self._table_writes  # not the data epoch, which also moves when someone saves a private note
        return (writes.get("claims", 0), writes.get("entities", 0),
                writes.get("entity_identifiers", 0), self._any_writes, self._foreign_writes)

    async def readable_acl_sets(self, principal: Principal) -> tuple[frozenset[int], frozenset[int]]:
        """The access sets this caller may read in full, and those a topic assignment opens for its records only."""
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return frozenset(), frozenset()
        async with self._engine.connect() as conn:
            full = frozenset(int(r[0]) for r in (await conn.execute(self._readable_acl_sets_query(eff))).fetchall())
            if not eff.viewer_record_ids:
                return full, frozenset()
            wide = frozenset(int(r[0]) for r in (await conn.execute(self._candidate_acl_sets_query(eff))).fetchall())
        return full, wide - full

    async def search_rows(self) -> tuple[list[Any], list[Any], dict[str, list[str]]]:
        """(entities, current shared claims, identifiers by entity), unfiltered. Internal: never return to a caller."""
        await self._ensure_init()
        e, c, i = t_entities.c, t_claims.c, t_entity_identifiers.c
        async with self._engine.connect() as conn:
            entities = (await conn.execute(
                select(e.entity_id, e.canonical_key, e.display_name, e.aliases_json, e.description, e.acl_set_id, e.attributes_json)
                .where(e.status != "archived")
            )).fetchall()
            claims = (await conn.execute(
                select(c.claim_id, c.subject_id, c.predicate, c.object_value, c.object_entity_id, c.scope_type, c.acl_set_id)
                .where(c.superseded_at.is_(None), c.epistemic_status != "revoked", c.scope_type.not_in(_PRIVATE_SCOPES))
            )).fetchall()
            idents = (await conn.execute(
                select(i.entity_id, i.identifier_value).where(i.superseded_at.is_(None), i.valid_to.is_(None))
            )).fetchall()
        by_entity: dict[str, list[str]] = {}
        for entity_id, value in idents:
            by_entity.setdefault(entity_id, []).append(value)
        return list(entities), list(claims), by_entity

    async def claims_mentioning(self, query: str, *, principal: Principal, limit: int) -> list[Claim]:
        """Current claims with every word of ``query`` in the claim, its purpose, its source or its evidence excerpt.

        Evidence can have its own access groups, so a match counts only if it is still there once the claim
        has been redacted for this caller.
        """
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        words = query.lower().split()
        if eff.revoked or not words:
            return []

        def has_all(claim_text: Sequence[str], provenance: dict[str, Any]) -> bool:
            text = " ".join([*claim_text, provenance.get("source_system") or "", without_label(provenance.get("excerpt"))]).lower()
            return all(w in text for w in words)

        c = t_claims.c
        columns = (c.predicate, c.object_value, c.context_purpose)
        in_row = and_(*(
            or_(*(func.lower(col).contains(w, autoescape=True) for col in columns),
                func.lower(c.provenance_json).contains(json.dumps(w)[1:-1], autoescape=True))
            for w in words
        ))
        async with self._engine.connect() as conn:
            rows = (await conn.execute(
                select(c.claim_id, *columns, c.provenance_json)
                .where(c.superseded_at.is_(None), c.acl_set_id.in_(self._candidate_acl_sets_query(eff)), in_row)
                .order_by(c.claim_id)
            )).fetchall()
        ids = [r.claim_id for r in rows if has_all(r[1:4], json.loads(r.provenance_json))]
        out: list[Claim] = []
        for n in range(0, len(ids), _BATCH):
            for claim in (await self.get_claims(ids[n : n + _BATCH], principal=eff)).values():
                if has_all((claim.predicate, claim.object_value, claim.context_purpose), claim.provenance.model_dump()):
                    out.append(claim)
            if len(out) >= limit:
                break
        return out[:limit]

    async def get_claims(self, claim_ids: Sequence[str], *, principal: Principal) -> dict[str, Claim]:
        """Current claims by id that the caller may read, redacted like any other read."""
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        out: dict[str, Claim] = {}
        if eff.revoked:
            return out
        async with self._engine.connect() as conn:
            for n in range(0, len(claim_ids), _BATCH):
                stmt = select(t_claims).where(t_claims.c.claim_id.in_(list(claim_ids[n : n + _BATCH])))
                for row in (await conn.execute(stmt)).fetchall():
                    claim = self._row_to_claim(row)
                    if not is_claim_visible(claim):
                        continue
                    clean = self.policy.sanitize_claim_for_principal(eff, claim)
                    if clean is not None:
                        out[clean.claim_id] = clean
        return out

    async def get_entities(self, entity_ids: Sequence[str], *, principal: Principal) -> dict[str, Entity]:
        """Entities by id that the caller may read."""
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        out: dict[str, Entity] = {}
        if eff.revoked:
            return out
        async with self._engine.connect() as conn:
            for n in range(0, len(entity_ids), _BATCH):
                stmt = select(t_entities).where(t_entities.c.entity_id.in_(list(entity_ids[n : n + _BATCH])))
                for row in (await conn.execute(stmt)).fetchall():
                    entity = self._row_to_entity(row)
                    if self.policy.can_read_entity(eff, entity):
                        out[entity.entity_id] = without_filing(entity) if eff.viewer_only else entity
        return out

