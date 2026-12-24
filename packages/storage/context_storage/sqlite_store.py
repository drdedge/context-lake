"""SQLite, the database the lake ships with (ADR-001): one file for records and one for history beside it."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import threading
from collections.abc import Iterator, Mapping
from contextlib import ExitStack, closing, contextmanager, nullcontext
from pathlib import Path
from typing import Any

from context_core.policy import PolicyEngine
from context_core.ports import Storage
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DisconnectionError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool, StaticPool

from context_storage.agent_store import AgentStore
from context_storage.curation_store import CurationStore
from context_storage.proposal_store import ProposalStore
from context_storage.sql_store import SqlStore
from context_storage.store_schema import SCHEMA_VERSION, TOPIC_COLUMNS_7, t_claims
from context_storage.transfer import SqlTransfer
from context_storage.usage_store import UsageStore
from context_storage.version_ledger import SqlVersionLedger

MEMORY = ":memory:"


class SqliteBitemporalStore(SqlStore):
    """The store in one SQLite file, or in memory for tests."""

    def __init__(
        self,
        db_path: str | Path | None = MEMORY,
        *,
        policy: PolicyEngine | None = None,
        repo_root: Path | None = None,
    ) -> None:
        self._file: Path | None = None if str(db_path or MEMORY) == MEMORY else Path(str(db_path)).resolve()
        self._one_connection = self._file is None
        if self._file is not None:
            self._file.parent.mkdir(parents=True, exist_ok=True)
        # A connection of its own that notices commits by other processes. Shared by every thread using this store.
        self._watcher: sqlite3.Connection | None = None
        self._watched_file: tuple[int, int] | None = None
        self._watcher_lock = threading.Lock()
        name = MEMORY if self._file is None else self._file.as_posix()
        super().__init__(f"sqlite+aiosqlite:///{name}", policy=policy, repo_root=repo_root)

    def _engine_options(self, *, pooled: bool) -> dict[str, Any]:
        if self._file is None:
            return {"poolclass": StaticPool, "connect_args": {"check_same_thread": False}}
        options: dict[str, Any] = {"connect_args": {"timeout": 30}}
        if pooled:
            # Without a pool, every query opened the file again and started a new aiosqlite thread, which took
            # most of a request. close() empties it, so no handle outlives the store (Windows locks open files).
            return options | {"poolclass": AsyncAdaptedQueuePool, "pool_size": 5, "max_overflow": 10}
        return options | {"poolclass": NullPool}

    def _configure_engine(self, engine: AsyncEngine) -> None:
        @event.listens_for(engine.sync_engine, "connect")
        def _connected(dbapi_conn: Any, record: Any) -> None:
            cur = dbapi_conn.cursor()
            try:
                cur.execute("PRAGMA busy_timeout = 30000")
                cur.execute("PRAGMA foreign_keys = ON")
                if self._file is not None:
                    cur.execute("PRAGMA synchronous = FULL")  # with the log, NORMAL could lose the last commits in a power cut
            finally:
                cur.close()
            record.info["file_identity"] = self._file_identity()

        @event.listens_for(engine.sync_engine, "checkout")
        def _check_same_file(_dbapi_conn: Any, record: Any, _proxy: Any) -> None:
            # A pooled handle keeps reading the file it opened. If the file has been replaced or deleted
            # since (restored from a backup, say), drop the handle and open the new one.
            opened = record.info.get("file_identity")
            if opened is not None and opened != self._file_identity():
                raise DisconnectionError("database file replaced since this connection was opened")

    def _file_identity(self) -> tuple[int, int] | None:
        if self._file is None:
            return None
        try:
            st = os.stat(self._file)
        except OSError:
            return None
        return (st.st_dev, st.st_ino)

    async def _before_tables(self, conn: Any) -> None:
        if self._file is not None:
            # People read while others write. Without a write-ahead log a writer waits for every reader, then
            # makes new ones wait, and a busy lake stops answering. Set once: the file remembers it.
            await conn.execute(text("PRAGMA journal_mode = WAL"))

    async def _upgrade_tables(self, conn: Any) -> None:
        for table in ("entities", "claims"):
            if await self._ensure_columns(conn, table, {"acl_set_id": "INTEGER"}):
                await conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table}_acl_set_id ON {table} (acl_set_id)"))
        await self._ensure_columns(conn, "personal_memories", {"meta_json": "TEXT NOT NULL DEFAULT '{}'"})
        await self._ensure_columns(
            conn, "topics",
            {name: f"{'INTEGER' if default == '0' else 'TEXT'} NOT NULL DEFAULT '{default}'" for name, _, default in TOPIC_COLUMNS_7},
        )
        if int((await conn.execute(text("PRAGMA user_version"))).scalar() or 0) < 4:
            await conn.execute(
                t_claims.update()
                .where(t_claims.c.epistemic_status.in_(["project_convention", "skill_convention"]))
                .values(epistemic_status="convention")
            )
        # A word index that only ranked filtered searches. Search reads the records themselves (ADR-014).
        await conn.execute(text("DROP TABLE IF EXISTS fts_documents"))
        await conn.execute(text(f"PRAGMA user_version = {int(SCHEMA_VERSION)}"))

    @staticmethod
    async def _ensure_columns(conn: Any, table: str, columns: dict[str, str]) -> list[str]:
        """Add any missing columns (name -> type clause) to a table and return the names that were added."""
        have = {r[1] for r in (await conn.execute(text(f"PRAGMA table_info({table})"))).fetchall()}
        added = [name for name in columns if name not in have]
        for name in added:
            await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {columns[name]}"))
        return added

    def _change_counter(self) -> int | None:
        """SQLite's count of commits by other connections.

        Runs on the event loop, so it never waits for a lock: if the database is busy the answer is None.
        """
        if self._file is None:
            return 0
        try:
            with self._watcher_lock:
                identity = self._file_identity()
                if self._watcher is not None and identity != self._watched_file:
                    self._watcher.close()
                    self._watcher = None
                    self._foreign_writes += 1  # the file was replaced, whatever its own count says
                if self._watcher is None:
                    if identity is None:
                        return None
                    self._watcher = sqlite3.connect(self._file, check_same_thread=False, timeout=0)  # type: ignore[arg-type]
                    self._watched_file = identity
                return int(self._watcher.execute("PRAGMA data_version").fetchone()[0])
        except sqlite3.Error:
            return None

    async def close(self) -> None:
        with self._watcher_lock:
            if self._watcher is not None:
                self._watcher.close()
                self._watcher = None
        await super().close()


def ledger_path_for(db_path: str | Path | None) -> str:
    """The history file that goes with a database file. ``scripts/backup.sh`` uses the same rule."""
    if db_path is None or str(db_path) == MEMORY:
        return MEMORY
    p = Path(db_path)
    return str(p.with_name(p.name + ".versions.sqlite3"))


def sqlite_ledger(path: str | Path = MEMORY) -> SqlVersionLedger:
    engine = create_engine(
        f"sqlite:///{path}", poolclass=StaticPool, connect_args={"check_same_thread": False}, hide_parameters=True
    )

    @event.listens_for(engine, "connect")
    def _connected(dbapi_conn: Any, _record: Any) -> None:
        dbapi_conn.isolation_level = None  # transactions are opened by the ledger, not by the driver
        if str(path) != MEMORY:
            dbapi_conn.execute("PRAGMA journal_mode = WAL")

    # Take the write lock before reading the latest number, so that two processes cannot use the same one.
    return SqlVersionLedger(engine, begin="BEGIN IMMEDIATE")


def _hold(*paths: str | Path | None) -> Any:
    """Keep every other connection from writing to these files. They can still be read."""

    @contextmanager
    def held() -> Iterator[None]:
        with ExitStack() as opened:
            for path in paths:
                conn = opened.enter_context(closing(sqlite3.connect(str(path), isolation_level=None, timeout=5)))
                conn.execute("BEGIN IMMEDIATE")
            yield

    return held


def open_sqlite(
    db_path: str | Path | None = MEMORY, *, policy: PolicyEngine | None = None, repo_root: Path | None = None
) -> Storage:
    store = SqliteBitemporalStore(db_path, policy=policy, repo_root=repo_root)
    history = ledger_path_for(db_path)
    ledger = sqlite_ledger(history)
    hold = nullcontext if history == MEMORY else _hold(db_path, history)
    return Storage(store=store, ledger=ledger, suggestions=CurationStore(store), proposals=ProposalStore(store), usage=UsageStore(store), agents=AgentStore(store), transfer=SqlTransfer(store, ledger, hold))


@contextmanager
def open_copy(db_path: Path) -> Iterator[Storage]:
    """A throwaway copy of a lake, taken safely while the lake runs, so a check cannot change anything."""
    with tempfile.TemporaryDirectory(prefix="ecl-check-") as folder:
        copy = Path(folder) / "lake.sqlite3"
        with closing(sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)) as source, closing(sqlite3.connect(copy)) as target:
            source.backup(target)
        yield open_sqlite(copy)


def create(env: Mapping[str, str], *, policy: PolicyEngine, repo_root: Path) -> Storage:
    """Entry point for ``ECL_STORAGE=context_storage.sqlite_store:create``, which gives the same as the default."""
    db_path = (env.get("CONTEXT_LAKE_DB") or "").strip() or MEMORY
    if db_path == MEMORY and env.get("ENVIRONMENT", "").strip().lower() == "production":
        raise RuntimeError("CONTEXT_LAKE_DB must name a file when ENVIRONMENT=production")
    return open_sqlite(db_path, policy=policy, repo_root=repo_root)
