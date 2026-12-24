"""Curation suggestions (derived rows; dismissals persist).

Suggestions are recomputed from memories and layer claims by ``context_core.curation``. Each has a
stable fingerprint, so regenerating is idempotent: an existing row keeps its status (a dismissed or
accepted fingerprint is never re-opened), open rows that are no longer detected are pruned, and a
snooze lapses back to open when it expires. Auto-merge notifications for stewards live here too.

The table shares the store's connections and write lock.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import delete, select

from context_core.curation_kinds import DERIVED_KINDS, NOTIFICATION_KIND

from context_storage.store_base import StoreBase
from context_storage.store_schema import t_claims, t_curation_suggestions, t_entities, t_personal_memories

STATUSES = ("open", "accepted", "dismissed", "snoozed")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def suggestion_id_for(fingerprint: str) -> str:
    """Stable id for a fingerprint (hex fingerprints keep their prefix; anything else is hashed)."""
    if len(fingerprint) == 64 and all(ch in "0123456789abcdef" for ch in fingerprint):
        return "sug-" + fingerprint[:16]
    return "sug-" + hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:16]


class CurationStore:
    """Thin persistence for curation suggestions plus the raw (unfiltered) reads the detectors need.

    The raw reads bypass per-caller ACLs on purpose: detectors run server-side and only ever hand
    owners counts and stewards claims they can already read. Never return their rows to a caller.
    """

    def __init__(self, store: StoreBase) -> None:
        self._store: Any = store
        self.last_epoch: int | None = None

    def _row(self, r: Any) -> dict[str, Any]:
        payload = json.loads(r.payload_json or "{}")
        status = r.status
        if status == "snoozed" and r.snooze_until and r.snooze_until <= _now():
            status = "open"
        return {
            **payload,
            "id": r.suggestion_id,
            "kind": r.kind,
            "fingerprint": r.fingerprint,
            "target_type": r.target_type,
            "target_id": r.target_id,
            "status": status,
            "snooze_until": r.snooze_until if status == "snoozed" else None,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        }

    # ------------------------------------------------------------------ writes
    async def sync_derived(self, suggestions: Iterable[dict[str, Any]]) -> dict[str, int]:
        """Upsert derived suggestions by fingerprint and prune open ones no longer detected."""
        await self._store._ensure_init()
        t = t_curation_suggestions
        now = _now()
        fresh = {s["fingerprint"]: s for s in suggestions}
        created = updated = pruned = 0
        async with self._store._write_lock:
            async with self._store._engine.begin() as conn:
                rows = (await conn.execute(select(t).where(t.c.kind.in_(sorted(DERIVED_KINDS))))).fetchall()
                existing = {r.fingerprint: r for r in rows}
                for fp, s in fresh.items():
                    payload = json.dumps(s.get("payload") or {}, sort_keys=True, default=str)
                    row = existing.get(fp)
                    if row is None:
                        await conn.execute(
                            t.insert().values(
                                suggestion_id=s.get("id") or suggestion_id_for(fp),
                                kind=s["kind"],
                                fingerprint=fp,
                                target_type=s["target_type"],
                                target_id=s["target_id"],
                                payload_json=payload,
                                status="open",
                                snooze_until=None,
                                created_at=now,
                                updated_at=now,
                            )
                        )
                        created += 1
                        continue
                    values: dict[str, Any] = {}
                    if row.payload_json != payload:
                        values["payload_json"] = payload
                    if row.status == "snoozed" and row.snooze_until and row.snooze_until <= now:
                        values.update(status="open", snooze_until=None)
                    if values:
                        values["updated_at"] = now
                        await conn.execute(t.update().where(t.c.fingerprint == fp).values(**values))
                        updated += 1
                stale = [fp for fp, r in existing.items() if fp not in fresh and r.status in ("open", "snoozed")]
                if stale:
                    await conn.execute(delete(t).where(t.c.fingerprint.in_(stale)))
                    pruned = len(stale)
        return {"created": created, "updated": updated, "pruned": pruned}

    async def add_notification(
        self, *, fingerprint: str, target_id: str, payload: dict[str, Any], kind: str = NOTIFICATION_KIND
    ) -> str:
        """Insert a non-derived inbox item (e.g. an auto-merge for a unit's stewards) once."""
        await self._store._ensure_init()
        t = t_curation_suggestions
        now = _now()
        sid = suggestion_id_for(fingerprint)
        async with self._store._write_lock:
            async with self._store._engine.begin() as conn:
                if (await conn.execute(select(t.c.suggestion_id).where(t.c.fingerprint == fingerprint))).first():
                    return sid
                await conn.execute(
                    t.insert().values(
                        suggestion_id=sid,
                        kind=kind,
                        fingerprint=fingerprint,
                        target_type="unit",
                        target_id=target_id,
                        payload_json=json.dumps(payload, sort_keys=True, default=str),
                        status="open",
                        snooze_until=None,
                        created_at=now,
                        updated_at=now,
                    )
                )
        return sid

    async def set_status(self, suggestion_id: str, status: str, *, snooze_until: str | None = None) -> None:
        if status not in STATUSES:
            raise ValueError(f"Unknown status {status!r}")
        await self._store._ensure_init()
        t = t_curation_suggestions
        async with self._store._write_lock:
            async with self._store._engine.begin() as conn:
                await conn.execute(
                    t.update()
                    .where(t.c.suggestion_id == suggestion_id)
                    .values(status=status, snooze_until=snooze_until if status == "snoozed" else None, updated_at=_now())
                )

    # ------------------------------------------------------------------ reads
    async def get(self, suggestion_id: str) -> dict[str, Any] | None:
        await self._store._ensure_init()
        t = t_curation_suggestions
        async with self._store._engine.connect() as conn:
            r = (await conn.execute(select(t).where(t.c.suggestion_id == suggestion_id))).first()
        return self._row(r) if r is not None else None

    async def list_for_targets(
        self,
        targets: Iterable[tuple[str, str]],
        *,
        kinds: Iterable[str] | None = None,
        statuses: Iterable[str] = ("open",),
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        pairs = {(tt, tid) for tt, tid in targets}
        if not pairs:
            return []
        await self._store._ensure_init()
        t = t_curation_suggestions
        stmt = select(t).where(t.c.target_id.in_(sorted({tid for _, tid in pairs})))
        if kinds is not None:
            stmt = stmt.where(t.c.kind.in_(sorted(set(kinds))))
        async with self._store._engine.connect() as conn:
            rows = (await conn.execute(stmt.order_by(t.c.updated_at.desc(), t.c.suggestion_id))).fetchall()
        wanted = set(statuses)
        out = []
        for r in rows:
            if (r.target_type, r.target_id) not in pairs:
                continue
            item = self._row(r)
            if item["status"] in wanted:
                out.append(item)
            if len(out) >= limit:
                break
        return out

    async def all_memories(self) -> list[Any]:
        """Every personal memory (server-side only: detectors never return other people's text)."""
        await self._store._ensure_init()
        async with self._store._engine.connect() as conn:
            rows = (await conn.execute(select(t_personal_memories))).fetchall()
        return [self._store._row_to_memory(r) for r in rows]

    async def pages_of_type(self, entity_type: str) -> list[Any]:
        """Every live page of one type, unfiltered (server-side only: detectors return counts, not text)."""
        await self._store._ensure_init()
        stmt = select(t_entities).where(t_entities.c.entity_type == entity_type).where(t_entities.c.status != "archived")
        async with self._store._engine.connect() as conn:
            rows = (await conn.execute(stmt)).fetchall()
        return [self._store._row_to_entity(r) for r in rows]

    async def layer_claims(self, scope_types: Iterable[str] = ("team", "bu", "firm")) -> list[Any]:
        """Current (not superseded) claims at the given layers, unfiltered. Shared objects: read them only."""
        await self._store._ensure_init()
        wanted = set(scope_types)
        return [c for _, c in await self._store._all_claims() if c.scope_type in wanted and c.superseded_at is None]
