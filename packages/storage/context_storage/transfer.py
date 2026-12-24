"""Reads and replaces a whole SQL database as plain rows. Fills TransferPort for ``context_storage.move``."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractContextManager, asynccontextmanager, nullcontext
from typing import Any

from sqlalchemy import delete, select

from context_storage.sql_store import SqlStore
from context_storage.store_schema import (
    metadata,
    t_acl_set_groups,
    t_acl_sets,
    t_claims,
    t_entities,
    t_system_epochs,
    t_vocab_terms,
)
from context_storage.version_ledger import SqlVersionLedger, ledger_metadata

#: Worked out again from each record's own access rules, so a mistake here could not be carried across.
_DERIVED_TABLES = {t_acl_sets.name, t_acl_set_groups.name}
_DERIVED_COLUMNS = {(t_entities.name, "acl_set_id"), (t_claims.name, "acl_set_id"), ("vc_record_versions", "id")}
#: What a new lake holds before anyone uses it.
_STARTING_TABLES = {t_system_epochs.name, t_vocab_terms.name}
_BATCH = 1000


class SqlTransfer:
    def __init__(
        self,
        store: SqlStore,
        ledger: SqlVersionLedger,
        hold: Callable[[], AbstractContextManager[None]] = nullcontext,
    ) -> None:
        self.hold = hold
        self._store = store
        self._ledger = ledger
        self._records = {n: t for n, t in metadata.tables.items() if n not in _DERIVED_TABLES}
        self._history = dict(ledger_metadata.tables)
        self.tables = (*sorted(self._records), *sorted(self._history))

    async def used_tables(self) -> list[str]:
        await self._store.initialize()
        used = []
        async with self._store._engine.connect() as conn:
            for name, table in self._records.items():
                if name not in _STARTING_TABLES and (await conn.execute(select(table).limit(1))).first() is not None:
                    used.append(name)
        with self._ledger._read() as ledger:
            used += [n for n, t in self._history.items() if ledger.execute(select(t).limit(1)).first() is not None]
        return sorted(used)

    async def read(self, table: str) -> AsyncIterator[list[dict[str, Any]]]:
        t = self._records[table] if table in self._records else self._history[table]
        columns = [c for c in t.columns if (table, c.name) not in _DERIVED_COLUMNS]
        stmt = select(*columns).order_by(*t.primary_key.columns)
        if table in self._records:
            await self._store.initialize()
            async with self._store._engine.connect() as conn:
                async for rows in (await conn.stream(stmt)).mappings().partitions(_BATCH):
                    yield [dict(r) for r in rows]
        else:
            with self._ledger._read() as ledger:
                for batch in ledger.execution_options(yield_per=_BATCH).execute(stmt).mappings().partitions():
                    yield [dict(r) for r in batch]

    @asynccontextmanager
    async def replace_all(self) -> AsyncIterator[Callable[[str, list[dict[str, Any]]], Awaitable[None]]]:
        store = self._store
        await store.initialize()
        async with store._write_lock, store._engine.begin() as conn:
            with self._ledger._write() as ledger:
                for t in metadata.sorted_tables:
                    await conn.execute(delete(t))
                for t in ledger_metadata.sorted_tables:
                    ledger.execute(delete(t))
                access_sets: dict[str, int] = {}

                async def write(table: str, rows: list[dict[str, Any]]) -> None:
                    if table in self._history:
                        ledger.execute(self._history[table].insert(), rows)
                        return
                    if table == t_entities.name:
                        acls = [(r["wall_side"], json.loads(r["read_acl_groups_json"])) for r in rows]
                    elif table == t_claims.name:
                        found = [json.loads(r["acl_json"]) for r in rows]
                        acls = [(a.get("wall_side", "public_side"), a.get("read_acl_groups") or []) for a in found]
                    else:
                        await conn.execute(self._records[table].insert(), rows)
                        return
                    ids = [await store._acl_set_id_conn(conn, wall, groups, access_sets) for wall, groups in acls]
                    await conn.execute(
                        self._records[table].insert(), [r | {"acl_set_id": n} for r, n in zip(rows, ids, strict=True)]
                    )

                yield write
