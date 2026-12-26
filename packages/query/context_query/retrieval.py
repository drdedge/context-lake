"""Search, filtering and neighbour lookups over what the caller may read (ADR-002)."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime
from typing import Any, Sequence

from context_core.compression import ensure_utc, utc_now
from context_core.contents import is_guide
from context_core.evidence import without_label
from context_core.exceptions import AuthenticationError
from context_core.graph import GraphProjectionService
from context_core.filing import guides_under, pages_under
from context_core.models import (
    Claim,
    Coverage,
    Entity,
    EntityIdentifier,
    GraphPayload,
    MemoryRecord,
    Principal,
    SearchFilter,
    SearchHit,
)
from context_core.policy import PolicyEngine
from context_core.ports import StorePort
from context_core.records import figures_named

from context_query.query_words import Query, parse, without_filler
from context_query.text_search import HALF, TextSearch, least


def _claim_matches_filter(claim: Claim, flt: SearchFilter | None) -> bool:
    if flt is None:
        return True
    if flt.domain_nature and claim.facets.domain_nature != flt.domain_nature:
        return False
    if flt.modality and claim.facets.modality != flt.modality:
        return False
    if flt.epistemic_temporal and claim.facets.epistemic_temporal != flt.epistemic_temporal:
        return False
    if flt.actual_stage and claim.facets.actual_stage != flt.actual_stage:
        return False
    if flt.periodicity and claim.facets.periodicity != flt.periodicity:
        return False
    if flt.ingestion_channel and claim.facets.ingestion_channel != flt.ingestion_channel:
        return False
    if flt.scope_types and claim.scope_type not in flt.scope_types:
        return False
    if flt.epistemic_statuses and claim.epistemic_status not in flt.epistemic_statuses:
        return False
    return True


def _has_claim_facet_filters(flt: SearchFilter | None) -> bool:
    if flt is None:
        return False
    return any(
        [
            flt.domain_nature,
            flt.modality,
            flt.epistemic_temporal,
            flt.actual_stage,
            flt.periodicity,
            flt.ingestion_channel,
            flt.scope_types,
            flt.epistemic_statuses,
        ]
    )


def _is_plain(flt: SearchFilter | None) -> bool:
    """True for a search of the lake as it is now, with no filters or only topics."""
    return flt is None or not flt.model_dump(exclude={"limit", "offset", "topics"}, exclude_defaults=True)


class LakeRetriever:
    """The search box, filters and neighbours, always over what the caller may read."""

    def __init__(self, store: StorePort, policy: PolicyEngine | None = None) -> None:
        self.store = store
        self.policy = policy or PolicyEngine()
        self._graph = GraphProjectionService(store, self.policy)
        self.text = TextSearch(store)

    async def _check_active_principal(self, principal: Principal) -> Principal:
        if principal.revoked or await self.store.is_principal_revoked(principal.user_id):
            raise AuthenticationError("Principal is revoked")
        return principal

    async def _identifiers_by_entity(
        self, entity_ids: Sequence[str], *, as_of: datetime, recorded_as_of: datetime
    ) -> dict[str, list[EntityIdentifier]]:
        return await self.store.list_identifiers_for(list(entity_ids), as_of=as_of, recorded_as_of=recorded_as_of)

    async def _authorized_slice(
        self, *, principal: Principal, flt: SearchFilter | None
    ) -> dict[str, Any]:
        eff = await self._check_active_principal(principal)
        eff_as_of = ensure_utc(flt.as_of) if flt and flt.as_of else utc_now()
        eff_rec = ensure_utc(flt.recorded_as_of) if flt and flt.recorded_as_of else utc_now()

        entities = await self.store.list_entities(
            principal=eff,
            entity_types=flt.entity_types if flt else None,
            topic_slug=flt.topic_slug if flt else None,
            limit=None,
            offset=0,
        )
        if flt and flt.topics:
            within = await pages_under(self.store, eff, flt.topics)
            entities = [e for e in entities if e.entity_id in within]
        entity_map = {e.entity_id: e for e in entities}

        claims = await self.store.query_claims(
            principal=eff,
            as_of=eff_as_of,
            recorded_as_of=eff_rec,
            include_superseded=False,
        )
        conflicts = await self.store.list_conflicts(principal=eff, status="open")
        coverages = await self.store.list_coverages(principal=eff)
        topics = await self.store.list_topics(principal=eff, include_archived=False)
        attachments = await self.store.list_topic_attachments(principal=eff)
        knowledge_items = await self.store.list_knowledge_items(principal=eff)

        memories: list[MemoryRecord] = []
        if self.policy.is_memory_allowed(eff):
            memories = await self.store.list_memories(principal=eff)

        topic_by_id = {t.topic_id: t for t in topics}
        claim_by_id = {c.claim_id: c for c in claims}
        entity_topics: dict[str, list[str]] = defaultdict(list)
        for att in attachments:
            t = topic_by_id.get(att.topic_id)
            if t is None:
                continue
            target_eid: str | None = None
            if att.target_type == "claim" and att.target_id in claim_by_id:
                target_eid = claim_by_id[att.target_id].subject_id
            elif att.target_id in entity_map:
                target_eid = att.target_id
            if target_eid and t.slug not in entity_topics[target_eid]:
                entity_topics[target_eid].append(t.slug)

        conflict_subjects = {
            cs.subject_id
            for cs in conflicts
            if any(cid in claim_by_id for cid in cs.claim_ids)
        }
        issuer_cov: dict[str, Coverage] = {c.issuer_entity_id: c for c in coverages}

        return {
            "principal": eff,
            "as_of": eff_as_of,
            "recorded_as_of": eff_rec,
            "entities": entities,
            "entity_map": entity_map,
            "claims": claims,
            "conflicts": conflicts,
            "conflict_subjects": conflict_subjects,
            "issuer_cov": issuer_cov,
            "topics": topics,
            "topic_by_id": topic_by_id,
            "attachments": attachments,
            "entity_topics": entity_topics,
            "knowledge_items": knowledge_items,
            "memories": memories,
        }

    def _filter_entities_by_facets(
        self, slice_data: dict[str, Any], flt: SearchFilter | None
    ) -> list[Entity]:
        entities: list[Entity] = slice_data["entities"]
        claims: list[Claim] = slice_data["claims"]
        conflict_subjects: set[str] = slice_data["conflict_subjects"]
        issuer_cov: dict[str, Coverage] = slice_data["issuer_cov"]

        out = list(entities)
        if flt is None:
            return out
        if flt.coverage_statuses:
            allowed_cov = set(flt.coverage_statuses)
            out = [
                e
                for e in out
                if (e.entity_id in issuer_cov and issuer_cov[e.entity_id].coverage_status in allowed_cov)
                or str(e.attributes.get("coverage_status") or "") in allowed_cov
            ]
        if flt.conflicts_only:
            out = [e for e in out if e.entity_id in conflict_subjects]
        if _has_claim_facet_filters(flt):
            matching_eids: set[str] = set()
            for c in claims:
                if _claim_matches_filter(c, flt):
                    matching_eids.add(c.subject_id)
                    if c.object_entity_id:
                        matching_eids.add(c.object_entity_id)
            out = [e for e in out if e.entity_id in matching_eids]
        return out

    async def filter_items(self, flt: SearchFilter, *, principal: Principal) -> list[SearchHit]:
        data = await self._authorized_slice(principal=principal, flt=flt)
        filtered_entities = self._filter_entities_by_facets(data, flt)
        entity_topics = data["entity_topics"]
        conflict_subjects = data["conflict_subjects"]

        hits: list[SearchHit] = []
        for ent in filtered_entities[flt.offset : flt.offset + flt.limit]:
            hits.append(
                SearchHit(
                    hit_type="entity",
                    id=ent.entity_id,
                    canonical_key=ent.canonical_key,
                    display_name=ent.display_name,
                    entity_type=ent.entity_type,
                    summary=ent.description,
                    score=1.0,
                    wall_side=ent.wall_side,
                    topics=sorted(entity_topics.get(ent.entity_id, [])),
                    epistemic_status="disputed" if ent.entity_id in conflict_subjects else "approved_fact",
                    has_conflict=ent.entity_id in conflict_subjects,
                )
            )
        return hits

    async def neighbours(
        self,
        entity_id_or_key: str,
        *,
        principal: Principal,
        depth: int = 1,
        direction: str = "both",
        predicates: Sequence[str] | None = None,
        as_of: datetime | None = None,
        recorded_as_of: datetime | None = None,
    ) -> GraphPayload:
        eff = await self._check_active_principal(principal)
        payload = await self._graph.project_graph(
            principal=eff,
            lens="topic",
            focus_id=entity_id_or_key,
            hops=max(1, min(depth, 3)),
            direction=direction,
            as_of=as_of,
            recorded_as_of=recorded_as_of,
        )
        if predicates:
            pred_set = set(predicates)
            kept_edges = [e for e in payload.edges if e.predicate in pred_set]
            focus_ent = await self.store.get_entity(entity_id_or_key, principal=eff)
            kept_nids = {e.source for e in kept_edges} | {e.target for e in kept_edges}
            if focus_ent is not None:
                kept_nids.add(focus_ent.entity_id)
            kept_nodes = [n for n in payload.nodes if n.id in kept_nids]
            payload = payload.model_copy(
                update={
                    "nodes": kept_nodes,
                    "edges": kept_edges,
                    "stats": payload.stats.model_copy(
                        update={"node_count": len(kept_nodes), "edge_count": len(kept_edges)}
                    ),
                }
            )
        return payload

    async def search(
        self,
        query: str,
        *,
        flt: SearchFilter | None = None,
        principal: Principal,
        limit: int = 25,
    ) -> list[SearchHit]:
        q_raw = (query or "").strip()
        if q_raw and _is_plain(flt):
            topics = flt.topics if flt else None
            hits = await self._quick_search(q_raw, principal=principal, limit=limit, topics=topics)
            if all(h.matched for h in hits) and (words := without_filler(q_raw)):
                hits = await self._quick_search(words, principal=principal, limit=limit, topics=topics)
            return hits
        # With filters or a past date, everything the caller could read then has to be looked at.
        data = await self._authorized_slice(principal=principal, flt=flt)
        if not q_raw:
            return await self.filter_items(flt or SearchFilter(limit=limit), principal=principal)

        q_lower = q_raw.lower()
        # Preserve cohesive tokens (identifiers, canary tokens, canonical keys) — split only on whitespace/commas
        tokens = [t for t in re.split(r"[\s,]+", q_lower) if t]
        regex = re.compile(re.escape(q_raw), re.IGNORECASE)

        filtered_entities = self._filter_entities_by_facets(data, flt)
        idents_by_eid = await self._identifiers_by_entity(
            [e.entity_id for e in filtered_entities], as_of=data["as_of"], recorded_as_of=data["recorded_as_of"]
        )
        allowed_eids = {e.entity_id for e in filtered_entities}
        entity_map: dict[str, Entity] = data["entity_map"]
        entity_topics: dict[str, list[str]] = data["entity_topics"]
        conflict_subjects: set[str] = data["conflict_subjects"]

        # Words may be in different statements on a page, or name a topic it is filed under, as in the plain search
        words = await parse(self.store, data["principal"], q_raw)
        said: dict[str, list[str]] = defaultdict(list)
        for c in data["claims"]:
            if _claim_matches_filter(c, flt):
                said[c.subject_id].append(c.object_value)

        hits: list[SearchHit] = []

        # 1. Entities (manifest + exact canonical_key/alias + regex)
        for ent in filtered_entities:
            score = 0.0
            matched: list[str] = []
            snippet: str | None = None
            if q_lower == ent.canonical_key.lower() or q_lower == ent.display_name.lower():
                score += 10.0
            elif any(q_lower == a.lower() for a in ent.aliases):
                score += 9.0
            elif q_lower in ent.display_name.lower() or q_lower in ent.canonical_key.lower():
                score += 6.0
            elif any(q_lower in a.lower() for a in ent.aliases):
                score += 5.5
            elif regex.search(ent.description):
                score += 3.5
                snippet = ent.description[:180]
            elif len(tokens) > 1:
                hay = f"{ent.display_name} {ent.canonical_key} {' '.join(ent.aliases)} {ent.description} {' '.join(entity_topics.get(ent.entity_id, []))}".lower()
                tok_hits = sum(1 for tok in tokens if tok in hay)
                if tok_hits == len(tokens):
                    score += 4.0
                elif words is not None:
                    have = words.words_in(f"{hay} {' '.join(said[ent.entity_id])}").union(
                        *(t.words for t in words.topics if ent.entity_id in t.pages))
                    matched = list(words.matched(have))
                    share = words.share(have)
                    score += 3.0 if share == 1.0 else 2.0 * share if share >= HALF else 0.0

            # Identifier match (bitemporal)
            for ident in idents_by_eid.get(ent.entity_id, ()):
                if q_lower == ident.identifier_value.lower():
                    score += 9.5
                    snippet = f"{ident.scheme.upper()}: {ident.identifier_value}"
                elif q_lower in ident.identifier_value.lower():
                    score += 5.0
                    snippet = f"{ident.scheme.upper()}: {ident.identifier_value}"
            if score >= 5.0:
                matched = []  # an identifier matched the whole query

            if score > 0.0:
                hits.append(
                    SearchHit(
                        hit_type="entity",
                        id=ent.entity_id,
                        canonical_key=ent.canonical_key,
                        display_name=ent.display_name,
                        entity_type=ent.entity_type,
                        summary=ent.description,
                        snippet=snippet or ent.description[:180],
                        score=round(score, 4),
                        wall_side=ent.wall_side,
                        topics=sorted(entity_topics.get(ent.entity_id, [])),
                        epistemic_status="disputed" if ent.entity_id in conflict_subjects else "approved_fact",
                        has_conflict=ent.entity_id in conflict_subjects,
                        matched=matched,
                    )
                )

        # 2. Authorized claims (NEVER search redacted excerpt/evidence_uri!)
        for clm in data["claims"]:
            if not _claim_matches_filter(clm, flt):
                continue
            if flt and (flt.entity_types or flt.topic_slug or flt.topics or flt.coverage_statuses) and clm.subject_id not in allowed_eids:
                continue
            # Note: clm is already caller-sanitized by StorePort (`provenance.excerpt` and `evidence_uri` are None if redacted!)
            searchable = f"{clm.predicate} {clm.object_value} {clm.context_purpose} {clm.provenance.source_system} {without_label(clm.provenance.excerpt)}"
            score = 0.0
            if regex.search(clm.object_value):
                score += 6.0
            elif regex.search(searchable):
                score += 4.0
            else:
                hay = searchable.lower()
                tok_hits = sum(1 for tok in tokens if tok in hay)
                if tokens and tok_hits == len(tokens):
                    score += 3.0

            if score > 0.0:
                subj = entity_map.get(clm.subject_id)
                hits.append(
                    SearchHit(
                        hit_type="claim",
                        id=clm.claim_id,
                        canonical_key=subj.canonical_key if subj else clm.subject_id,
                        display_name=f"{subj.display_name if subj else clm.subject_id} — {clm.predicate}",
                        entity_type=subj.entity_type if subj else None,
                        summary=clm.object_value,
                        snippet=clm.object_value[:180],
                        score=round(score, 4),
                        wall_side=clm.acl.wall_side,
                        topics=sorted(entity_topics.get(clm.subject_id, [])),
                        epistemic_status=clm.epistemic_status,
                        has_conflict=clm.epistemic_status == "disputed",
                        evidence_redacted=clm.evidence_redacted,
                    )
                )

        if not (flt and (flt.entity_types or flt.conflicts_only or _has_claim_facet_filters(flt))):
            hits += self._other_hits(q_raw, data["knowledge_items"], data["topics"], data["memories"], flt.topic_slug if flt else None)

        hits.sort(key=lambda h: (-h.score, h.hit_type, h.id))
        return hits[:limit]

    async def _quick_search(
        self, query: str, *, principal: Principal, limit: int, topics: list[str] | None = None
    ) -> list[SearchHit]:
        """The search box: ripgrep for pages and claims, then the few topics, guides and own notes."""
        eff = await self._check_active_principal(principal)
        within = await pages_under(self.store, eff, topics) if topics else None
        listed = await self.store.list_topics(principal=eff, include_archived=True)
        words = await parse(self.store, eff, query, listed, typing=True)
        found = await self.text.lookup(query, words=words, principal=eff, limit=limit, within=within)
        page_ids = sorted({f.entity.entity_id for f in found if f.entity})
        all_topics = [t for t in listed if t.status != "archived"]
        topics_of = await self._topics_of(set(page_ids), all_topics, eff)
        conflicts = {c.subject_id for c in await self.store.list_conflicts(principal=eff, status="open") if c.claims}
        idents = await self._identifiers_by_entity(page_ids, as_of=utc_now(), recorded_as_of=utc_now())
        hits: list[SearchHit] = []
        for f in found:
            page = f.entity
            assert page is not None
            shared = {"entity_type": page.entity_type, "canonical_key": page.canonical_key, "score": round(f.score, 4), "matched": list(f.matched),
                      "topics": topics_of.get(page.entity_id, [])}
            if f.claim is None:
                code = next((i for i in idents.get(page.entity_id, ()) if query.lower() in i.identifier_value.lower()), None)
                disputed = page.entity_id in conflicts
                if figures := [] if f.matched else figures_named(page, query):
                    # Someone looking for a figure wants where it is kept before the pages that use it
                    shared["score"] = max(shared["score"], 7.0)
                hits.append(SearchHit(
                    hit_type="entity", id=page.entity_id, display_name=page.display_name,
                    summary=f"Holds {', '.join(figures)}" if figures else page.description,
                    snippet=f"{code.scheme.upper()}: {code.identifier_value}" if code else page.description[:180],
                    wall_side=page.wall_side, epistemic_status="disputed" if disputed else "approved_fact",
                    has_conflict=disputed, **shared,
                ))
            else:
                c = f.claim
                hits.append(SearchHit(
                    hit_type="claim", id=c.claim_id, display_name=f"{page.display_name} — {c.predicate}",
                    summary=c.object_value, snippet=c.object_value[:180],
                    wall_side=c.acl.wall_side, epistemic_status=c.epistemic_status,
                    has_conflict=c.epistemic_status == "disputed", evidence_redacted=c.evidence_redacted, **shared,
                ))
        guides = [k for k in await self.store.list_knowledge_items(principal=eff) if is_guide(k)]
        if topics:
            here = await guides_under(self.store, eff, topics)
            hits += self._other_hits(query, [k for k in guides if k.item_id in here], [], [], words=words)
        else:
            memories = await self.store.list_memories(principal=eff) if self.policy.is_memory_allowed(eff) else []
            hits += self._other_hits(query, guides, all_topics, memories, words=words)
        floor = least(h.score + 0.01 for h in hits) - 0.01  # scores fall slightly down a list
        hits = [h for h in hits if h.score >= floor]
        hits.sort(key=lambda h: (-h.score, h.hit_type != "entity", h.hit_type, h.id))
        return hits[:limit]

    async def _topics_of(self, page_ids: set[str], topics: list[Any], principal: Principal) -> dict[str, list[str]]:
        slugs = {t.topic_id: t.slug for t in topics}
        out: dict[str, set[str]] = defaultdict(set)
        links = [a for a in await self.store.list_topic_attachments(principal=principal) if a.topic_id in slugs]
        claims = await self.store.get_claims([a.target_id for a in links if a.target_type == "claim"], principal=principal)
        for a in links:
            target = claims[a.target_id].subject_id if a.target_id in claims else a.target_id
            if target in page_ids:
                out[target].add(slugs[a.topic_id])
        return {k: sorted(v) for k, v in out.items()}

    @staticmethod
    def _other_hits(
        query: str, items: Sequence[Any], topics: Sequence[Any], memories: Sequence[MemoryRecord], topic_slug: str | None = None,
        *, words: Query | None = None,
    ) -> list[SearchHit]:
        """Guides, topics and the caller's own notes. Each list holds only what the caller may read.

        A match for some of the words scores the part it covers, under 1, below every match for all of them.
        """
        def part(have: frozenset[str]) -> tuple[float, list[str]]:
            """The score for these words of the query and, if some are missing, the words themselves."""
            if words is None or not have:
                return 0.0, []
            some = list(words.matched(have))
            return (words.share(have) if some else 2.5), some

        q_lower = query.lower()
        tokens = [t for t in re.split(r"[\s,]+", q_lower) if t]
        regex = re.compile(re.escape(query), re.IGNORECASE)
        hits: list[SearchHit] = []
        for ki in items:
            if topic_slug and topic_slug.lower() not in ki.topics:
                continue
            matched: list[str] = []
            searchable = f"{ki.display_name} {ki.slug} {ki.body_markdown} {' '.join(ki.topics)} {' '.join(ki.related_entities)}"
            score = 0.0
            if regex.search(ki.display_name) or regex.search(ki.slug):
                score += 5.5
            elif regex.search(ki.body_markdown):
                score += 3.5
            else:
                hay = searchable.lower()
                tok_hits = sum(1 for tok in tokens if tok in hay)
                if tokens and tok_hits == len(tokens):
                    score += 2.5
                elif words is not None:
                    filed = [t.words for t in words.topics if t.slugs.intersection(ki.topics)]
                    score, matched = part(words.words_in(searchable).union(*filed))
            if score > 0.0:
                hits.append(
                    SearchHit(
                        hit_type="knowledge_item",
                        id=ki.item_id,
                        canonical_key=ki.item_id,
                        display_name=ki.display_name,
                        entity_type="knowledge_item",
                        summary=ki.knowledge_kind,
                        snippet=ki.body_markdown[:180],
                        score=round(score, 4),
                        wall_side=ki.wall_side,
                        topics=list(ki.topics),
                        matched=matched,
                    )
                )

        named = {t.topic.topic_id: t.words for t in words.topics} if words else {}
        for topic in topics:
            hay = f"{topic.pref_label} {topic.slug} {' '.join(topic.alt_labels)}".lower()
            whole = q_lower in hay or (tokens and all(t in hay for t in tokens))
            some, matched = (0.0, []) if whole else part(named.get(topic.topic_id, frozenset()))
            if whole or some:
                hits.append(
                    SearchHit(
                        hit_type="topic",
                        id=topic.topic_id,
                        canonical_key=topic.topic_id,
                        display_name=topic.pref_label,
                        entity_type="topic",
                        summary=topic.description or "Topic",
                        snippet=", ".join(topic.alt_labels) if topic.alt_labels else topic.slug,
                        score=some or (4.5 if q_lower in topic.slug or q_lower in topic.pref_label.lower() else 2.5),
                        topics=[topic.slug],
                        matched=matched,
                    )
                )

        for mem in memories:
            hay = f"{mem.key} {mem.content} {' '.join(mem.tags)}".lower()
            whole = q_lower in hay or (tokens and all(t in hay for t in tokens))
            some, matched = (0.0, []) if whole or words is None else part(words.words_in(hay))
            if whole or some:
                hits.append(
                    SearchHit(
                        hit_type="memory",
                        id=mem.memory_id,
                        canonical_key=f"memory:{mem.key}",
                        display_name=f"My Note: {mem.key}",
                        entity_type="memory",
                        summary=mem.scope_type,
                        snippet=mem.content[:180],
                        score=some or 5.0,
                        topics=[],
                        matched=matched,
                    )
                )
        return hits
