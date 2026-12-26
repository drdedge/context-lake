"""Dated claims and the conflicts between them (ADR-001)."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime
from typing import Any, Sequence

from context_core.bitemporal import claims_conflict, is_claim_visible, windows_overlap
from context_core.compression import ensure_utc, format_utc, utc_now
from context_core.evidence import provenance_after
from context_core.exceptions import (
    AuthenticationError,
    NotFoundError,
    OptimisticConcurrencyError,
    ValidationError,
)
from context_core.models import (
    Claim,
    ClaimACL,
    ClaimCreateInput,
    ClaimFacets,
    ClaimUpdateInput,
    ClaimWriteResult,
    ConflictResolutionInput,
    ConflictSet,
    Principal,
    Provenance,
)
from sqlalchemy import delete, or_, select

from context_storage._store_common import check_toctou_epoch, prepare_incoming_claim
from context_storage.store_base import StoreBase
from context_storage.store_schema import t_claims, t_conflict_set_members, t_conflict_sets, t_system_epochs


class ClaimRecords(StoreBase):
    """Dated claims and the conflicts between them (ADR-001)."""

    @staticmethod
    def _row_to_claim(row: Any) -> Claim:
        return Claim(
            claim_id=row.claim_id,
            subject_id=row.subject_id,
            predicate=row.predicate,
            object_value=row.object_value,
            object_entity_id=row.object_entity_id,
            context_purpose=row.context_purpose,
            scope_type=row.scope_type,
            scope_id=row.scope_id,
            channel=row.channel,
            epistemic_status=row.epistemic_status,
            kind=row.kind,
            is_mandatory=bool(row.is_mandatory),
            facets=ClaimFacets.model_validate(json.loads(row.facets_json)),
            provenance=Provenance.model_validate(json.loads(row.provenance_json)),
            acl=ClaimACL.model_validate(json.loads(row.acl_json)),
            valid_from=row.valid_from,
            valid_to=row.valid_to,
            recorded_at=row.recorded_at,
            superseded_at=row.superseded_at,
            superseded_by=row.superseded_by,
            created_by=row.created_by,
        )

    @staticmethod
    def _claim_row(claim: Claim, acl_set_id: int | None = None) -> dict[str, Any]:
        return dict(
            acl_set_id=acl_set_id,
            claim_id=claim.claim_id,
            subject_id=claim.subject_id,
            predicate=claim.predicate,
            object_value=claim.object_value,
            object_entity_id=claim.object_entity_id,
            context_purpose=claim.context_purpose,
            scope_type=claim.scope_type,
            scope_id=claim.scope_id,
            channel=claim.channel,
            epistemic_status=claim.epistemic_status,
            kind=claim.kind,
            is_mandatory=claim.is_mandatory,
            facets_json=json.dumps(claim.facets.model_dump(mode="json")),
            provenance_json=json.dumps(claim.provenance.model_dump(mode="json")),
            wall_side=claim.acl.wall_side.value,
            acl_json=json.dumps(claim.acl.model_dump(mode="json")),
            valid_from=format_utc(claim.valid_from),
            valid_to=format_utc(claim.valid_to),
            recorded_at=format_utc(claim.recorded_at),
            superseded_at=format_utc(claim.superseded_at),
            superseded_by=claim.superseded_by,
            created_by=claim.created_by,
        )

    async def _insert_claim_conn(self, conn: Any, claim: Claim) -> None:
        await conn.execute(delete(t_claims).where(t_claims.c.claim_id == claim.claim_id))
        acl_id = await self._acl_set_id_conn(conn, claim.acl.wall_side, claim.acl.read_acl_groups)
        await conn.execute(t_claims.insert().values(**self._claim_row(claim, acl_id)))

    async def _upsert_conflict_conn(self, conn: Any, conflict: ConflictSet) -> None:
        await conn.execute(
            delete(t_conflict_set_members).where(
                t_conflict_set_members.c.conflict_set_id == conflict.conflict_set_id
            )
        )
        await conn.execute(
            delete(t_conflict_sets).where(t_conflict_sets.c.conflict_set_id == conflict.conflict_set_id)
        )
        await conn.execute(t_conflict_sets.insert().values(**self._conflict_row(conflict)))
        for cid in dict.fromkeys(conflict.claim_ids):
            await conn.execute(
                t_conflict_set_members.insert().values(
                    conflict_set_id=conflict.conflict_set_id,
                    claim_id=cid,
                )
            )

    @staticmethod
    def _conflict_row(conflict: ConflictSet) -> dict[str, Any]:
        return dict(
            conflict_set_id=conflict.conflict_set_id,
            subject_id=conflict.subject_id,
            predicate=conflict.predicate,
            context_purpose=conflict.context_purpose,
            scope_type=conflict.scope_type,
            scope_id=conflict.scope_id,
            status=conflict.status,
            winning_claim_id=conflict.winning_claim_id,
            resolution_rationale=conflict.resolution_rationale,
            resolved_by=conflict.resolved_by,
            resolved_at=format_utc(conflict.resolved_at),
            created_at=format_utc(conflict.created_at),
            summary=conflict.summary,
        )

    async def seed_claim_raw(self, claim: Claim) -> Claim:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await self._insert_claim_conn(conn, claim)
        await self._register_record_terms("claims", claim)
        return claim

    async def seed_conflict_raw(self, conflict: ConflictSet) -> ConflictSet:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await self._upsert_conflict_conn(conn, conflict)
        return conflict

    async def write_claim(
        self, payload: ClaimCreateInput, *, principal: Principal
    ) -> ClaimWriteResult:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            raise AuthenticationError("Revoked principal cannot write claims")

        async with self._write_lock:
            async with self._engine.begin() as conn:
                lookup_key = payload.subject_id or payload.subject_canonical_key or ""
                target = await self._get_entity_raw(conn, lookup_key)
                if target is None:
                    raise NotFoundError(f"Subject entity not found: {lookup_key}")

                self.policy.authorize_write(
                    eff,
                    target_entity=target,
                    scope_type=payload.scope_type,
                    epistemic_status=payload.epistemic_status,
                    force_supersede=payload.force_supersede,
                    is_mandatory=payload.is_mandatory,
                )

                epoch_row = (
                    await conn.execute(select(t_system_epochs).where(t_system_epochs.c.id == 1))
                ).first()
                assert epoch_row is not None
                check_toctou_epoch(payload.expected_data_epoch, epoch_row.data_epoch)

                incoming = prepare_incoming_claim(
                    payload, target_entity=target, principal=eff, repo_root=self.repo_root
                )

                # Load active claims sharing the collision tuple
                rows = (
                    await conn.execute(
                        select(t_claims).where(
                            (t_claims.c.subject_id == incoming.subject_id)
                            & (t_claims.c.predicate == incoming.predicate)
                            & (t_claims.c.context_purpose == incoming.context_purpose)
                            & (t_claims.c.scope_type == incoming.scope_type)
                            & (t_claims.c.scope_id == incoming.scope_id)
                            & (t_claims.c.superseded_at.is_(None))
                        )
                    )
                ).fetchall()
                existing_active = [
                    self._row_to_claim(r)
                    for r in rows
                    if r.epistemic_status != "revoked"
                ]
                # A claim meets only claims that the same people read. It never replaces a wider or a private one,
                # and the writer is never told about one they cannot read.
                readers = set(incoming.acl.read_acl_groups)
                existing_active = [
                    c
                    for c in existing_active
                    if c.acl.wall_side == incoming.acl.wall_side and set(c.acl.read_acl_groups) == readers
                ]
                overlapping = [
                    c
                    for c in existing_active
                    if windows_overlap(c.valid_from, c.valid_to, incoming.valid_from, incoming.valid_to)
                ]

                superseded_claim_id: str | None = None
                conflict_detected = False
                conflict_set_id: str | None = None
                now = utc_now()

                if payload.force_supersede:
                    for old in overlapping:
                        if old.channel == incoming.channel:
                            await conn.execute(
                                t_claims.update()
                                .where(t_claims.c.claim_id == old.claim_id)
                                .values(superseded_at=format_utc(now), superseded_by=incoming.claim_id)
                            )
                            if superseded_claim_id is None:
                                superseded_claim_id = old.claim_id
                    await self._insert_claim_conn(conn, incoming)
                else:
                    colliding = [c for c in overlapping if claims_conflict(c, incoming)]
                    if colliding:
                        conflict_detected = True
                        # Preserve active approved_fact untouched; never auto-overwrite!
                        if incoming.epistemic_status not in ("unverified_observation", "candidate_sop"):
                            incoming = incoming.model_copy(update={"epistemic_status": "disputed"})
                        await self._insert_claim_conn(conn, incoming)

                        # Join the open ConflictSet one of the colliding claims is already in, or create one. The set
                        # is found through its members, so claims with other readers never end up in the same one.
                        cs_row = (
                            await conn.execute(
                                select(t_conflict_sets)
                                .join(
                                    t_conflict_set_members,
                                    t_conflict_set_members.c.conflict_set_id == t_conflict_sets.c.conflict_set_id,
                                )
                                .where(
                                    t_conflict_set_members.c.claim_id.in_([c.claim_id for c in colliding]),
                                    t_conflict_sets.c.status == "open",
                                )
                            )
                        ).first()
                        if cs_row is not None:
                            conflict_set_id = cs_row.conflict_set_id
                            existing_members = [
                                r.claim_id
                                for r in (
                                    await conn.execute(
                                        select(t_conflict_set_members.c.claim_id).where(
                                            t_conflict_set_members.c.conflict_set_id == conflict_set_id
                                        )
                                    )
                                ).fetchall()
                            ]
                            member_ids = list(
                                dict.fromkeys(
                                    existing_members + [c.claim_id for c in colliding] + [incoming.claim_id]
                                )
                            )
                            for cid in member_ids:
                                if cid not in existing_members:
                                    await conn.execute(
                                        t_conflict_set_members.insert().values(
                                            conflict_set_id=conflict_set_id, claim_id=cid
                                        )
                                    )
                        else:
                            conflict_set_id = f"conflict-{uuid.uuid4().hex[:12]}"
                            member_ids = list(
                                dict.fromkeys([c.claim_id for c in colliding] + [incoming.claim_id])
                            )
                            cs = ConflictSet(
                                conflict_set_id=conflict_set_id,
                                subject_id=incoming.subject_id,
                                predicate=incoming.predicate,
                                context_purpose=incoming.context_purpose,
                                scope_type=incoming.scope_type,
                                scope_id=incoming.scope_id,
                                status="open",
                                claim_ids=member_ids,
                                created_at=now,
                                summary=f"{len(member_ids)}-way conflict on {target.display_name} ({incoming.predicate})",
                            )
                            await self._upsert_conflict_conn(conn, cs)
                    else:
                        await self._insert_claim_conn(conn, incoming)

                new_epoch = await self._bump_data_epoch_conn(
                    conn, reason=f"write_claim:{incoming.claim_id}", actor=eff.user_id
                )

        await self._register_record_terms("claims", incoming, created_by=eff.user_id)
        sanitized = self.policy.sanitize_claim_for_principal(eff, incoming) or incoming
        return ClaimWriteResult(
            claim=sanitized,
            conflict_detected=conflict_detected,
            conflict_set_id=conflict_set_id,
            superseded_claim_id=superseded_claim_id,
            data_epoch=new_epoch,
            snapshot_scheduled=payload.force_supersede and incoming.epistemic_status == "approved_fact",
        )

    async def update_claim(
        self, claim_id: str, patch: ClaimUpdateInput, *, principal: Principal, provenance: Provenance | None = None
    ) -> ClaimWriteResult:
        """``provenance`` is what the caller worked out from the fact's history. Without it, the patch alone decides."""
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            raise AuthenticationError("Revoked principal cannot update claims")

        async with self._write_lock:
            async with self._engine.begin() as conn:
                row = (await conn.execute(select(t_claims).where(t_claims.c.claim_id == claim_id))).first()
                if row is None:
                    raise NotFoundError(f"Claim not found: {claim_id}")
                existing = self._row_to_claim(row)
                if not self.policy.can_read_claim(eff, existing):
                    raise NotFoundError(f"Claim not found: {claim_id}")
                target = await self._get_entity_raw(conn, existing.subject_id)
                if target is None:
                    raise NotFoundError(f"Subject entity not found: {existing.subject_id}")

                new_status = patch.epistemic_status or existing.epistemic_status
                new_mandatory = patch.is_mandatory if patch.is_mandatory is not None else existing.is_mandatory
                self.policy.authorize_write(
                    eff,
                    target_entity=target,
                    scope_type=existing.scope_type,
                    epistemic_status=new_status,
                    force_supersede=patch.force_supersede,
                    is_mandatory=new_mandatory,
                )

                epoch_row = (
                    await conn.execute(select(t_system_epochs).where(t_system_epochs.c.id == 1))
                ).first()
                assert epoch_row is not None
                check_toctou_epoch(patch.expected_data_epoch, epoch_row.data_epoch)

                if existing.superseded_at is not None:
                    raise OptimisticConcurrencyError(f"Claim {claim_id} was already superseded")

                now = utc_now()
                new_claim_id = f"clm-{uuid.uuid4().hex[:12]}"
                updated_claim = existing.model_copy(
                    deep=True,
                    update={
                        "claim_id": new_claim_id,
                        "provenance": provenance or provenance_after(existing, patch),
                        "object_value": patch.object_value if patch.object_value is not None else existing.object_value,
                        "epistemic_status": new_status,
                        "valid_from": ensure_utc(patch.valid_from) if patch.valid_from is not None else existing.valid_from,
                        "valid_to": ensure_utc(patch.valid_to) if patch.valid_to is not None else existing.valid_to,
                        "is_mandatory": new_mandatory,
                        "facets": patch.facets if patch.facets is not None else existing.facets,
                        "recorded_at": now,
                        "superseded_at": None,
                        "superseded_by": None,
                        "created_by": eff.user_id,
                    },
                )
                await conn.execute(
                    t_claims.update()
                    .where(t_claims.c.claim_id == existing.claim_id)
                    .values(superseded_at=format_utc(now), superseded_by=new_claim_id)
                )
                await self._insert_claim_conn(conn, updated_claim)
                new_epoch = await self._bump_data_epoch_conn(
                    conn, reason=f"update_claim:{existing.claim_id}->{new_claim_id}", actor=eff.user_id
                )

        await self._register_record_terms("claims", updated_claim, created_by=eff.user_id)
        sanitized = self.policy.sanitize_claim_for_principal(eff, updated_claim) or updated_claim
        return ClaimWriteResult(
            claim=sanitized,
            conflict_detected=False,
            superseded_claim_id=existing.claim_id,
            data_epoch=new_epoch,
            snapshot_scheduled=updated_claim.epistemic_status == "approved_fact",
        )

    async def get_claim_raw(self, claim_id: str) -> Claim | None:
        """Unsanitized claim for internal bookkeeping (version history). Never return it to a caller."""
        await self._ensure_init()
        async with self._engine.connect() as conn:
            row = (await conn.execute(select(t_claims).where(t_claims.c.claim_id == claim_id))).first()
        return self._row_to_claim(row) if row is not None else None

    async def get_claim(self, claim_id: str, *, principal: Principal) -> Claim | None:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return None
        async with self._engine.connect() as conn:
            row = (await conn.execute(select(t_claims).where(t_claims.c.claim_id == claim_id))).first()
        if row is None:
            return None
        return self.policy.sanitize_claim_for_principal(eff, self._row_to_claim(row))

    async def _all_claims(self) -> list[tuple[int | None, Claim]]:
        """Every claim with its access set, unfiltered and shared: check access and copy before returning any."""

        async def _load() -> list[tuple[int | None, Claim]]:
            async with self._engine.connect() as c:
                rows = (await c.execute(select(t_claims))).fetchall()
            return [(r.acl_set_id, clm) for r, clm in zip(rows, self._convert_rows("claims", rows, self._row_to_claim))]

        return await self._cached_scan("claims", _load)

    async def visible_claims(
        self, *, principal: Principal, as_of: datetime | None = None, recorded_as_of: datetime | None = None
    ) -> list[Claim]:
        """The claims an unfiltered ``query_claims`` gives, for counting only: shared objects, evidence not redacted.

        The access checks are the same. Never change these claims or return their provenance.
        """
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return []
        async with self._engine.connect() as c:
            readable_ids = {int(r[0]) for r in (await c.execute(self._candidate_acl_sets_query(eff))).fetchall()}
        found = [
            clm for acl_id, clm in await self._all_claims()
            if acl_id in readable_ids
            and is_claim_visible(clm, as_of=as_of, recorded_as_of=recorded_as_of)
            and self.policy.can_read_claim(eff, clm)
        ]
        found.sort(key=lambda c: (-c.recorded_at.timestamp(), c.claim_id))
        return found

    async def query_claims(
        self,
        *,
        principal: Principal,
        subject_ids: Sequence[str] | None = None,
        object_entity_ids: Sequence[str] | None = None,
        predicates: Sequence[str] | None = None,
        context_purpose: str | None = None,
        scope_types: Sequence[str] | None = None,
        scope_id: str | None = None,
        epistemic_statuses: Sequence[str] | None = None,
        channels: Sequence[str] | None = None,
        as_of: datetime | None = None,
        recorded_as_of: datetime | None = None,
        include_superseded: bool = False,
    ) -> list[Claim]:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return []
        unfiltered = all(
            f is None
            for f in (subject_ids, object_entity_ids, predicates, context_purpose, scope_types, scope_id, epistemic_statuses, channels)
        )
        if unfiltered:
            async with self._engine.connect() as c:
                readable_ids = {int(r[0]) for r in (await c.execute(self._candidate_acl_sets_query(eff))).fetchall()}
            raw_claims: list[Claim] = [
                clm for acl_id, clm in await self._all_claims() if acl_id in readable_ids
            ]
        else:
            raw_claims = await self._query_claims_filtered(
                principal=eff,
                subject_ids=subject_ids,
                object_entity_ids=object_entity_ids,
                predicates=predicates,
                context_purpose=context_purpose,
                scope_types=scope_types,
                scope_id=scope_id,
                epistemic_statuses=epistemic_statuses,
                channels=channels,
            )

        results: list[Claim] = []
        for i, raw in enumerate(raw_claims, 1):
            if i % 1000 == 0:
                await asyncio.sleep(0)  # a whole lake takes seconds: let other people's requests in between
            # sanitize_claim_for_principal returns a copy, so cached claims are never handed out
            if not is_claim_visible(
                raw, as_of=as_of, recorded_as_of=recorded_as_of, include_superseded=include_superseded
            ):
                continue
            sanitized = self.policy.sanitize_claim_for_principal(eff, raw)
            if sanitized is not None:
                results.append(sanitized)
        results.sort(key=lambda c: (-c.recorded_at.timestamp(), c.claim_id))
        return results

    async def _query_claims_filtered(
        self,
        *,
        principal: Principal,
        subject_ids: Sequence[str] | None,
        object_entity_ids: Sequence[str] | None,
        predicates: Sequence[str] | None,
        context_purpose: str | None,
        scope_types: Sequence[str] | None,
        scope_id: str | None,
        epistemic_statuses: Sequence[str] | None,
        channels: Sequence[str] | None,
    ) -> list[Claim]:
        async with self._engine.connect() as conn:
            # Access runs inside the query: wall side and read groups through acl_sets, plus the
            # personal-scope rule (user and user_x_skill claims belong to one person). The policy
            # engine re-checks and redacts each row afterwards.
            stmt = select(t_claims).where(t_claims.c.acl_set_id.in_(self._candidate_acl_sets_query(principal)))
            scope_ok = [t_claims.c.scope_type.not_in(["user", "user_x_skill"])]
            if self.policy.is_memory_allowed(principal):
                scope_ok.append((t_claims.c.scope_type == "user") & (t_claims.c.scope_id == principal.user_id))
                scope_ok.append(
                    (t_claims.c.scope_type == "user_x_skill")
                    & t_claims.c.scope_id.startswith(f"{principal.user_id}:", autoescape=True)
                )
            stmt = stmt.where(or_(*scope_ok))
            if subject_ids is not None:
                if not subject_ids:
                    return []
                stmt = stmt.where(t_claims.c.subject_id.in_(list(subject_ids)))
            if object_entity_ids is not None:
                if not object_entity_ids:
                    return []
                stmt = stmt.where(t_claims.c.object_entity_id.in_(list(object_entity_ids)))
            if predicates is not None:
                stmt = stmt.where(t_claims.c.predicate.in_(list(predicates)))
            if context_purpose is not None:
                stmt = stmt.where(t_claims.c.context_purpose == context_purpose)
            if scope_types is not None:
                stmt = stmt.where(t_claims.c.scope_type.in_(list(scope_types)))
            if scope_id is not None:
                stmt = stmt.where(t_claims.c.scope_id == scope_id)
            if epistemic_statuses is not None:
                stmt = stmt.where(t_claims.c.epistemic_status.in_(list(epistemic_statuses)))
            if channels is not None:
                stmt = stmt.where(t_claims.c.channel.in_(list(channels)))
            rows = (await conn.execute(stmt)).fetchall()
        return [self._row_to_claim(r) for r in rows]

    async def list_conflicts(
        self,
        *,
        principal: Principal,
        status: str = "open",
        subject_id: str | None = None,
    ) -> list[ConflictSet]:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return []
        async with self._engine.connect() as conn:
            stmt = select(t_conflict_sets)
            if status != "all":
                stmt = stmt.where(t_conflict_sets.c.status == status)
            if subject_id is not None:
                stmt = stmt.where(t_conflict_sets.c.subject_id == subject_id)
            cs_rows = (await conn.execute(stmt)).fetchall()
            if not cs_rows:
                return []
            member_rows = (await conn.execute(select(t_conflict_set_members))).fetchall()
            members_map: dict[str, list[str]] = {}
            for mr in member_rows:
                members_map.setdefault(mr.conflict_set_id, []).append(mr.claim_id)

            all_cids = {cid for cids in members_map.values() for cid in cids}
            claim_rows = (
                await conn.execute(select(t_claims).where(t_claims.c.claim_id.in_(list(all_cids))))
            ).fetchall() if all_cids else []
            claim_map = {r.claim_id: self._row_to_claim(r) for r in claim_rows}

            out: list[ConflictSet] = []
            for r in cs_rows:
                target = await self._get_entity_raw(conn, r.subject_id)
                if target is None or not self.policy.can_read_entity(eff, target):
                    continue
                visible_claims: list[Claim] = []
                for cid in members_map.get(r.conflict_set_id, []):
                    clm = claim_map.get(cid)
                    if clm is None:
                        continue
                    san = self.policy.sanitize_claim_for_principal(eff, clm)
                    if san is not None:
                        visible_claims.append(san)
                if not visible_claims:
                    continue
                out.append(
                    ConflictSet(
                        conflict_set_id=r.conflict_set_id,
                        subject_id=r.subject_id,
                        predicate=r.predicate,
                        context_purpose=r.context_purpose,
                        scope_type=r.scope_type,
                        scope_id=r.scope_id,
                        status=r.status,
                        claim_ids=[c.claim_id for c in visible_claims],
                        claims=visible_claims,
                        winning_claim_id=r.winning_claim_id,
                        resolution_rationale=r.resolution_rationale,
                        resolved_by=r.resolved_by,
                        resolved_at=r.resolved_at,
                        created_at=r.created_at,
                        summary=r.summary,
                    )
                )
        out.sort(key=lambda cs: (-cs.created_at.timestamp(), cs.conflict_set_id))
        return out

    async def resolve_conflict(
        self, resolution: ConflictResolutionInput, *, principal: Principal
    ) -> ConflictSet:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            raise AuthenticationError("Revoked principal cannot resolve conflicts")

        async with self._write_lock:
            async with self._engine.begin() as conn:
                cs_row = (
                    await conn.execute(
                        select(t_conflict_sets).where(
                            t_conflict_sets.c.conflict_set_id == resolution.conflict_set_id
                        )
                    )
                ).first()
                if cs_row is None:
                    raise NotFoundError(f"ConflictSet not found: {resolution.conflict_set_id}")
                target = await self._get_entity_raw(conn, cs_row.subject_id)
                if target is None or not self.policy.can_read_entity(eff, target):
                    raise NotFoundError(f"ConflictSet not found: {resolution.conflict_set_id}")

                self.policy.authorize_write(
                    eff,
                    target_entity=target,
                    scope_type=cs_row.scope_type,
                    epistemic_status="approved_fact",
                    force_supersede=True,
                    resolving_conflict=True,
                )

                epoch_row = (
                    await conn.execute(select(t_system_epochs).where(t_system_epochs.c.id == 1))
                ).first()
                assert epoch_row is not None
                check_toctou_epoch(resolution.expected_data_epoch, epoch_row.data_epoch)

                if cs_row.status == "resolved":
                    raise OptimisticConcurrencyError(
                        f"ConflictSet {resolution.conflict_set_id} is already resolved"
                    )

                member_ids = [
                    r.claim_id
                    for r in (
                        await conn.execute(
                            select(t_conflict_set_members.c.claim_id).where(
                                t_conflict_set_members.c.conflict_set_id == resolution.conflict_set_id
                            )
                        )
                    ).fetchall()
                ]
                claim_rows = (
                    await conn.execute(select(t_claims).where(t_claims.c.claim_id.in_(member_ids)))
                ).fetchall()
                member_claims = {r.claim_id: self._row_to_claim(r) for r in claim_rows}

                if not resolution.winning_claim_id and not resolution.replacement_object_value:
                    raise ValidationError(
                        "Provide either winning_claim_id or replacement_object_value to resolve conflict"
                    )

                now = utc_now()
                winning_base: Claim | None = None
                if resolution.winning_claim_id:
                    winner = member_claims.get(resolution.winning_claim_id)
                    if winner is None or not self.policy.can_read_claim(eff, winner):
                        raise ValidationError(
                            f"winning_claim_id {resolution.winning_claim_id} is not a member of {resolution.conflict_set_id}"
                        )
                    winning_base = winner
                else:
                    winning_base = next((c for c in member_claims.values() if self.policy.can_read_claim(eff, c)), None)
                    if winning_base is None:
                        raise NotFoundError(f"ConflictSet not found: {resolution.conflict_set_id}")

                # Settle only between claims the same people read, whatever an older set may hold
                rivals = {
                    cid: c
                    for cid, c in member_claims.items()
                    if c.acl.wall_side == winning_base.acl.wall_side
                    and set(c.acl.read_acl_groups) == set(winning_base.acl.read_acl_groups)
                }

                # Determine whether to keep existing approved_fact in-place or mint new bitemporal approved_fact
                needs_new_version = (
                    resolution.replacement_object_value is not None
                    or winning_base.epistemic_status != "approved_fact"
                    or resolution.valid_from is not None
                )

                if needs_new_version:
                    approved_id = f"clm-{uuid.uuid4().hex[:12]}"
                    approved_claim = winning_base.model_copy(
                        deep=True,
                        update={
                            "claim_id": approved_id,
                            "object_value": (
                                resolution.replacement_object_value
                                if resolution.replacement_object_value is not None
                                else winning_base.object_value
                            ),
                            "provenance": provenance_after(winning_base, ClaimUpdateInput(object_value=resolution.replacement_object_value)),
                            "epistemic_status": "approved_fact",
                            "valid_from": (
                                ensure_utc(resolution.valid_from)
                                if resolution.valid_from is not None
                                else winning_base.valid_from
                            ),
                            "recorded_at": now,
                            "superseded_at": None,
                            "superseded_by": None,
                            "created_by": eff.user_id,
                        },
                    )
                    # Supersede all competing active claims (preserving full bitemporal system-time history!)
                    for cid, clm in rivals.items():
                        if clm.superseded_at is None:
                            update_vals: dict[str, Any] = {
                                "superseded_at": format_utc(now),
                                "superseded_by": approved_id,
                            }
                            if resolution.close_prior_valid_to is not None and clm.epistemic_status == "approved_fact":
                                update_vals["valid_to"] = format_utc(resolution.close_prior_valid_to)
                            await conn.execute(
                                t_claims.update().where(t_claims.c.claim_id == cid).values(**update_vals)
                            )
                    await self._insert_claim_conn(conn, approved_claim)
                    member_ids.append(approved_id)
                    await conn.execute(
                        t_conflict_set_members.insert().values(
                            conflict_set_id=resolution.conflict_set_id, claim_id=approved_id
                        )
                    )
                    member_claims[approved_id] = approved_claim
                    final_winner_id = approved_id
                else:
                    final_winner_id = winning_base.claim_id
                    for cid, clm in rivals.items():
                        if cid != final_winner_id and clm.superseded_at is None:
                            await conn.execute(
                                t_claims.update()
                                .where(t_claims.c.claim_id == cid)
                                .values(superseded_at=format_utc(now), superseded_by=final_winner_id)
                            )

                await conn.execute(
                    t_conflict_sets.update()
                    .where(t_conflict_sets.c.conflict_set_id == resolution.conflict_set_id)
                    .values(
                        status="resolved",
                        winning_claim_id=final_winner_id,
                        resolution_rationale=resolution.rationale,
                        resolved_by=eff.user_id,
                        resolved_at=format_utc(now),
                    )
                )
                await self._bump_data_epoch_conn(
                    conn, reason=f"resolve_conflict:{resolution.conflict_set_id}", actor=eff.user_id
                )

                # Reload updated member claims
                refreshed_rows = (
                    await conn.execute(select(t_claims).where(t_claims.c.claim_id.in_(member_ids)))
                ).fetchall()
                sanitized_claims = [
                    san
                    for r in refreshed_rows
                    if (san := self.policy.sanitize_claim_for_principal(eff, self._row_to_claim(r))) is not None
                ]

                return ConflictSet(
                    conflict_set_id=cs_row.conflict_set_id,
                    subject_id=cs_row.subject_id,
                    predicate=cs_row.predicate,
                    context_purpose=cs_row.context_purpose,
                    scope_type=cs_row.scope_type,
                    scope_id=cs_row.scope_id,
                    status="resolved",
                    claim_ids=[c.claim_id for c in sanitized_claims],
                    claims=sanitized_claims,
                    winning_claim_id=final_winner_id,
                    resolution_rationale=resolution.rationale,
                    resolved_by=eff.user_id,
                    resolved_at=now,
                    created_at=cs_row.created_at,
                    summary=cs_row.summary,
                )
