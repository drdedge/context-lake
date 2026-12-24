"""Version ledger: every version of every record, and the change sets they came from (ADR-007).

Standard SQL through SQLAlchemy. Calls are synchronous behind a thread lock, so they are safe from any event
loop or thread; each is a short statement or two. SQLite keeps the ledger in its own file beside the database,
and other databases keep it in the same one.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

from context_core.versioning import ChangeSet, VersionRecord, claim_slot_id
from sqlalchemy import (
    Column,
    Connection,
    Engine,
    Index,
    Integer,
    MetaData,
    Table,
    UniqueConstraint,
    and_,
    func,
    select,
)

from context_storage.columns import String, Text

ledger_metadata = MetaData()

t_versions = Table(
    "vc_record_versions",
    ledger_metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("record_type", String(64), nullable=False),
    Column("record_id", String(512), nullable=False),
    Column("version_no", Integer, nullable=False),
    Column("change_id", String(64), nullable=False),
    Column("op", String(32), nullable=False),
    Column("recorded_at", String(64), nullable=False),
    Column("wall_side", String(32)),
    Column("read_acl_json", Text),
    Column("owner_user_id", String(256)),
    Column("label", Text, nullable=False, server_default=""),
    Column("payload_json", Text),
    Column("content_hash", String(128)),
    UniqueConstraint("record_type", "record_id", "version_no"),
    Index("ix_vc_versions_change", "change_id"),
    Index("ix_vc_versions_time", "record_type", "record_id", "recorded_at"),
    sqlite_autoincrement=True,
)

t_change_sets = Table(
    "vc_change_sets",
    ledger_metadata,
    Column("change_id", String(64), primary_key=True),
    Column("status", String(32), nullable=False),
    Column("author_id", String(256), nullable=False),
    Column("implicit", Integer, nullable=False, server_default="0"),
    Column("created_at", String(64), nullable=False),
    Column("merged_at", String(64)),
    Column("body_json", Text, nullable=False),
    Index("ix_vc_cs_status", "status", "created_at"),
    Index("ix_vc_cs_merged", "merged_at"),
)

t_change_records = Table(
    "vc_change_set_records",
    ledger_metadata,
    Column("change_id", String(64), primary_key=True),
    Column("record_type", String(64), primary_key=True),
    Column("record_id", String(512), primary_key=True),
    Index("ix_vc_csr_record", "record_type", "record_id"),
)

_BATCH = 1000


class SqlVersionLedger:
    """Fills LedgerPort. ``begin`` is the statement that opens a write, where a database needs its own."""

    def __init__(self, engine: Engine, *, begin: str | None = None) -> None:
        self._engine = engine
        self._begin = begin
        self._lock = threading.RLock()
        ledger_metadata.create_all(engine)
        self._split_claim_histories()

    def _split_claim_histories(self) -> None:
        """Move versions written when a claim's history key did not yet name its side and readers. Safe to repeat."""
        c = t_versions.c
        names = ("subject_id", "predicate", "context_purpose", "scope_type", "scope_id")
        stmt = select(c.id, c.change_id, c.record_id, c.wall_side, c.read_acl_json).where(
            c.record_type == "claim", ~c.record_id.like("%|%|%|%|%|%"), c.record_id.like("%|%|%|%|%")
        )
        with self._write() as conn:
            for row in conn.execute(stmt).fetchall():
                acl = {"wall_side": row.wall_side, "read_acl_groups": json.loads(row.read_acl_json or "[]")}
                record_id = claim_slot_id({**dict(zip(names, row.record_id.split("|"))), "acl": acl})
                if record_id != row.record_id:
                    conn.execute(t_versions.update().where(c.id == row.id).values(record_id=record_id))
                    self._link(conn, [(row.change_id, "claim", record_id)])
            # Changes still waiting were filed against the old key, and may count from a version that moved elsewhere
            waiting = select(t_change_sets.c.body_json).where(t_change_sets.c.status == "proposed")
            for body in conn.execute(waiting).scalars().all():
                cs = ChangeSet.model_validate_json(body)
                changed = False
                for item in cs.items:
                    if item.record_type != "claim" or not item.after:
                        continue
                    record_id, base = claim_slot_id(item.after), item.base_version
                    if base is not None:
                        mine = (c.record_type == "claim", c.record_id == record_id, c.version_no <= base)
                        base = conn.execute(select(func.max(c.version_no)).where(*mine)).scalar()
                    if (record_id, base) != (item.record_id, item.base_version):
                        item.record_id, item.base_version, changed = record_id, base, True
                        self._link(conn, [(cs.change_id, "claim", record_id)])
                if changed:
                    conn.execute(
                        t_change_sets.update().where(t_change_sets.c.change_id == cs.change_id).values(body_json=cs.model_dump_json())
                    )

    def close(self) -> None:
        with self._lock:
            self._engine.dispose()

    @contextmanager
    def _read(self) -> Iterator[Connection]:
        with self._lock, self._engine.connect() as conn:
            yield conn

    @contextmanager
    def _write(self) -> Iterator[Connection]:
        with self._lock, self._engine.connect() as conn:
            if self._begin:
                conn.exec_driver_sql(self._begin)
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    # -- versions --------------------------------------------------------

    @staticmethod
    def _row_to_version(row: Any) -> VersionRecord:
        return VersionRecord(
            record_type=row.record_type,
            record_id=row.record_id,
            version_no=row.version_no,
            change_id=row.change_id,
            op=row.op,
            recorded_at=row.recorded_at,
            wall_side=row.wall_side,
            read_acl_groups=json.loads(row.read_acl_json) if row.read_acl_json is not None else None,
            owner_user_id=row.owner_user_id,
            label=row.label,
            payload=json.loads(row.payload_json) if row.payload_json is not None else None,
            content_hash=row.content_hash,
        )

    @staticmethod
    def _version_row(v: VersionRecord, number: int) -> dict[str, Any]:
        return {
            "record_type": v.record_type,
            "record_id": v.record_id,
            "version_no": number,
            "change_id": v.change_id,
            "op": v.op,
            "recorded_at": v.recorded_at,
            "wall_side": v.wall_side,
            "read_acl_json": json.dumps(v.read_acl_groups) if v.read_acl_groups is not None else None,
            "owner_user_id": v.owner_user_id,
            "label": v.label,
            "payload_json": json.dumps(v.payload, default=str) if v.payload is not None else None,
            "content_hash": v.content_hash,
        }

    @staticmethod
    def _link(conn: Connection, links: Iterable[tuple[str, str, str]]) -> None:
        """Note which records each change touched, once each."""
        c = t_change_records.c
        fresh: list[dict[str, str]] = []
        by_change: dict[str, set[tuple[str, str]]] = {}
        for change_id, record_type, record_id in links:
            by_change.setdefault(change_id, set()).add((record_type, record_id))
        for change_id, records in by_change.items():
            rows = conn.execute(select(c.record_type, c.record_id).where(c.change_id == change_id))
            fresh += [
                {"change_id": change_id, "record_type": rt, "record_id": rid}
                for rt, rid in sorted(records - {(r.record_type, r.record_id) for r in rows})
            ]
        for n in range(0, len(fresh), _BATCH):
            conn.execute(t_change_records.insert(), fresh[n : n + _BATCH])

    @staticmethod
    def _latest(record_type: str, *where: Any) -> Any:
        """The latest version of each record of a type."""
        v = t_versions.c
        newest = (
            select(v.record_id, func.max(v.version_no).label("n"))
            .where(v.record_type == record_type, *where)
            .group_by(v.record_id)
            .subquery()
        )
        return select(t_versions).join(
            newest, and_(v.record_type == record_type, v.record_id == newest.c.record_id, v.version_no == newest.c.n)
        )

    def _one(self, stmt: Any) -> VersionRecord | None:
        with self._read() as conn:
            row = conn.execute(stmt.limit(1)).first()
        return self._row_to_version(row) if row else None

    def _many(self, stmt: Any) -> list[VersionRecord]:
        with self._read() as conn:
            return [self._row_to_version(r) for r in conn.execute(stmt)]

    @staticmethod
    def _of(record_type: str, record_id: str) -> Any:
        return select(t_versions).where(t_versions.c.record_type == record_type, t_versions.c.record_id == record_id)

    def latest_version(self, record_type: str, record_id: str) -> VersionRecord | None:
        return self._one(self._of(record_type, record_id).order_by(t_versions.c.version_no.desc()))

    def append_version(self, v: VersionRecord) -> VersionRecord:
        """Append a version, numbering it after the latest one (version_no on input is ignored)."""
        c = t_versions.c
        with self._write() as conn:
            latest = conn.execute(
                select(func.max(c.version_no)).where(c.record_type == v.record_type, c.record_id == v.record_id)
            ).scalar()
            v = v.model_copy(update={"version_no": int(latest or 0) + 1})
            conn.execute(t_versions.insert().values(**self._version_row(v, v.version_no)))
            self._link(conn, [(v.change_id, v.record_type, v.record_id)])
        return v

    def append_versions(self, versions: list[VersionRecord]) -> int:
        """Append many versions in one transaction (bulk import). Numbers each after its record's latest."""
        if not versions:
            return 0
        c = t_versions.c
        with self._write() as conn:
            number: dict[tuple[str, str], int] = {}
            for rt in {v.record_type for v in versions}:
                for rid, n in conn.execute(
                    select(c.record_id, func.max(c.version_no)).where(c.record_type == rt).group_by(c.record_id)
                ):
                    number[(rt, rid)] = int(n)
            rows = []
            for v in versions:
                key = (v.record_type, v.record_id)
                number[key] = number.get(key, 0) + 1
                rows.append(self._version_row(v, number[key]))
            for n in range(0, len(rows), _BATCH):
                conn.execute(t_versions.insert(), rows[n : n + _BATCH])
            self._link(conn, [(v.change_id, v.record_type, v.record_id) for v in versions])
        return len(rows)

    def latest_hashes(self, record_type: str) -> dict[str, str | None]:
        """record_id -> content hash of its latest version."""
        stmt = self._latest(record_type).with_only_columns(t_versions.c.record_id, t_versions.c.content_hash)
        with self._read() as conn:
            return {r.record_id: r.content_hash for r in conn.execute(stmt)}

    def all_hashes(self, record_type: str) -> set[tuple[str, str | None]]:
        """(record_id, hash) of every version of a type (claim slots hold several live claims)."""
        c = t_versions.c
        with self._read() as conn:
            rows = conn.execute(select(c.record_id, c.content_hash).where(c.record_type == record_type))
            return {(r.record_id, r.content_hash) for r in rows}

    def list_versions(self, record_type: str, record_id: str) -> list[VersionRecord]:
        return self._many(self._of(record_type, record_id).order_by(t_versions.c.version_no))

    def get_version(self, record_type: str, record_id: str, version_no: int) -> VersionRecord | None:
        return self._one(self._of(record_type, record_id).where(t_versions.c.version_no == version_no))

    def versions_for_change(self, change_id: str) -> list[VersionRecord]:
        return self._many(select(t_versions).where(t_versions.c.change_id == change_id).order_by(t_versions.c.id))

    def latest_versions_with_prefix(self, record_type: str, prefix: str) -> list[VersionRecord]:
        """Latest version of every record whose id starts with ``prefix`` (claim slots of one subject)."""
        starts = t_versions.c.record_id.startswith(prefix, autoescape=True)
        return self._many(self._latest(record_type, starts).order_by(t_versions.c.id))

    # -- change sets -----------------------------------------------------

    def save_change_set(self, cs: ChangeSet) -> ChangeSet:
        c = t_change_sets.c
        moving = {"status": cs.status, "merged_at": cs.merged_at, "body_json": cs.model_dump_json()}
        with self._write() as conn:
            if conn.execute(t_change_sets.update().where(c.change_id == cs.change_id).values(**moving)).rowcount == 0:
                conn.execute(
                    t_change_sets.insert().values(
                        change_id=cs.change_id,
                        author_id=cs.author_id,
                        implicit=int(cs.implicit),
                        created_at=cs.created_at,
                        **moving,
                    )
                )
            self._link(conn, [(cs.change_id, i.record_type, i.record_id) for i in cs.items if i.record_id])
        return cs

    def _change_sets(self, stmt: Any) -> list[ChangeSet]:
        with self._read() as conn:
            return [ChangeSet.model_validate_json(r.body_json) for r in conn.execute(stmt)]

    def get_change_set(self, change_id: str) -> ChangeSet | None:
        found = self._change_sets(select(t_change_sets.c.body_json).where(t_change_sets.c.change_id == change_id))
        return found[0] if found else None

    def list_change_sets(
        self, *, statuses: Iterable[str] | None = None, include_implicit: bool = True, limit: int = 200, author_id: str | None = None
    ) -> list[ChangeSet]:
        c = t_change_sets.c
        stmt = select(c.body_json).order_by(c.created_at.desc()).limit(limit)
        if wanted := list(statuses or []):
            stmt = stmt.where(c.status.in_(wanted))
        if not include_implicit:
            stmt = stmt.where(c.implicit == 0)
        if author_id is not None:
            stmt = stmt.where(c.author_id == author_id)
        return self._change_sets(stmt)

    def change_sets_for_record(self, record_type: str, record_id: str) -> list[ChangeSet]:
        c, r = t_change_sets.c, t_change_records.c
        return self._change_sets(
            select(c.body_json)
            .join(t_change_records, c.change_id == r.change_id)
            .where(r.record_type == record_type, r.record_id == record_id)
            .order_by(c.created_at)
        )


__all__ = ["SqlVersionLedger", "ledger_metadata"]
