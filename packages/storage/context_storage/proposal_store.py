"""Proposals waiting for the person they were made for (``context_core.proposals`` decides what they mean)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select

from context_storage.store_base import StoreBase
from context_storage.store_schema import t_proposals


class ProposalStore:
    """Rows of the ``proposals`` table. Shares the store's connections and write lock."""

    def __init__(self, store: StoreBase) -> None:
        self._store: Any = store

    @staticmethod
    def _row(r: Any) -> dict[str, Any]:
        row = {c: getattr(r, c) for c in ("proposal_id", "user_id", "status", "rev", "created_at", "updated_at", "expires_at")}
        return row | {"body": json.loads(r.body_json)}

    async def add_proposal(self, row: dict[str, Any]) -> None:
        await self._store._ensure_init()
        values = {k: v for k, v in row.items() if k != "body"} | {"body_json": json.dumps(row["body"])}
        async with self._store._write_lock:
            async with self._store._engine.begin() as conn:
                await conn.execute(t_proposals.insert().values(**values))

    async def get_proposal(self, proposal_id: str, *, user_id: str) -> dict[str, Any] | None:
        await self._store._ensure_init()
        t = t_proposals
        async with self._store._engine.connect() as conn:
            r = (await conn.execute(select(t).where(t.c.proposal_id == proposal_id, t.c.user_id == user_id))).first()
        return self._row(r) if r is not None else None

    async def list_proposals(self, user_id: str) -> list[dict[str, Any]]:
        await self._store._ensure_init()
        t = t_proposals
        async with self._store._engine.connect() as conn:
            rows = (
                await conn.execute(select(t).where(t.c.user_id == user_id).order_by(t.c.created_at.desc(), t.c.proposal_id))
            ).fetchall()
        return [self._row(r) for r in rows]

    async def save_proposal(self, row: dict[str, Any]) -> bool:
        await self._store._ensure_init()
        t = t_proposals
        async with self._store._write_lock:
            async with self._store._engine.begin() as conn:
                done = await conn.execute(
                    t.update()
                    .where(t.c.proposal_id == row["proposal_id"], t.c.rev == row["rev"])
                    .values(status=row["status"], body_json=json.dumps(row["body"]), updated_at=row["updated_at"], rev=row["rev"] + 1)
                )
        if done.rowcount != 1:
            return False
        row["rev"] += 1
        return True
