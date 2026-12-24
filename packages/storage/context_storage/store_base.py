"""Connections, caching, access sets and vocabulary, shared by every part of the store.

Standard SQL through SQLAlchemy, with nothing here for one particular database. What differs between
databases is in the methods marked "Hook", which ``sqlite_store`` and ``postgres_store`` fill in.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import weakref
from pathlib import Path
from typing import Any, Sequence

from context_core.compression import format_utc, utc_now
from context_core.models import PolicyEpochState, Principal, WallSide
from context_core.org import FIRM_ALL_GROUP
from context_core.policy import PolicyEngine, wall_allows
from context_core.vocabulary import VocabTerm, default_terms
from sqlalchemy import delete, event, select
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from context_storage._vocab_common import VocabularyStoreMixin
from context_storage.store_schema import (
    ix_claims_channel_scope,
    metadata,
    t_acl_set_groups,
    t_acl_sets,
    t_claims,
    t_entities,
    t_system_epochs,
    t_vocab_terms,
)


def acl_signature(wall_side: Any, groups: Sequence[str]) -> tuple[str, str, list[str]]:
    """(signature, wall_side, sorted unique groups) for an ACL set."""
    wall = wall_side.value if hasattr(wall_side, "value") else str(wall_side)
    clean = sorted({str(g) for g in groups if g})
    return wall + "|" + "\x1f".join(clean), wall, clean


_WRITE_SQL = re.compile(
    r"^\s*(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)\s+[\"\[`]?(\w+)",
    re.IGNORECASE,
)
_READ_SQL = re.compile(r"^\s*(?:SELECT|PRAGMA|WITH|EXPLAIN|BEGIN|COMMIT|ROLLBACK|SAVEPOINT|RELEASE)\b", re.IGNORECASE)

#: Upper bound on how long a cached full-table scan is reused, whatever the change detection says.
SCAN_CACHE_TTL_SECONDS = 5.0


class _ReleaseHookLock(asyncio.Lock):
    """asyncio.Lock that runs a callback just before each release (i.e. after a write committed)."""

    def __init__(self, on_release: Any) -> None:
        super().__init__()
        self._on_release = on_release

    def release(self) -> None:
        try:
            self._on_release()
        finally:
            super().release()


class StoreBase(VocabularyStoreMixin):
    """What every part of the store needs."""

    #: True when the whole database lives in one connection (SQLite in memory), so that every caller shares it.
    _one_connection = False

    def __init__(self, database_url: str | URL, *, policy: PolicyEngine | None = None, repo_root: Path | None = None) -> None:
        self.database_url = database_url
        self.policy = policy or PolicyEngine()
        self.repo_root = repo_root or Path(__file__).resolve().parents[3]
        # The pooled engine is bound to the event loop that first uses it (aiosqlite connections and
        # the pool queue are loop-bound). Calls from any other running loop (for example asyncio.run in a
        # worker thread) get their own NullPool engine,
        # which is how every call behaved before pooling.
        self._pooled_engine: AsyncEngine | None = None
        self._pooled_loop: asyncio.AbstractEventLoop | None = None
        self._other_engines: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, AsyncEngine] = (
            weakref.WeakKeyDictionary()
        )
        self._fallback_engine: AsyncEngine | None = None

        self._initialized = False
        self._write_lock = _ReleaseHookLock(self._after_own_write)
        # Read cache for full-table scans (entities, claims).
        # - Writes by this store: every INSERT/UPDATE/DELETE this engine executes bumps a per-table
        #   counter (any other write statement bumps all tables), so they invalidate exactly.
        # - Writes by anything else (another store instance, another process): noticed by _change_counter.
        #   Our own commits may move it too, so it is read again after each of our writes; a foreign
        #   commit landing in that same instant could be missed, which SCAN_CACHE_TTL_SECONDS bounds.
        # Nothing is cached for a table that a write in progress has touched, and a load is only cached if
        # its key did not move while it ran. Writes to other tables don't matter: every page someone reads
        # writes a receipt, so on a busy lake there is nearly always some write in progress.
        self._scan_cache: dict[str, tuple[tuple[int, int, int], float, list[Any]]] = {}
        self._scan_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = weakref.WeakKeyDictionary()
        self._converted: dict[str, dict[Any, tuple[Any, Any]]] = {}
        self._table_writes: dict[str, int] = {}
        self._any_writes = 0
        self._finished_writes: tuple[dict[str, int], int] = ({}, 0)  # both counts, when the last write finished
        self._foreign_writes = 0
        self._own_change_counter: int | None = None
        self._new_vocab_terms: list[VocabTerm] = []

    # -- hooks: what differs between databases ------------------------------------------------------

    def _engine_options(self, *, pooled: bool) -> dict[str, Any]:
        """Hook: arguments for ``create_async_engine``. ``pooled`` is False for callers on a second event loop."""
        return {"pool_size": 5, "max_overflow": 10, "pool_pre_ping": True} if pooled else {"poolclass": NullPool}

    def _configure_engine(self, engine: AsyncEngine) -> None:
        """Hook: listeners that set up each new connection."""

    async def _before_tables(self, conn: Any) -> None:
        """Hook: runs once at start-up, before missing tables are made."""

    async def _upgrade_tables(self, conn: Any) -> None:
        """Hook: brings tables made by an older version up to date."""

    def _change_counter(self) -> int | None:
        """Hook: a number that moves when another process commits, read without waiting.

        None means it could not be read just now, and nothing is cached. A database that lets only one lake
        use it at a time can return a constant.
        """
        raise NotImplementedError

    # ----------------------------------------------------------------------------------------------

    def _make_engine(self, *, pooled: bool) -> AsyncEngine:
        engine = create_async_engine(self.database_url, hide_parameters=True, **self._engine_options(pooled=pooled))
        self._configure_engine(engine)

        @event.listens_for(engine.sync_engine, "before_cursor_execute")
        def _track_writes(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
            m = _WRITE_SQL.match(statement)
            if m:
                name = m.group(1).lower()
                self._table_writes[name] = self._table_writes.get(name, 0) + 1
            elif not _READ_SQL.match(statement):
                self._any_writes += 1  # DDL or anything unrecognised: invalidate everything

        return engine

    @property
    def _engine(self) -> AsyncEngine:
        if self._one_connection:
            if self._fallback_engine is None:
                self._fallback_engine = self._make_engine(pooled=False)
            return self._fallback_engine
        try:
            loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is None:
            if self._fallback_engine is None:
                self._fallback_engine = self._make_engine(pooled=False)
            return self._fallback_engine
        if self._pooled_engine is None or self._pooled_loop is None or self._pooled_loop.is_closed():
            # First loop to use the store (or the previous owner loop has gone): it owns the pool
            self._pooled_engine = self._make_engine(pooled=True)
            self._pooled_loop = loop
        if loop is self._pooled_loop:
            return self._pooled_engine
        engine = self._other_engines.get(loop)
        if engine is None:
            engine = self._make_engine(pooled=False)
            self._other_engines[loop] = engine
        return engine

    async def initialize(self) -> None:
        if self._initialized:
            return
        async with self._write_lock:
            if self._initialized:
                return
            async with self._engine.begin() as conn:
                await self._before_tables(conn)
                await conn.run_sync(metadata.create_all)
                await self._upgrade_tables(conn)
                await conn.run_sync(lambda c: ix_claims_channel_scope.create(c, checkfirst=True))  # an older lake has none
                await self._fill_acl_sets(conn)
                if (await conn.execute(select(t_vocab_terms.c.term_id).limit(1))).first() is None:
                    await self._vocab_save_conn(conn, default_terms())
                row = (await conn.execute(select(t_system_epochs).where(t_system_epochs.c.id == 1))).first()
                if row is None:
                    await conn.execute(
                        t_system_epochs.insert().values(
                            id=1,
                            data_epoch=1,
                            policy_epoch=1,
                            updated_at=format_utc(utc_now()),
                            last_reason="initialize",
                            last_actor="system",
                        )
                    )
            self._initialized = True

    async def close(self) -> None:
        self._scan_cache.clear()
        self._converted.clear()
        try:
            current: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            current = None
        if self._pooled_engine is not None:
            if current is not None and current is self._pooled_loop:
                await self._pooled_engine.dispose()
            else:
                # Owned by another (possibly closed) loop: release the handles without awaiting
                await self._pooled_engine.dispose(close=False)
            self._pooled_engine = None
            self._pooled_loop = None
        for engine in list(self._other_engines.values()):
            await engine.dispose(close=False)
        self._other_engines.clear()
        if self._fallback_engine is not None:
            await self._fallback_engine.dispose()
            self._fallback_engine = None
        self._initialized = False

    def _after_own_write(self) -> None:
        """Read the change counter again after this store's own commit, so it is not seen as someone else's."""
        counter = self._change_counter()
        if counter is None:
            self._foreign_writes += 1
        self._own_change_counter = counter
        self._finished_writes = (dict(self._table_writes), self._any_writes)

    def _being_written(self, *tables: str) -> bool:
        """Whether a write in progress has touched any of these tables. It is counted before it commits."""
        finished, any_finished = self._finished_writes
        return self._write_lock.locked() and (
            self._any_writes != any_finished or any(self._table_writes.get(t, 0) != finished.get(t, 0) for t in tables)
        )

    def _cache_key(self, table: str) -> tuple[int, int, int] | None:
        """Current cache key for ``table``, or None while it is being written (no caching then)."""
        if self._being_written(table):
            return None
        if self._write_lock.locked():
            # Our own commit may just have moved the change counter, so look at it once the write is over
            return (self._table_writes.get(table, 0), self._any_writes, self._foreign_writes)
        counter = self._change_counter()
        if counter is None:
            return None
        if counter != self._own_change_counter:
            # Someone else committed since our last look
            self._foreign_writes += 1
            self._own_change_counter = counter
        return (self._table_writes.get(table, 0), self._any_writes, self._foreign_writes)

    async def _cached_scan(self, name: str, load: Any, *, max_age: float = SCAN_CACHE_TTL_SECONDS) -> list[Any]:
        """Return the converted rows of a full-table read, reusing them until any write lands.

        ``load`` is an async callable returning the freshly converted list. The cached list is shared,
        so callers must copy (``clone_model``) or sanitize before handing objects out. Callers that
        find it out of date at the same moment take turns: the first loads it and the rest reuse that,
        if nothing was written since.
        """
        if (items := self._cached(name, max_age)) is not None:
            return items
        lock = self._scan_locks.setdefault(asyncio.get_running_loop(), {}).setdefault(name, asyncio.Lock())
        async with lock:
            if (items := self._cached(name, max_age)) is not None:
                return items
            key = self._cache_key(name)
            now = time.monotonic()
            items = await load()
            if key is not None and self._cache_key(name) == key:
                self._scan_cache[name] = (key, now, items)
            return items

    def _cached(self, name: str, max_age: float) -> list[Any] | None:
        key = self._cache_key(name)
        hit = self._scan_cache.get(name)
        if key is None or hit is None or hit[0] != key or time.monotonic() - hit[1] >= max_age:
            return None
        return hit[2]

    def _convert_rows(self, name: str, rows: Sequence[Any], convert: Any) -> list[Any]:
        """``convert(row)`` for each row, reusing the last result for every row that is exactly as it was.

        Reading rows is cheap and turning them into models is not, so after a write only the rows that
        changed are converted again. The first column must be the primary key. Reuse depends only on what
        the database returned just now, so nothing here can be out of date. As with ``_cached_scan``, the
        objects are shared and must not be changed.
        """
        old = self._converted.get(name, {})
        new: dict[Any, tuple[Any, Any]] = {}
        out: list[Any] = []
        for row in rows:
            hit = old.get(row[0])
            if hit is None or hit[0] != row:
                hit = (row, convert(row))
            new[row[0]] = hit
            out.append(hit[1])
        self._converted[name] = new
        return out

    async def _ensure_init(self) -> None:
        if not self._initialized:
            await self.initialize()

    async def _fill_acl_sets(self, conn: Any) -> None:
        """Give every record from before access sets existed its set."""
        memo: dict[str, int] = {}
        for r in (
            await conn.execute(
                select(t_entities.c.entity_id, t_entities.c.wall_side, t_entities.c.read_acl_groups_json).where(
                    t_entities.c.acl_set_id.is_(None)
                )
            )
        ).fetchall():
            acl_id = await self._acl_set_id_conn(conn, r.wall_side, json.loads(r.read_acl_groups_json), memo)
            await conn.execute(t_entities.update().where(t_entities.c.entity_id == r.entity_id).values(acl_set_id=acl_id))
        for r in (
            await conn.execute(select(t_claims.c.claim_id, t_claims.c.acl_json).where(t_claims.c.acl_set_id.is_(None)))
        ).fetchall():
            acl = json.loads(r.acl_json)
            acl_id = await self._acl_set_id_conn(
                conn, acl.get("wall_side", "public_side"), acl.get("read_acl_groups") or [], memo
            )
            await conn.execute(t_claims.update().where(t_claims.c.claim_id == r.claim_id).values(acl_set_id=acl_id))

    async def _acl_set_id_conn(
        self, conn: Any, wall_side: Any, groups: Sequence[str], memo: dict[str, int] | None = None
    ) -> int:
        """Get or create the ACL set for (wall_side, groups). Call inside a write transaction.

        ``memo`` caches lookups for the length of one transaction (bulk import). Nothing is cached
        across transactions, so a rolled-back insert or a replaced database file can't leave a
        stale id behind.
        """
        sig, wall, clean = acl_signature(wall_side, groups)
        if memo is not None and sig in memo:
            return memo[sig]
        row = (await conn.execute(select(t_acl_sets.c.acl_set_id).where(t_acl_sets.c.signature == sig))).first()
        if row is None:
            res = await conn.execute(t_acl_sets.insert().values(signature=sig, wall_side=wall))
            acl_id = int(res.inserted_primary_key[0])
            if clean:
                await conn.execute(
                    t_acl_set_groups.insert(), [{"acl_set_id": acl_id, "group_name": g} for g in clean]
                )
        else:
            acl_id = int(row.acl_set_id)
        if memo is not None:
            memo[sig] = acl_id
        return acl_id

    @staticmethod
    def _readable_acl_sets_query(principal: Principal) -> Any:
        """SELECT of the acl_set_ids this caller may read: the wall matrix plus any-of group match.

        A set with no groups never matches, which keeps the fail-closed rule of PolicyEngine. Groups held
        through a viewer assignment match public-side sets only. Records opened by a topic assignment are
        not in here (see ``_candidate_acl_sets_query``), so using this query alone errs on the closed side.
        """
        return StoreBase._acl_sets_query(principal, sorted(principal.viewer_groups))

    @staticmethod
    def _candidate_acl_sets_query(principal: Principal) -> Any:
        """The readable sets, plus public firm-wide ones if the caller is assigned to a topic.

        Too wide for a topic viewer on its own: every row must still pass PolicyEngine.
        """
        extra = {FIRM_ALL_GROUP} if principal.viewer_record_ids else set()
        return StoreBase._acl_sets_query(principal, sorted(principal.viewer_groups | extra))

    @staticmethod
    def _acl_sets_query(principal: Principal, public_only_groups: Sequence[str]) -> Any:
        walls = [w.value for w in WallSide if wall_allows(principal.wall_side, w)]
        group = t_acl_set_groups.c.group_name
        return (
            select(t_acl_sets.c.acl_set_id)
            .join(t_acl_set_groups, t_acl_set_groups.c.acl_set_id == t_acl_sets.c.acl_set_id)
            .where(t_acl_sets.c.wall_side.in_(walls))
            .where(
                group.in_(sorted(principal.own_groups))
                | (
                    group.in_(list(public_only_groups))
                    & (t_acl_sets.c.wall_side == WallSide.public_side.value)
                )
            )
            .distinct()
        )

    @staticmethod
    def _vocab_row(t: VocabTerm) -> dict[str, Any]:
        return dict(
            term_id=t.term_id,
            vocab=t.vocab,
            key=t.key,
            label=t.label,
            parent_key=t.parent_key,
            description=t.description,
            aliases_json=json.dumps(t.aliases),
            status=t.status,
            merged_into_key=t.merged_into_key,
            attributes_json=json.dumps(t.attributes),
            owner_group=t.owner_group,
            created_by=t.created_by,
            created_at=format_utc(t.created_at),
            updated_at=format_utc(t.updated_at),
        )

    @staticmethod
    def _row_to_term(r: Any) -> VocabTerm:
        return VocabTerm(
            vocab=r.vocab,
            key=r.key,
            label=r.label,
            parent_key=r.parent_key,
            description=r.description,
            aliases=json.loads(r.aliases_json),
            status=r.status,
            merged_into_key=r.merged_into_key,
            attributes=json.loads(r.attributes_json),
            owner_group=r.owner_group,
            created_by=r.created_by,
            created_at=r.created_at,
            updated_at=r.updated_at,
        )

    async def _vocab_save_conn(self, conn: Any, terms: Sequence[VocabTerm]) -> None:
        ids = [t.term_id for t in terms]
        for n in range(0, len(ids), 500):
            await conn.execute(delete(t_vocab_terms).where(t_vocab_terms.c.term_id.in_(ids[n : n + 500])))
        rows = [self._vocab_row(t) for t in terms]
        for n in range(0, len(rows), 1000):
            await conn.execute(t_vocab_terms.insert(), rows[n : n + 1000])

    async def _vocab_load(self) -> list[VocabTerm]:
        await self._ensure_init()
        async with self._engine.connect() as conn:
            return [self._row_to_term(r) for r in (await conn.execute(select(t_vocab_terms))).fetchall()]

    async def _vocab_count(self) -> int:
        await self._ensure_init()
        async with self._engine.connect() as conn:
            return len((await conn.execute(select(t_vocab_terms.c.term_id))).fetchall())

    async def _vocab_save(self, terms: Sequence[VocabTerm]) -> None:
        if not terms:
            return
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await self._vocab_save_conn(conn, terms)

    async def _vocab_replace_all(self, terms: Sequence[VocabTerm]) -> None:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(delete(t_vocab_terms))
                await self._vocab_save_conn(conn, terms)

    async def effective_principal(self, principal: Principal) -> Principal:
        if principal.revoked:
            return principal
        if await self.is_principal_revoked(principal.user_id):
            return principal.model_copy(update={"revoked": True})
        return principal

    async def _bump_policy_epoch_conn(self, conn: Any, *, reason: str, actor: str) -> PolicyEpochState:
        """Record that who-may-see-what changed."""
        row = (await conn.execute(select(t_system_epochs).where(t_system_epochs.c.id == 1))).first()
        assert row is not None
        now = utc_now()
        await conn.execute(
            t_system_epochs.update()
            .where(t_system_epochs.c.id == 1)
            .values(policy_epoch=row.policy_epoch + 1, updated_at=format_utc(now), last_reason=reason, last_actor=actor)
        )
        return PolicyEpochState(
            data_epoch=row.data_epoch,
            policy_epoch=row.policy_epoch + 1,
            updated_at=now,
            last_reason=reason,
            last_actor=actor,
        )

    async def _bump_data_epoch_conn(
        self, conn: Any, *, reason: str, actor: str
    ) -> int:
        row = (await conn.execute(select(t_system_epochs).where(t_system_epochs.c.id == 1))).first()
        new_epoch = (row.data_epoch + 1) if row else 2
        await conn.execute(
            t_system_epochs.update()
            .where(t_system_epochs.c.id == 1)
            .values(
                data_epoch=new_epoch,
                updated_at=format_utc(utc_now()),
                last_reason=reason,
                last_actor=actor,
            )
        )
        return new_epoch

    async def get_epochs(self) -> PolicyEpochState:
        await self._ensure_init()
        async with self._engine.connect() as conn:
            row = (await conn.execute(select(t_system_epochs).where(t_system_epochs.c.id == 1))).first()
            assert row is not None
            return PolicyEpochState(
                data_epoch=row.data_epoch,
                policy_epoch=row.policy_epoch,
                updated_at=row.updated_at,
                last_reason=row.last_reason,
                last_actor=row.last_actor,
            )
