"""Access tokens (stored hashed), viewer assignments, revoked people and read receipts."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any, Sequence

from context_core.access import ViewerScope
from context_core.compression import ensure_utc, format_utc, utc_now
from context_core.exceptions import NotFoundError, ValidationError
from context_core.models import ContextAssemblyReceipt, PolicyEpochState, Principal, WallSide
from sqlalchemy import delete, select

from context_core.org import FIRM_ALL_GROUP

from context_storage._store_common import topic_subtree
from context_storage.store_base import StoreBase
from context_storage.store_schema import (
    t_api_tokens,
    t_knowledge_items,
    t_receipts,
    t_revoked_principals,
    t_topic_attachments,
    t_topics,
    t_viewer_assignments,
)


class AccessRecords(StoreBase):
    """Access tokens (stored hashed), viewer assignments, revoked people and read receipts."""

    async def is_principal_revoked(self, user_id: str) -> bool:
        """Asked before every read, a dozen times for some requests, so the list is kept until it changes."""
        await self._ensure_init()

        async def load() -> list[frozenset[str]]:
            async with self._engine.connect() as conn:
                return [frozenset((await conn.execute(select(t_revoked_principals.c.user_id))).scalars())]

        return user_id in (await self._cached_scan(t_revoked_principals.name, load, max_age=1.0))[0]

    async def revoke_principal(self, user_id: str, *, reason: str, actor: str) -> PolicyEpochState:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(t_revoked_principals).where(t_revoked_principals.c.user_id == user_id)
                )
                await conn.execute(
                    t_revoked_principals.insert().values(
                        user_id=user_id,
                        reason=reason,
                        actor=actor,
                        revoked_at=format_utc(utc_now()),
                    )
                )
                return await self._bump_policy_epoch_conn(conn, reason=f"revoke:{user_id}:{reason}", actor=actor)

    # ------------------------------------------------------------------ viewer assignments
    @staticmethod
    def _active_assignments() -> Any:
        t = t_viewer_assignments.c
        return t.ended_at.is_(None) & (t.expires_at.is_(None) | (t.expires_at > format_utc(utc_now())))

    async def add_viewer_assignment(
        self,
        *,
        person: str,
        as_member: bool,
        target_type: str,
        target_id: str,
        assigned_by: str,
        note: str = "",
        expires_at: datetime | None = None,
    ) -> dict[str, Any]:
        await self._ensure_init()
        t = t_viewer_assignments
        row = {
            "assignment_id": f"view-{uuid.uuid4().hex[:12]}",
            "person": person.strip().lower(),
            "as_member": as_member,
            "target_type": target_type,
            "target_id": target_id,
            "note": note,
            "assigned_by": assigned_by,
            "assigned_at": format_utc(utc_now()),
            "expires_at": format_utc(expires_at) if expires_at else None,
            "ended_by": None,
            "ended_at": None,
        }
        async with self._write_lock:
            async with self._engine.begin() as conn:
                same = (t.c.person == row["person"]) & (t.c.target_type == target_type) & (t.c.target_id == target_id)
                same &= t.c.as_member == as_member
                if (await conn.execute(select(t.c.assignment_id).where(same & self._active_assignments()))).first():
                    raise ValidationError("This person is already a viewer here; end that assignment first to change it")
                await conn.execute(t.insert().values(**row))
                await self._bump_policy_epoch_conn(conn, reason=f"viewer_added:{row['assignment_id']}", actor=assigned_by)
        return row

    async def end_viewer_assignment(self, assignment_id: str, *, ended_by: str) -> dict[str, Any]:
        await self._ensure_init()
        t = t_viewer_assignments
        async with self._write_lock:
            async with self._engine.begin() as conn:
                res = await conn.execute(
                    t.update()
                    .where((t.c.assignment_id == assignment_id) & t.c.ended_at.is_(None))
                    .values(ended_by=ended_by, ended_at=format_utc(utc_now()))
                )
                if not res.rowcount:
                    raise NotFoundError(f"Viewer assignment not found: {assignment_id}")
                await self._bump_policy_epoch_conn(conn, reason=f"viewer_ended:{assignment_id}", actor=ended_by)
                row = (await conn.execute(select(t).where(t.c.assignment_id == assignment_id))).one()
        return dict(row._mapping)

    async def list_viewer_assignments(self, *, include_ended: bool = False) -> list[dict[str, Any]]:
        await self._ensure_init()
        t = t_viewer_assignments
        stmt = select(t).order_by(t.c.assigned_at.desc(), t.c.assignment_id)
        if not include_ended:
            stmt = stmt.where(self._active_assignments())
        async with self._engine.connect() as conn:
            return [dict(r._mapping) for r in (await conn.execute(stmt)).fetchall()]

    async def move_viewer_assignments(self, old_topic_id: str, new_topic_id: str) -> int:
        await self._ensure_init()
        t = t_viewer_assignments
        async with self._write_lock, self._engine.begin() as conn:
            done = await conn.execute(
                t.update()
                .where((t.c.target_type == "topic") & (t.c.target_id == old_topic_id) & self._active_assignments())
                .values(target_id=new_topic_id)
            )
        return int(done.rowcount)

    async def viewer_scope(self, people: Sequence[str], *, as_member: bool) -> ViewerScope | None:
        """What these sign-in names of one person may view, or None if nothing is assigned.

        An assignment given to a colleague counts only while the organisation file still names them, so
        taking a leaver out of the file closes everything at once.
        """
        await self._ensure_init()
        t = t_viewer_assignments
        names = sorted({p.strip().lower() for p in people if p})
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    select(t.c.target_type, t.c.target_id).where(
                        t.c.person.in_(names) & (t.c.as_member == as_member) & self._active_assignments()
                    )
                )
            ).fetchall()
            if not rows:
                return None
            units = frozenset(r.target_id for r in rows if r.target_type == "unit")
            roots = [r.target_id for r in rows if r.target_type == "topic"]
            if not roots:
                return ViewerScope(unit_ids=units)
            # A retired topic shares nothing any more, nor does what sits inside it
            topics = [
                self._row_to_topic(r)
                for r in (await conn.execute(select(t_topics).where(t_topics.c.status != "archived"))).fetchall()
            ]
            topic_ids = topic_subtree(topics, roots)
            slugs = {x.slug for x in topics if x.topic_id in topic_ids}
            links = (
                await conn.execute(select(t_topic_attachments).where(t_topic_attachments.c.topic_id.in_(topic_ids)))
            ).fetchall()
            items = (
                await conn.execute(select(t_knowledge_items.c.item_id, t_knowledge_items.c.topics_json))
            ).fetchall()
        # Only links that are themselves firm-wide and public count: how something is filed can be sensitive too
        records = {
            a.target_id
            for a in map(self._row_to_attachment, links)
            if a.wall_side == WallSide.public_side and FIRM_ALL_GROUP in a.read_acl_groups
        }
        records.update(i.item_id for i in items if slugs.intersection(json.loads(i.topics_json)))
        return ViewerScope(unit_ids=units, topic_ids=frozenset(topic_ids), record_ids=frozenset(records))

    async def record_receipt(self, receipt: ContextAssemblyReceipt) -> None:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(delete(t_receipts).where(t_receipts.c.receipt_id == receipt.receipt_id))
                await conn.execute(
                    t_receipts.insert().values(
                        receipt_id=receipt.receipt_id,
                        principal_id=receipt.principal_id,
                        payload_json=receipt.model_dump_json(),
                        created_at=format_utc(receipt.timestamp),
                    )
                )

    async def get_receipt(
        self, receipt_id: str, *, principal: Principal
    ) -> ContextAssemblyReceipt | None:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return None
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(t_receipts).where(t_receipts.c.receipt_id == receipt_id))
            ).first()
        if row is None:
            return None
        # Only owner or compliance/steward above_the_wall may inspect another user's receipt
        if row.principal_id != eff.user_id and eff.wall_side != WallSide.above_the_wall:
            return None
        return ContextAssemblyReceipt.model_validate_json(row.payload_json)

    @staticmethod
    def _row_to_token(row: Any) -> dict[str, Any]:
        return {
            "token_id": row.token_id,
            "user_id": row.user_id,
            "name": row.name,
            "created_at": row.created_at,
            "expires_at": row.expires_at,
            "last_used_at": row.last_used_at,
            "revoked_at": row.revoked_at,
        }

    async def create_api_token(
        self, user_id: str, name: str, expires_in_days: int | None = 90
    ) -> tuple[dict[str, Any], str]:
        """Issue a PAT `ecl_<token_id>_<secret>`. Only sha256(secret) is stored; plaintext is returned once."""
        await self._ensure_init()
        token_id = uuid.uuid4().hex[:16]
        secret = secrets.token_urlsafe(32)
        now = utc_now()
        expires = now + timedelta(days=expires_in_days) if expires_in_days else None
        row = {
            "token_id": token_id,
            "user_id": user_id,
            "name": name,
            "secret_sha256": hashlib.sha256(secret.encode()).hexdigest(),
            "created_at": format_utc(now),
            "expires_at": format_utc(expires) if expires else None,
            "last_used_at": None,
            "revoked_at": None,
        }
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(t_api_tokens.insert().values(**row))
        row.pop("secret_sha256")
        return row, f"ecl_{token_id}_{secret}"

    async def list_api_tokens(self, user_id: str) -> list[dict[str, Any]]:
        await self._ensure_init()
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    select(t_api_tokens)
                    .where(t_api_tokens.c.user_id == user_id)
                    .order_by(t_api_tokens.c.created_at, t_api_tokens.c.token_id)
                )
            ).fetchall()
        return [self._row_to_token(r) for r in rows]

    async def revoke_api_token(self, user_id: str, token_id: str) -> bool:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                res = await conn.execute(
                    t_api_tokens.update()
                    .where(
                        (t_api_tokens.c.token_id == token_id)
                        & (t_api_tokens.c.user_id == user_id)
                        & t_api_tokens.c.revoked_at.is_(None)
                    )
                    .values(revoked_at=format_utc(utc_now()))
                )
                return res.rowcount > 0

    async def verify_api_token(self, plaintext: str) -> str | None:
        """Return the owning user_id for a valid, unrevoked, unexpired PAT (and stamp last_used_at)."""
        parts = plaintext.split("_", 2) if isinstance(plaintext, str) else []
        if len(parts) != 3 or parts[0] != "ecl" or not parts[1] or not parts[2]:
            return None
        await self._ensure_init()
        digest = hashlib.sha256(parts[2].encode()).hexdigest()
        # Read and compare without the write lock so unauthenticated attempts cannot queue legitimate writers.
        async with self._engine.connect() as conn:
            row = (await conn.execute(select(t_api_tokens).where(t_api_tokens.c.token_id == parts[1]))).first()
        if row is None or not hmac.compare_digest(row.secret_sha256, digest):
            return None
        now = utc_now()
        if row.revoked_at is not None:
            return None
        if row.expires_at is not None and ensure_utc(row.expires_at) <= now:
            return None
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(
                    t_api_tokens.update()
                    .where(t_api_tokens.c.token_id == row.token_id)
                    .values(last_used_at=format_utc(now))
                )
        return row.user_id
