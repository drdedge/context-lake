"""PostgreSQL in place of SQLite (ADR-015). Needs the ``postgres`` extra; the core image does not include it.

Records and history share one database. Set::

    ECL_STORAGE=context_storage.postgres_store:create
    ECL_POSTGRES_URL=postgresql://lake:...@db.example:5432/lake

One lake runs against a database at a time, as with a SQLite file on a volume: some reads are kept in memory
between requests. A lock held on the lake's own connection enforces it, so connect directly and not through a
pooler that shares connections between clients.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from context_core.exceptions import ContextLakeError
from context_core.policy import PolicyEngine
from context_core.ports import Storage
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import URL, Connection, Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import NullPool

from context_storage.agent_store import AgentStore
from context_storage.curation_store import CurationStore
from context_storage.proposal_store import ProposalStore
from context_storage.sql_store import SqlStore
from context_storage.store_base import _WRITE_SQL
from context_storage.store_schema import SCHEMA_VERSION, TOPIC_COLUMNS_7
from context_storage.transfer import SqlTransfer
from context_storage.usage_store import UsageStore
from context_storage.version_ledger import SqlVersionLedger

#: How long a starting lake waits for the one it replaces to stop.
LOCK_WAIT_SECONDS = 30.0
#: How often to check, while in use, that the lock is still held.
LOCK_CHECK_SECONDS = 5.0
_KEEPALIVE = {"keepalives_idle": 30, "keepalives_interval": 10, "keepalives_count": 3}
_LOCK = text("SELECT pg_try_advisory_lock(hashtext('context-lake:' || current_schema()))")


class PostgresStore(SqlStore):
    """The store in a PostgreSQL schema (the first one on the connection's search path)."""

    def __init__(self, url: str | URL, *, policy: PolicyEngine | None = None, repo_root: Path | None = None) -> None:
        self._url = make_url(url).set(drivername="postgresql+psycopg")
        super().__init__(self._url, policy=policy, repo_root=repo_root)
        self._lock_conn: Connection | None = None
        self._claimed = False
        self._checked = 0.0
        self._times_claimed = 0
        self._claim_lock = threading.Lock()

    def claim(self, wait: float = LOCK_WAIT_SECONDS) -> None:
        """Become the only lake on this database, or fail."""
        give_up = time.monotonic() + wait
        while not self._try_claim():
            if time.monotonic() >= give_up:
                raise RuntimeError("Another lake is already running on this PostgreSQL database; stop it first")
            time.sleep(0.25)
        self._claimed = True

    def _try_claim(self) -> bool:
        engine = create_engine(self._url, poolclass=NullPool, connect_args=_KEEPALIVE)
        conn = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        if not conn.execute(_LOCK).scalar():
            conn.close()
            return False
        self._lock_conn = conn
        self._checked = time.monotonic()
        self._times_claimed += 1
        return True

    def _still_alone(self) -> bool:
        """Whether this lake holds the lock. If its connection was lost, try once to take it again."""
        if not self._claimed:
            return True  # opened without the lock, as tests of the store alone do
        with self._claim_lock:
            if self._lock_conn is not None and time.monotonic() - self._checked < LOCK_CHECK_SECONDS:
                return True
            try:
                if self._lock_conn is not None:
                    self._lock_conn.execute(text("SELECT 1"))
                    self._checked = time.monotonic()
                    return True
                return self._try_claim()
            except SQLAlchemyError:
                if self._lock_conn is not None:
                    self._lock_conn.invalidate()
                    self._lock_conn.close()
                    self._lock_conn = None
                try:
                    return self._try_claim()
                except SQLAlchemyError:
                    return False

    def guard(self, engine: Engine) -> None:
        """Refuse writes on ``engine`` while another lake may hold the lock."""

        @event.listens_for(engine, "before_cursor_execute")
        def _check(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
            if _WRITE_SQL.match(statement) and not self._still_alone():
                raise ContextLakeError(
                    "This lake lost its hold on the database, so it cannot save changes", code="storage_lost", status_code=503
                )

    def _configure_engine(self, engine: AsyncEngine) -> None:
        self.guard(engine.sync_engine)

    async def _before_tables(self, conn: Any) -> None:
        await conn.execute(text("CREATE TABLE IF NOT EXISTS lake_schema_version (version INTEGER NOT NULL)"))
        found = (await conn.execute(text("SELECT version FROM lake_schema_version"))).scalar()
        if found is not None and found > SCHEMA_VERSION:
            raise RuntimeError(f"This database was made by a newer lake (version {found}, this one is {SCHEMA_VERSION})")

    async def _upgrade_tables(self, conn: Any) -> None:
        # Table changes since version 5, the first one on PostgreSQL, go here.
        for name, _, default in TOPIC_COLUMNS_7:
            kind = "INTEGER" if default == "0" else "TEXT"
            await conn.execute(text(f"ALTER TABLE topics ADD COLUMN IF NOT EXISTS {name} {kind} NOT NULL DEFAULT '{default}'"))
        await conn.execute(text("DELETE FROM lake_schema_version"))
        await conn.execute(text("INSERT INTO lake_schema_version (version) VALUES (:v)"), {"v": SCHEMA_VERSION})

    def _change_counter(self) -> int | None:
        # No other lake can write while this one holds the lock. If it was lost for a while, one may have.
        return self._times_claimed if self._still_alone() else None

    async def close(self) -> None:
        await super().close()
        if self._lock_conn is not None:
            self._lock_conn.close()
            self._lock_conn = None
        self._claimed = False


def open_postgres(
    url: str | URL, *, policy: PolicyEngine | None = None, repo_root: Path | None = None, wait: float = LOCK_WAIT_SECONDS
) -> Storage:
    store = PostgresStore(url, policy=policy, repo_root=repo_root)
    store.claim(wait)
    engine = create_engine(store.database_url, pool_size=1, max_overflow=0, pool_pre_ping=True, hide_parameters=True)
    store.guard(engine)
    ledger = SqlVersionLedger(engine)
    return Storage(store=store, ledger=ledger, suggestions=CurationStore(store), proposals=ProposalStore(store), usage=UsageStore(store), agents=AgentStore(store), transfer=SqlTransfer(store, ledger))


def create(env: Mapping[str, str], *, policy: PolicyEngine, repo_root: Path) -> Storage:
    url = (env.get("ECL_POSTGRES_URL") or "").strip()
    if not url:
        raise RuntimeError("ECL_POSTGRES_URL is required with ECL_STORAGE=context_storage.postgres_store:create")
    return open_postgres(url, policy=policy, repo_root=repo_root)
