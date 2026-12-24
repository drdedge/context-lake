"""Daily totals of reads and searches (``context_core.usage`` decides what is counted and who sees it)."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from typing import Any

from sqlalchemy import Table, delete, func, select, text

from context_storage.store_base import StoreBase
from context_storage.store_schema import t_entities, t_usage_pages, t_usage_searches, t_usage_topics


class UsageStore:
    """Rows of the three usage tables. Shares the store's connections and write lock."""

    def __init__(self, store: StoreBase) -> None:
        self._store: Any = store

    @staticmethod
    async def _add(conn: Any, table: Table, rows: list[tuple[Any, ...]]) -> None:
        """Add rows to the totals in one statement: a busy minute has thousands, and nobody else can write meanwhile."""
        if not rows:
            return
        names = [c.name for c in table.columns]
        keys = [c.name for c in table.primary_key.columns]
        totals = ", ".join(f"{n} = {table.name}.{n} + excluded.{n}" for n in names if n not in keys)
        await conn.execute(
            text(  # SQLite and PostgreSQL both read this
                f"INSERT INTO {table.name} ({', '.join(names)}) VALUES ({', '.join(f':{n}' for n in names)}) "
                f"ON CONFLICT ({', '.join(keys)}) DO UPDATE SET {totals}"
            ),
            # in one order, so that two servers saving at once wait for each other instead of locking up
            [dict(zip(names, row, strict=True)) for row in sorted(rows)],
        )

    async def add_usage(
        self,
        pages: Mapping[tuple[str, str, str, str, str], tuple[int, int]],
        searches: Mapping[tuple[str, str, str, str, str], int],
        topics: Mapping[tuple[str, str, str], int],
    ) -> None:
        await self._store._ensure_init()
        async with self._store._write_lock:
            async with self._store._engine.begin() as conn:
                await self._add(conn, t_usage_pages, [(*key, *counts) for key, counts in pages.items()])
                await self._add(conn, t_usage_searches, [(*key, n) for key, n in searches.items()])
                await self._add(conn, t_usage_topics, [(*key, n) for key, n in topics.items()])

    async def _between(self, table: Table, since: str, before: str) -> list[dict[str, Any]]:
        await self._store._ensure_init()
        keys = [c for c in table.primary_key.columns if c.name != "day"]
        totals = [func.sum(c).label(c.name) for c in table.columns if not c.primary_key]
        found = (
            select(*keys, *totals, func.min(table.c.day).label("first_day"))
            .where(table.c.day >= since, table.c.day < before).group_by(*keys)
        )
        async with self._store._engine.connect() as conn:
            return [dict(r) for r in (await conn.execute(found)).mappings()]

    async def page_usage(self, since: str, before: str) -> list[dict[str, Any]]:
        return await self._between(t_usage_pages, since, before)

    async def search_usage(self, since: str, before: str) -> list[dict[str, Any]]:
        return await self._between(t_usage_searches, since, before)

    async def topic_usage(self, since: str, before: str) -> list[dict[str, Any]]:
        await self._store._ensure_init()
        week = t_usage_topics.c.week
        async with self._store._engine.connect() as conn:
            return [dict(r) for r in (await conn.execute(select(t_usage_topics).where(week >= since, week < before))).mappings()]

    async def page_access(self, pages: Collection[str]) -> dict[str, tuple[str, frozenset[str]]]:
        await self._store._ensure_init()
        c, keys, out = t_entities.c, list(pages), {}
        async with self._store._engine.connect() as conn:
            for i in range(0, len(keys), 500):
                found = select(c.canonical_key, c.wall_side, c.read_acl_groups_json).where(c.canonical_key.in_(keys[i:i + 500]))
                out |= {key: (side, frozenset(json.loads(groups))) for key, side, groups in await conn.execute(found)}
        return out

    async def clear_usage(self, before: str) -> None:
        await self._store._ensure_init()
        async with self._store._write_lock:
            async with self._store._engine.begin() as conn:
                for table in (t_usage_pages, t_usage_searches):
                    await conn.execute(delete(table).where(table.c.day < before))
                await conn.execute(delete(t_usage_topics).where(t_usage_topics.c.week < before))
