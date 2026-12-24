"""Topics, topic links and knowledge items."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from context_core.compression import format_utc
from context_core.exceptions import AuthenticationError
from context_core.models import KnowledgeItem, Principal, Topic, TopicAttachment, TopicPatchInput, WallSide, clone_model
from context_core.org import FIRM_ALL_GROUP
from sqlalchemy import delete, select

from context_storage._store_common import apply_topic_patch
from context_storage.store_base import StoreBase
from context_storage.store_schema import t_knowledge_items, t_topic_attachments, t_topics


class TopicRecords(StoreBase):
    """Topics, topic links and knowledge items."""

    @staticmethod
    def _row_to_topic(row: Any) -> Topic:
        return Topic(
            topic_id=row.topic_id,
            slug=row.slug,
            pref_label=row.pref_label,
            alt_labels=json.loads(row.alt_labels_json),
            broader_topic_id=row.broader_topic_id,
            narrower_topic_ids=json.loads(row.narrower_topic_ids_json),
            related_topic_ids=json.loads(row.related_topic_ids_json),
            topic_kind=row.topic_kind,
            merged_into_topic_id=row.merged_into_topic_id,
            owner_group=row.owner_group,
            status=row.status,
            description=row.description,
            hierarchy=row.hierarchy,
            position=row.position,
            managed=bool(row.managed),
        )

    @staticmethod
    def _row_to_attachment(row: Any) -> TopicAttachment:
        return TopicAttachment(
            attachment_id=row.attachment_id,
            topic_id=row.topic_id,
            target_type=row.target_type,
            target_id=row.target_id,
            attachment_source=row.attachment_source,
            confidence=row.confidence,
            wall_side=WallSide(row.wall_side),
            read_acl_groups=json.loads(row.read_acl_groups_json),
        )

    @staticmethod
    def _row_to_knowledge_item(row: Any) -> KnowledgeItem:
        return KnowledgeItem(
            item_id=row.item_id,
            knowledge_kind=row.knowledge_kind,
            display_name=row.display_name,
            slug=row.slug,
            source_path=row.source_path,
            body_markdown=row.body_markdown,
            wall_side=WallSide(row.wall_side),
            read_acl_groups=json.loads(row.read_acl_groups_json),
            write_acl_groups=json.loads(row.write_acl_groups_json),
            topics=json.loads(row.topics_json),
            related_entities=json.loads(row.related_entities_json),
            metadata=json.loads(row.metadata_json),
            content_sha256=row.content_sha256,
            valid_from=row.valid_from,
            recorded_at=row.recorded_at,
            okf_version=row.okf_version,
        )

    @staticmethod
    def _topic_row(topic: Topic) -> dict[str, Any]:
        return dict(
            topic_id=topic.topic_id,
            slug=topic.slug,
            pref_label=topic.pref_label,
            alt_labels_json=json.dumps(topic.alt_labels),
            broader_topic_id=topic.broader_topic_id,
            narrower_topic_ids_json=json.dumps(topic.narrower_topic_ids),
            related_topic_ids_json=json.dumps(topic.related_topic_ids),
            topic_kind=topic.topic_kind,
            merged_into_topic_id=topic.merged_into_topic_id,
            owner_group=topic.owner_group,
            status=topic.status,
            description=topic.description,
            hierarchy=topic.hierarchy,
            position=topic.position,
            managed=int(topic.managed),
        )

    async def _upsert_topic_conn(self, conn: Any, topic: Topic) -> None:
        await conn.execute(delete(t_topics).where(t_topics.c.topic_id == topic.topic_id))
        await conn.execute(t_topics.insert().values(**self._topic_row(topic)))

    async def upsert_topic(self, topic: Topic) -> Topic:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await self._upsert_topic_conn(conn, topic)
                # Keep broader topic's narrower_topic_ids in sync
                if topic.broader_topic_id:
                    parent_row = (
                        await conn.execute(
                            select(t_topics).where(t_topics.c.topic_id == topic.broader_topic_id)
                        )
                    ).first()
                    if parent_row is not None:
                        parent = self._row_to_topic(parent_row)
                        if topic.topic_id not in parent.narrower_topic_ids:
                            parent.narrower_topic_ids.append(topic.topic_id)
                            await self._upsert_topic_conn(conn, parent)
                await self._bump_data_epoch_conn(conn, reason=f"upsert_topic:{topic.topic_id}", actor="system")
        return topic

    async def update_topic(
        self, topic_id: str, patch: TopicPatchInput, *, principal: Principal
    ) -> Topic:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            raise AuthenticationError("Revoked principal cannot update topics")
        async with self._write_lock:
            async with self._engine.begin() as conn:
                rows = (await conn.execute(select(t_topics))).fetchall()
                topics_map = {r.topic_id: self._row_to_topic(r) for r in rows}
                updated, modified_list = apply_topic_patch(
                    topics_map,
                    topic_id,
                    pref_label=patch.pref_label,
                    alt_labels=patch.alt_labels,
                    broader_topic_id=patch.broader_topic_id,
                    related_topic_ids=patch.related_topic_ids,
                    merged_into_topic_id=patch.merged_into_topic_id,
                    status=patch.status,
                    topic_kind=patch.topic_kind,
                )
                for t in modified_list:
                    await self._upsert_topic_conn(conn, t)
                await self._bump_data_epoch_conn(conn, reason=f"update_topic:{topic_id}", actor=eff.user_id)
        return updated

    async def list_topics(
        self, *, principal: Principal, include_archived: bool = False
    ) -> list[Topic]:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return []
        async with self._engine.connect() as conn:
            stmt = select(t_topics).order_by(t_topics.c.slug.asc())
            if not include_archived:
                stmt = stmt.where(t_topics.c.status != "archived")
            rows = (await conn.execute(stmt)).fetchall()
        topics = [self._row_to_topic(r) for r in rows]
        if not eff.viewer_only or FIRM_ALL_GROUP in eff.groups:
            return topics
        # Someone who only views certain topics is not told that the others exist
        seen = eff.viewer_topic_ids
        return [
            t.model_copy(
                update={
                    "broader_topic_id": t.broader_topic_id if t.broader_topic_id in seen else None,
                    "merged_into_topic_id": t.merged_into_topic_id if t.merged_into_topic_id in seen else None,
                    "narrower_topic_ids": [i for i in t.narrower_topic_ids if i in seen],
                    "related_topic_ids": [i for i in t.related_topic_ids if i in seen],
                }
            )
            for t in topics
            if t.topic_id in seen
        ]

    async def all_topics(self) -> list[Topic]:
        """Every topic, whatever its status. Unfiltered, like ``topics_in_use``."""
        await self._ensure_init()
        async with self._engine.connect() as conn:
            return [self._row_to_topic(r) for r in (await conn.execute(select(t_topics))).fetchall()]

    async def topics_in_use(self) -> tuple[list[Topic], dict[str, int]]:
        """Every topic, and how many pages, facts and guides are filed under each by topic id.

        Unfiltered. Internal: for start-up and for checking a change, never to return to a caller.
        """
        topics = await self.all_topics()
        async with self._engine.connect() as conn:
            links = (
                await conn.execute(select(t_topic_attachments.c.topic_id, t_topic_attachments.c.target_id).distinct())
            ).fetchall()
            guides = (await conn.execute(select(t_knowledge_items.c.topics_json))).fetchall()
        filed = Counter(r.topic_id for r in links)
        ids = {t.slug: t.topic_id for t in topics}
        filed.update(ids[s] for g in guides for s in set(json.loads(g.topics_json)) if s in ids)
        return topics, dict(filed)

    async def attach_topic(self, attachment: TopicAttachment) -> TopicAttachment:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(t_topic_attachments).where(
                        t_topic_attachments.c.attachment_id == attachment.attachment_id
                    )
                )
                await conn.execute(
                    t_topic_attachments.insert().values(
                        attachment_id=attachment.attachment_id,
                        topic_id=attachment.topic_id,
                        target_type=attachment.target_type,
                        target_id=attachment.target_id,
                        attachment_source=attachment.attachment_source,
                        confidence=attachment.confidence,
                        wall_side=attachment.wall_side.value,
                        read_acl_groups_json=json.dumps(attachment.read_acl_groups),
                    )
                )
        return attachment

    async def list_topic_attachments(
        self,
        *,
        principal: Principal,
        topic_id: str | None = None,
        target_id: str | None = None,
    ) -> list[TopicAttachment]:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return []
        async with self._engine.connect() as conn:
            stmt = select(t_topic_attachments)
            if topic_id:
                stmt = stmt.where(t_topic_attachments.c.topic_id == topic_id)
            if target_id:
                stmt = stmt.where(t_topic_attachments.c.target_id == target_id)
            rows = (await conn.execute(stmt)).fetchall()
        return [
            att
            for r in rows
            if self.policy.can_read_attachment(eff, (att := self._row_to_attachment(r)))
        ]

    async def upsert_knowledge_item(self, item: KnowledgeItem) -> KnowledgeItem:
        await self._ensure_init()
        async with self._write_lock:
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(t_knowledge_items).where(t_knowledge_items.c.item_id == item.item_id)
                )
                await conn.execute(
                    t_knowledge_items.insert().values(
                        item_id=item.item_id,
                        knowledge_kind=item.knowledge_kind,
                        display_name=item.display_name,
                        slug=item.slug,
                        source_path=item.source_path,
                        body_markdown=item.body_markdown,
                        wall_side=item.wall_side.value,
                        read_acl_groups_json=json.dumps(item.read_acl_groups),
                        write_acl_groups_json=json.dumps(item.write_acl_groups),
                        topics_json=json.dumps(item.topics),
                        related_entities_json=json.dumps(item.related_entities),
                        metadata_json=json.dumps(item.metadata),
                        content_sha256=item.content_sha256,
                        valid_from=format_utc(item.valid_from),
                        recorded_at=format_utc(item.recorded_at),
                        okf_version=item.okf_version,
                    )
                )
                # Pages are built from templates kept as knowledge items, and cached by this number.
                await self._bump_data_epoch_conn(conn, reason=f"upsert_knowledge_item:{item.item_id}", actor="system")
        return item

    async def list_knowledge_items(
        self, *, principal: Principal, kind: str | None = None
    ) -> list[KnowledgeItem]:
        await self._ensure_init()
        eff = await self.effective_principal(principal)
        if eff.revoked:
            return []

        async def load() -> list[KnowledgeItem]:
            async with self._engine.connect() as conn:
                rows = (await conn.execute(select(t_knowledge_items).order_by(t_knowledge_items.c.item_id.asc()))).fetchall()
            return [self._row_to_knowledge_item(r) for r in rows]

        return [
            clone_model(ki)
            for ki in await self._cached_scan(t_knowledge_items.name, load)
            if (not kind or ki.knowledge_kind == kind) and self.policy.can_read_record(
                eff,
                wall_side=ki.wall_side,
                read_acl_groups=ki.read_acl_groups,
                record_id=ki.item_id,
            )
        ]
