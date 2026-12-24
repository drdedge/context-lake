"""Keys, findings and the log of hosted agents (``context_core.agent_service`` decides who may use and see them)."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import uuid
from collections.abc import Iterable
from typing import Any

from context_core.compression import ensure_utc, format_utc, utc_now
from sqlalchemy import delete, select

from context_storage.store_base import StoreBase
from context_storage.store_schema import t_agent_findings, t_agent_keys, t_agent_log

_KEY = tuple(c.name for c in t_agent_keys.columns if c.name != "secret_sha256")


class AgentStore:
    """Rows of the three agent tables. Shares the store's connections and write lock."""

    def __init__(self, store: StoreBase) -> None:
        self._store: Any = store

    async def _write(self, *statements: Any) -> int:
        await self._store._ensure_init()
        async with self._store._write_lock:
            async with self._store._engine.begin() as conn:
                return [await conn.execute(s) for s in statements][-1].rowcount

    async def _rows(self, statement: Any) -> list[dict[str, Any]]:
        await self._store._ensure_init()
        async with self._store._engine.connect() as conn:
            return [dict(r) for r in (await conn.execute(statement)).mappings()]

    # -- keys -----------------------------------------------------------------------------------------

    async def add_agent_key(
        self, *, agent_id: str, unit_id: str, created_by: str, created_email: str, expires_at: str
    ) -> tuple[dict[str, Any], str]:
        """``ecla_<key id>_<secret>``. Only the hash of the secret is kept; the key itself is returned once."""
        key_id, secret = uuid.uuid4().hex[:16], secrets.token_urlsafe(32)
        row = {
            "key_id": key_id, "agent_id": agent_id, "unit_id": unit_id, "created_by": created_by, "created_email": created_email,
            "created_at": format_utc(utc_now()), "expires_at": expires_at, "last_used_at": None, "revoked_at": None, "revoked_by": None,
        }
        await self._write(t_agent_keys.insert().values(**row, secret_sha256=hashlib.sha256(secret.encode()).hexdigest()))
        return row, f"ecla_{key_id}_{secret}"

    async def verify_agent_key(self, plaintext: str) -> dict[str, Any] | None:
        parts = plaintext.split("_", 2)
        if len(parts) != 3 or parts[0] != "ecla" or not parts[1] or not parts[2]:
            return None
        found = await self._rows(select(t_agent_keys).where(t_agent_keys.c.key_id == parts[1]))
        if not found or not hmac.compare_digest(found[0]["secret_sha256"], hashlib.sha256(parts[2].encode()).hexdigest()):
            return None
        now, row = utc_now(), {k: found[0][k] for k in _KEY}
        expires = ensure_utc(row["expires_at"])
        if row["revoked_at"] is not None or expires is None or expires <= now:
            return None
        return row

    async def touch_agent_key(self, key_id: str) -> None:
        await self._write(t_agent_keys.update().where(t_agent_keys.c.key_id == key_id).values(last_used_at=format_utc(utc_now())))

    async def list_agent_keys(self, unit_ids: Iterable[str]) -> list[dict[str, Any]]:
        t = t_agent_keys.c
        return await self._rows(select(*(t[k] for k in _KEY)).where(t.unit_id.in_(list(unit_ids))).order_by(t.created_at.desc(), t.key_id))

    async def revoke_agent_key(self, key_id: str, *, revoked_by: str) -> bool:
        t = t_agent_keys
        return await self._write(
            t.update().where(t.c.key_id == key_id, t.c.revoked_at.is_(None)).values(revoked_at=format_utc(utc_now()), revoked_by=revoked_by)
        ) > 0

    # -- findings -------------------------------------------------------------------------------------

    @staticmethod
    def _finding(row: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in row.items() if k != "body_json"} | {"body": json.loads(row["body_json"])}

    async def get_finding(self, finding_id: str) -> dict[str, Any] | None:
        rows = await self._rows(select(t_agent_findings).where(t_agent_findings.c.finding_id == finding_id))
        return self._finding(rows[0]) if rows else None

    async def save_finding(self, row: dict[str, Any]) -> None:
        """Add a finding, or write over the earlier one with the same id."""
        values = {k: v for k, v in row.items() if k != "body"} | {"body_json": json.dumps(row["body"])}
        t = t_agent_findings
        await self._write(delete(t).where(t.c.finding_id == row["finding_id"]), t.insert().values(**values))

    async def decide_finding(self, finding_id: str, *, status: str, body: dict[str, Any], decided_by: str) -> bool:
        """Only while it is open, so that two people cannot both decide."""
        t = t_agent_findings
        values = {"status": status, "body_json": json.dumps(body), "decided_at": format_utc(utc_now()), "decided_by": decided_by}
        return await self._write(t.update().where(t.c.finding_id == finding_id, t.c.status == "open").values(**values)) > 0

    async def list_findings(
        self, unit_ids: Iterable[str], *, wall_sides: Iterable[str], statuses: Iterable[str] = ("open",), agent_id: str | None = None, limit: int = 500
    ) -> list[dict[str, Any]]:
        t = t_agent_findings
        found = select(t).where(t.c.unit_id.in_(list(unit_ids)), t.c.wall_side.in_(list(wall_sides)), t.c.status.in_(list(statuses)))
        if agent_id is not None:
            found = found.where(t.c.agent_id == agent_id)
        rows = await self._rows(found.order_by(t.c.created_at.desc(), t.c.finding_id).limit(limit))
        return [self._finding(r) for r in rows]

    # -- log ------------------------------------------------------------------------------------------

    async def add_agent_log(self, row: dict[str, Any]) -> None:
        await self._write(t_agent_log.insert().values(log_id=uuid.uuid4().hex, at=format_utc(utc_now()), **row))

    async def list_agent_log(
        self, unit_ids: Iterable[str], *, wall_sides: Iterable[str], agent_id: str | None = None, run_id: str | None = None, action: str | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        t = t_agent_log
        found = select(t).where(t.c.unit_id.in_(list(unit_ids)), t.c.wall_side.in_(list(wall_sides)))
        for column, value in ((t.c.agent_id, agent_id), (t.c.run_id, run_id), (t.c.action, action)):
            if value is not None:
                found = found.where(column == value)
        return await self._rows(found.order_by(t.c.at.desc(), t.c.log_id).limit(limit))

    async def clear_agent_log(self, before: str) -> None:
        await self._write(delete(t_agent_log).where(t_agent_log.c.at < before))
