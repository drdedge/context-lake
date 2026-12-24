"""The personal layer: memories and watchlists. Only the owner can read them."""

from __future__ import annotations

import json
import uuid
from typing import Any

from context_core.compression import ensure_utc, format_utc, utc_now
from context_core.exceptions import AuthenticationError, NotFoundError
from context_core.models import (
    MemoryRecord,
    MemoryUpsertInput,
    Principal,
    WatchlistRecord,
    WatchlistUpdateInput,
)
from sqlalchemy import delete, select

from context_storage._store_common import compute_watchlist_alerts
from context_storage.store_base import StoreBase
from context_storage.store_schema import t_personal_memories, t_personal_watchlists


class PersonalRecords(StoreBase):
    """The personal layer: memories and watchlists. Only the owner can read them."""

    @staticmethod
    def _row_to_memory(row: Any) -> MemoryRecord:
        meta = json.loads(getattr(row, "meta_json", None) or "{}")
        return MemoryRecord(
            **{k: meta[k] for k in ("memory_type", "description", "origin", "external_key") if k in meta},
            memory_id=row.memory_id,
            user_id=row.user_id,
            scope_type=row.scope_type,
            skill_id=row.skill_id,
            key=row.key,
            content=row.content,
            tags=json.loads(row.tags_json),
            linked_entity_ids=json.loads(row.linked_entity_ids_json),
            linked_topic_ids=json.loads(row.linked_topic_ids_json),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _memory_meta_json(m: Any) -> str:
        return json.dumps(
            {
                "memory_type": m.memory_type,
                "description": m.description,
                "origin": m.origin,
                "external_key": m.external_key,
            }
        )

    async def seed_memory_raw(self, memory: MemoryRecord) -> MemoryRecord:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(t_personal_memories).where(t_personal_memories.c.memory_id == memory.memory_id)
                )
                await conn.execute(
                    t_personal_memories.insert().values(
                        memory_id=memory.memory_id,
                        user_id=memory.user_id,
                        scope_type=memory.scope_type,
                        skill_id=memory.skill_id,
                        key=memory.key,
                        content=memory.content,
                        tags_json=json.dumps(memory.tags),
                        linked_entity_ids_json=json.dumps(memory.linked_entity_ids),
                        linked_topic_ids_json=json.dumps(memory.linked_topic_ids),
                        created_at=format_utc(memory.created_at),
                        updated_at=format_utc(memory.updated_at),
                        meta_json=self._memory_meta_json(memory),
                    )
                )
        return memory

    async def seed_watchlist_raw(self, wl: WatchlistRecord) -> WatchlistRecord:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(t_personal_watchlists).where(t_personal_watchlists.c.user_id == wl.user_id)
                )
                await conn.execute(
                    t_personal_watchlists.insert().values(
                        user_id=wl.user_id,
                        entity_ids_json=json.dumps(wl.entity_ids),
                        topic_ids_json=json.dumps(wl.topic_ids),
                        source_ids_json=json.dumps(wl.source_ids),
                        updated_at=format_utc(wl.updated_at),
                    )
                )
        return wl

    async def upsert_memory(
        self, record: MemoryUpsertInput, *, principal: Principal
    ) -> MemoryRecord:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        self.policy.authorize_memory_access(eff)

        now = utc_now()
        mem_key = record.key or record.external_key or ""
        async with self._write_lock:
            async with self._engine.begin() as conn:
                existing_row = None
                if record.memory_id:
                    existing_row = (
                        await conn.execute(
                            select(t_personal_memories).where(
                                t_personal_memories.c.memory_id == record.memory_id
                            )
                        )
                    ).first()
                    if existing_row is not None and existing_row.user_id != eff.user_id:
                        raise NotFoundError(f"Memory not found: {record.memory_id}")
                else:
                    existing_row = (
                        await conn.execute(
                            select(t_personal_memories).where(
                                (t_personal_memories.c.user_id == eff.user_id)
                                & (t_personal_memories.c.scope_type == record.scope_type)
                                & (t_personal_memories.c.key == mem_key)
                            )
                        )
                    ).first()

                mem_id = (
                    existing_row.memory_id
                    if existing_row is not None
                    else (record.memory_id or f"mem-{uuid.uuid4().hex[:12]}")
                )
                created_at = ensure_utc(existing_row.created_at) if existing_row is not None else now
                mem = MemoryRecord(
                    memory_id=mem_id,
                    user_id=eff.user_id,
                    scope_type=record.scope_type,
                    skill_id=record.skill_id,
                    key=mem_key,
                    memory_type=record.memory_type,
                    description=record.description,
                    origin=record.origin,
                    external_key=record.external_key,
                    content=record.content,
                    tags=list(record.tags),
                    linked_entity_ids=list(record.linked_entity_ids),
                    linked_topic_ids=list(record.linked_topic_ids),
                    created_at=created_at or now,
                    updated_at=now,
                )
                await conn.execute(
                    delete(t_personal_memories).where(t_personal_memories.c.memory_id == mem.memory_id)
                )
                await conn.execute(
                    t_personal_memories.insert().values(
                        memory_id=mem.memory_id,
                        user_id=mem.user_id,
                        scope_type=mem.scope_type,
                        skill_id=mem.skill_id,
                        key=mem.key,
                        content=mem.content,
                        tags_json=json.dumps(mem.tags),
                        linked_entity_ids_json=json.dumps(mem.linked_entity_ids),
                        linked_topic_ids_json=json.dumps(mem.linked_topic_ids),
                        created_at=format_utc(mem.created_at),
                        updated_at=format_utc(mem.updated_at),
                        meta_json=self._memory_meta_json(mem),
                    )
                )
                await self._bump_data_epoch_conn(conn, reason=f"upsert_memory:{mem.memory_id}", actor=eff.user_id)
        return mem

    async def get_memory(self, memory_id: str, *, principal: Principal) -> MemoryRecord | None:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            raise AuthenticationError("Revoked principal cannot access personal memory")
        if not self.policy.is_memory_allowed(eff):
            return None
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(t_personal_memories).where(
                        (t_personal_memories.c.memory_id == memory_id)
                        & (t_personal_memories.c.user_id == eff.user_id)
                    )
                )
            ).first()
        return self._row_to_memory(row) if row is not None else None

    async def list_memories(
        self, *, principal: Principal, skill_id: str | None = None
    ) -> list[MemoryRecord]:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            raise AuthenticationError("Revoked principal cannot access personal memory")
        if not self.policy.is_memory_allowed(eff):
            return []
        async with self._engine.connect() as conn:
            stmt = select(t_personal_memories).where(t_personal_memories.c.user_id == eff.user_id)
            if skill_id is not None:
                stmt = stmt.where(
                    (t_personal_memories.c.skill_id == skill_id)
                    | (t_personal_memories.c.scope_type == "user")
                )
            rows = (await conn.execute(stmt)).fetchall()
        out = [self._row_to_memory(r) for r in rows]
        out.sort(key=lambda m: (-m.updated_at.timestamp(), m.memory_id))
        return out

    async def delete_memory(self, memory_id: str, *, principal: Principal) -> bool:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        self.policy.authorize_memory_access(eff)
        async with self._write_lock:
            async with self._engine.begin() as conn:
                res = await conn.execute(
                    delete(t_personal_memories).where(
                        (t_personal_memories.c.memory_id == memory_id)
                        & (t_personal_memories.c.user_id == eff.user_id)
                    )
                )
                deleted = (res.rowcount or 0) > 0
                if deleted:
                    await self._bump_data_epoch_conn(
                        conn, reason=f"delete_memory:{memory_id}", actor=eff.user_id
                    )
                return deleted

    async def get_watchlist(self, *, principal: Principal) -> WatchlistRecord:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            raise AuthenticationError("Revoked principal cannot access watchlist")
        if not self.policy.is_memory_allowed(eff):
            return WatchlistRecord(user_id=eff.user_id)
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(t_personal_watchlists).where(t_personal_watchlists.c.user_id == eff.user_id)
                )
            ).first()
        if row is None:
            wl = WatchlistRecord(user_id=eff.user_id)
        else:
            wl = WatchlistRecord(
                user_id=row.user_id,
                entity_ids=json.loads(row.entity_ids_json),
                topic_ids=json.loads(row.topic_ids_json),
                source_ids=json.loads(row.source_ids_json),
                updated_at=row.updated_at,
            )
        # Recompute strictly post-ACL alerts
        auth_entities = {e.entity_id: e for e in await self.list_entities(principal=eff, limit=None)}
        auth_claims = await self.query_claims(principal=eff, include_superseded=False)
        auth_conflicts = await self.list_conflicts(principal=eff, status="open")
        auth_attachments = await self.list_topic_attachments(principal=eff)
        wl.alerts = compute_watchlist_alerts(
            wl,
            principal=eff,
            policy=self.policy,
            entities=auth_entities,
            claims=auth_claims,
            conflicts=auth_conflicts,
            attachments=auth_attachments,
        )
        return wl

    async def put_watchlist(
        self, watchlist: WatchlistUpdateInput, *, principal: Principal
    ) -> WatchlistRecord:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        self.policy.authorize_memory_access(eff)
        now = utc_now()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(t_personal_watchlists).where(t_personal_watchlists.c.user_id == eff.user_id)
                )
                await conn.execute(
                    t_personal_watchlists.insert().values(
                        user_id=eff.user_id,
                        entity_ids_json=json.dumps(list(dict.fromkeys(watchlist.entity_ids))),
                        topic_ids_json=json.dumps(list(dict.fromkeys(watchlist.topic_ids))),
                        source_ids_json=json.dumps(list(dict.fromkeys(watchlist.source_ids))),
                        updated_at=format_utc(now),
                    )
                )
                await self._bump_data_epoch_conn(conn, reason=f"put_watchlist:{eff.user_id}", actor=eff.user_id)
        return await self.get_watchlist(principal=eff)
