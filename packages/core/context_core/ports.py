"""Hexagonal port Protocol contracts for Enterprise Context Lake (ADR-002)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping
from contextlib import AbstractAsyncContextManager, AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Protocol, Sequence, runtime_checkable

from context_core.access import ViewerScope
from context_core.models import (
    Claim,
    ClaimCreateInput,
    ClaimUpdateInput,
    ClaimWriteResult,
    ConflictResolutionInput,
    ConflictSet,
    ContextAssemblyReceipt,
    Coverage,
    Entity,
    EntityIdentifier,
    EntityLineageEvent,
    GraphLens,
    GraphPayload,
    ImpactGraphPayload,
    KnowledgeItem,
    MemoryRecord,
    MemoryUpsertInput,
    PolicyEpochState,
    Position,
    Principal,
    SearchFilter,
    SearchHit,
    SkillBinding,
    StalenessReport,
    Topic,
    TopicAttachment,
    TopicPatchInput,
    WatchlistRecord,
    WatchlistUpdateInput,
    Provenance,
)
from context_core.policy import PolicyEngine
from context_core.versioning import ChangeSet, VersionRecord
from context_core.vocabulary import VocabTerm, VocabularyIndex


@runtime_checkable
class GroupResolver(Protocol):
    """Directory group resolver for Entra >200-group overage tokens."""

    def resolve_groups(self, user_id: str, *, policy_epoch: int = 1) -> frozenset[str]: ...


@runtime_checkable
class PolicyPort(Protocol):
    """Fail-closed RBAC, MNPI wall_side barrier, split claim/evidence redaction, and surface gating."""

    def can_read_entity(self, principal: Principal, entity: Entity) -> bool: ...
    def can_read_claim(self, principal: Principal, claim: Claim) -> bool: ...
    def can_read_evidence(self, principal: Principal, claim: Claim) -> bool: ...
    def authorize_write(
        self,
        principal: Principal,
        *,
        target_entity: Entity,
        scope_type: str,
        epistemic_status: str,
        force_supersede: bool,
    ) -> None: ...
    def sanitize_claim_for_principal(self, principal: Principal, claim: Claim) -> Claim | None: ...
    def is_memory_allowed(self, principal: Principal) -> bool: ...


@runtime_checkable
class StorePort(Protocol):
    """Everything the lake asks of a database. Reads that take a principal return only what they may see.

    Methods ending in ``_raw``, and those marked unfiltered, skip that check. They are for the server's own
    use and their results must never go to a caller.
    """

    policy: PolicyEngine

    async def initialize(self) -> None: ...
    async def close(self) -> None: ...
    async def is_empty(self) -> bool: ...
    async def create_api_token(
        self, user_id: str, name: str, expires_in_days: int | None = 90
    ) -> tuple[dict[str, Any], str]: ...
    async def list_api_tokens(self, user_id: str) -> list[dict[str, Any]]: ...
    async def revoke_api_token(self, user_id: str, token_id: str) -> bool: ...
    async def verify_api_token(self, plaintext: str) -> str | None: ...
    async def get_epochs(self) -> PolicyEpochState: ...
    async def effective_principal(self, principal: Principal) -> Principal:
        """The principal, marked revoked if the store says so."""
        ...

    async def is_principal_revoked(self, user_id: str) -> bool: ...
    async def revoke_principal(self, user_id: str, *, reason: str, actor: str) -> PolicyEpochState: ...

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
    ) -> dict[str, Any]: ...
    async def end_viewer_assignment(self, assignment_id: str, *, ended_by: str) -> dict[str, Any]: ...
    async def move_viewer_assignments(self, old_topic_id: str, new_topic_id: str) -> int:
        """Point active assignments at a topic's new id after a rename. Returns how many moved."""
        ...
    async def list_viewer_assignments(self, *, include_ended: bool = False) -> list[dict[str, Any]]: ...
    async def viewer_scope(self, people: Sequence[str], *, as_member: bool) -> ViewerScope | None: ...

    # Entities, Crosswalks, Lineage & Reified Associations
    async def upsert_entity(self, entity: Entity) -> Entity: ...
    async def get_entity(self, entity_id_or_key: str, *, principal: Principal) -> Entity | None: ...
    async def list_entities(
        self,
        *,
        principal: Principal,
        entity_types: Sequence[str] | None = None,
        topic_slug: str | None = None,
        limit: int | None = 200,
        offset: int = 0,
        shared: bool = False,
    ) -> list[Entity]: ...
    async def upsert_identifier(self, ident: EntityIdentifier) -> EntityIdentifier: ...
    async def list_identifiers(
        self,
        entity_id: str,
        *,
        as_of: datetime | None = None,
        recorded_as_of: datetime | None = None,
    ) -> list[EntityIdentifier]: ...
    async def add_lineage_event(self, event: EntityLineageEvent) -> EntityLineageEvent: ...
    async def list_lineage_events(self, entity_id: str, *, principal: Principal) -> list[EntityLineageEvent]: ...
    async def upsert_position(self, pos: Position) -> Position: ...
    async def list_positions(
        self,
        *,
        principal: Principal,
        vehicle_id: str | None = None,
        issuer_id: str | None = None,
    ) -> list[Position]: ...
    async def upsert_coverage(self, cov: Coverage) -> Coverage: ...
    async def list_coverages(
        self,
        *,
        principal: Principal,
        issuer_id: str | None = None,
        status: str | None = None,
    ) -> list[Coverage]: ...
    async def upsert_skill_binding(self, binding: SkillBinding) -> SkillBinding: ...
    async def list_skill_bindings(
        self,
        *,
        skill_entity_id: str | None = None,
        target_entity_id: str | None = None,
    ) -> list[SkillBinding]: ...

    # Bulk reads, so that a page or a search needs a few queries and not one per record
    async def list_identifiers_for(
        self,
        entity_ids: Sequence[str] | None = None,
        *,
        as_of: datetime | None = None,
        recorded_as_of: datetime | None = None,
    ) -> dict[str, list[EntityIdentifier]]: ...
    async def list_lineage_events_for(
        self, entity_ids: Sequence[str] | None = None, *, principal: Principal
    ) -> list[EntityLineageEvent]: ...
    async def get_entities(self, entity_ids: Sequence[str], *, principal: Principal) -> dict[str, Entity]: ...
    async def get_claims(self, claim_ids: Sequence[str], *, principal: Principal) -> dict[str, Claim]: ...

    # Text search. The database supplies text and access sets; context_query does the searching.
    async def search_version(self) -> tuple[int, ...]:
        """Changes whenever a write may have changed the searchable text, including one by another process."""
        ...

    async def search_rows(self) -> tuple[list[Any], list[Any], dict[str, list[str]]]:
        """(entities, current shared claims, identifiers by entity), unfiltered."""
        ...

    async def readable_acl_sets(self, principal: Principal) -> tuple[frozenset[int], frozenset[int]]:
        """The access sets this caller may read in full, and those a topic assignment opens in part."""
        ...

    async def claims_mentioning(self, query: str, *, principal: Principal, limit: int) -> list[Claim]:
        """Claims matched by their source or evidence, checked after redaction for the caller."""
        ...

    # Vocabulary
    async def vocabulary_index(self) -> VocabularyIndex: ...
    async def list_vocab_terms(
        self, *, vocab: str | None = None, statuses: Sequence[str] | None = None
    ) -> list[VocabTerm]: ...
    async def get_vocab_term(self, term_id: str) -> VocabTerm | None: ...
    async def upsert_vocab_term(self, term: VocabTerm) -> VocabTerm: ...
    def drain_new_vocab_terms(self) -> list[VocabTerm]:
        """Terms the store proposed while handling writes since the last call."""
        ...

    # Unfiltered reads and seeding, for the server only
    async def get_entity_raw(self, entity_id_or_key: str) -> Entity | None: ...
    async def get_claim_raw(self, claim_id: str) -> Claim | None: ...
    async def seed_claim_raw(self, claim: Claim) -> Claim: ...
    async def seed_memory_raw(self, memory: MemoryRecord) -> MemoryRecord: ...
    async def seed_watchlist_raw(self, wl: WatchlistRecord) -> WatchlistRecord: ...
    async def export_state(self) -> dict[str, Any]: ...
    async def import_state(self, state: dict[str, Any], *, reset_epochs: bool = False) -> None: ...
    async def diff_staleness(self, *, wall_side: str | None = None) -> StalenessReport: ...

    # Bitemporal Claims & N-Way Conflicts
    async def write_claim(self, payload: ClaimCreateInput, *, principal: Principal) -> ClaimWriteResult: ...
    async def update_claim(
        self, claim_id: str, patch: ClaimUpdateInput, *, principal: Principal, provenance: Provenance | None = None
    ) -> ClaimWriteResult: ...
    async def get_claim(self, claim_id: str, *, principal: Principal) -> Claim | None: ...
    async def visible_claims(
        self, *, principal: Principal, as_of: datetime | None = None, recorded_as_of: datetime | None = None
    ) -> list[Claim]:
        """Every claim ``query_claims`` would give, for counting only: shared, with evidence not redacted."""
        ...

    async def query_claims(
        self,
        *,
        principal: Principal,
        subject_ids: Sequence[str] | None = None,
        object_entity_ids: Sequence[str] | None = None,
        predicates: Sequence[str] | None = None,
        context_purpose: str | None = None,
        scope_types: Sequence[str] | None = None,
        scope_id: str | None = None,
        epistemic_statuses: Sequence[str] | None = None,
        channels: Sequence[str] | None = None,
        as_of: datetime | None = None,
        recorded_as_of: datetime | None = None,
        include_superseded: bool = False,
    ) -> list[Claim]: ...
    async def list_conflicts(
        self,
        *,
        principal: Principal,
        status: str = "open",
        subject_id: str | None = None,
    ) -> list[ConflictSet]: ...
    async def resolve_conflict(
        self, resolution: ConflictResolutionInput, *, principal: Principal
    ) -> ConflictSet: ...

    # Plane 4 Dynamic Hierarchical Topics, Knowledge Factory, Curator Patches & Personal Memory
    async def upsert_topic(self, topic: Topic) -> Topic: ...
    async def update_topic(self, topic_id: str, patch: TopicPatchInput, *, principal: Principal) -> Topic: ...
    async def list_topics(self, *, principal: Principal, include_archived: bool = False) -> list[Topic]: ...
    async def all_topics(self) -> list[Topic]:
        """Every topic, whatever its status. Unfiltered: never return it to a caller."""
        ...
    async def topics_in_use(self) -> tuple[list[Topic], dict[str, int]]:
        """Every topic, and how much is filed under each by topic id. Unfiltered: never return it to a caller."""
        ...
    async def attach_topic(self, attachment: TopicAttachment) -> TopicAttachment: ...
    async def list_topic_attachments(
        self,
        *,
        principal: Principal,
        topic_id: str | None = None,
        target_id: str | None = None,
    ) -> list[TopicAttachment]: ...
    async def upsert_knowledge_item(self, item: KnowledgeItem) -> KnowledgeItem: ...
    async def list_knowledge_items(
        self, *, principal: Principal, kind: str | None = None
    ) -> list[KnowledgeItem]: ...
    async def upsert_memory(self, record: MemoryUpsertInput, *, principal: Principal) -> MemoryRecord: ...
    async def get_memory(self, memory_id: str, *, principal: Principal) -> MemoryRecord | None: ...
    async def list_memories(
        self, *, principal: Principal, skill_id: str | None = None
    ) -> list[MemoryRecord]: ...
    async def delete_memory(self, memory_id: str, *, principal: Principal) -> bool: ...
    async def get_watchlist(self, *, principal: Principal) -> WatchlistRecord: ...
    async def put_watchlist(
        self, watchlist: WatchlistUpdateInput, *, principal: Principal
    ) -> WatchlistRecord: ...

    # Receipts & Audit
    async def record_receipt(self, receipt: ContextAssemblyReceipt) -> None: ...
    async def get_receipt(
        self, receipt_id: str, *, principal: Principal
    ) -> ContextAssemblyReceipt | None: ...


@runtime_checkable
class LedgerPort(Protocol):
    """Record history and change sets (ADR-007). Calls are short and synchronous."""

    def close(self) -> None: ...
    def latest_version(self, record_type: str, record_id: str) -> VersionRecord | None: ...
    def append_version(self, v: VersionRecord) -> VersionRecord: ...
    def append_versions(self, versions: list[VersionRecord]) -> int: ...
    def latest_hashes(self, record_type: str) -> dict[str, str | None]: ...
    def all_hashes(self, record_type: str) -> set[tuple[str, str | None]]: ...
    def list_versions(self, record_type: str, record_id: str) -> list[VersionRecord]: ...
    def get_version(self, record_type: str, record_id: str, version_no: int) -> VersionRecord | None: ...
    def versions_for_change(self, change_id: str) -> list[VersionRecord]: ...
    def latest_versions_with_prefix(self, record_type: str, prefix: str) -> list[VersionRecord]: ...
    def save_change_set(self, cs: ChangeSet) -> ChangeSet: ...
    def get_change_set(self, change_id: str) -> ChangeSet | None: ...
    def list_change_sets(
        self, *, statuses: Iterable[str] | None = None, include_implicit: bool = True, limit: int = 200, author_id: str | None = None
    ) -> list[ChangeSet]: ...
    def change_sets_for_record(self, record_type: str, record_id: str) -> list[ChangeSet]: ...


@runtime_checkable
class SuggestionPort(Protocol):
    """Curation suggestions, and the unfiltered reads their detectors need (never returned to a caller)."""

    async def sync_derived(self, suggestions: Iterable[dict[str, Any]]) -> dict[str, int]: ...
    async def add_notification(
        self, *, fingerprint: str, target_id: str, payload: dict[str, Any], kind: str = ...
    ) -> str: ...
    async def set_status(self, suggestion_id: str, status: str, *, snooze_until: str | None = None) -> None: ...
    async def get(self, suggestion_id: str) -> dict[str, Any] | None: ...
    async def list_for_targets(
        self,
        targets: Iterable[tuple[str, str]],
        *,
        kinds: Iterable[str] | None = None,
        statuses: Iterable[str] = ("open",),
        limit: int = 200,
    ) -> list[dict[str, Any]]: ...
    async def all_memories(self) -> list[MemoryRecord]: ...
    async def layer_claims(self, scope_types: Iterable[str] = ("team", "bu", "firm")) -> list[Claim]: ...


@runtime_checkable
class ProposalPort(Protocol):
    """What assistants asked to change, kept until the person they work for decides (ADR-017).

    A row is {proposal_id, user_id, status, rev, body, created_at, updated_at, expires_at}. Rows belong to one
    person: every read names the owner.
    """

    async def add_proposal(self, row: dict[str, Any]) -> None: ...
    async def get_proposal(self, proposal_id: str, *, user_id: str) -> dict[str, Any] | None: ...
    async def list_proposals(self, user_id: str) -> list[dict[str, Any]]:
        """Newest first."""
        ...

    async def save_proposal(self, row: dict[str, Any]) -> bool:
        """Write status and body, and raise ``rev``, only if ``rev`` is still the one read. False when it is not."""
        ...


@runtime_checkable
class UsagePort(Protocol):
    """Daily totals of what was read and searched for (ADR-019). Unfiltered: ``context_core.usage`` decides who sees what."""

    async def add_usage(
        self,
        pages: Mapping[tuple[str, str, str, str, str], tuple[int, int]],
        searches: Mapping[tuple[str, str, str, str, str], int],
        topics: Mapping[tuple[str, str, str], int],
    ) -> None:
        """Add to the totals: (day, page, unit, side, via) -> (reads, times seen in search results), and
        (day, unit, side, via, outcome) -> searches, and (week, topic, outcome) -> searches. All of it or none."""
        ...

    async def page_usage(self, since: str, before: str) -> list[dict[str, Any]]:
        """Added up from one day to before another: page, unit_id, wall_side, via, reads, seen, first_day."""
        ...

    async def search_usage(self, since: str, before: str) -> list[dict[str, Any]]:
        """Added up in the same way: unit_id, wall_side, via, outcome, searches, first_day."""
        ...

    async def topic_usage(self, since: str, before: str) -> list[dict[str, Any]]:
        """Not added up: week, topic_id, outcome, searches."""
        ...

    async def page_access(self, pages: Collection[str]) -> dict[str, tuple[str, frozenset[str]]]:
        """Each page's side and the groups that may read it, by key. Pages that no longer exist are left out."""
        ...

    async def clear_usage(self, before: str) -> None: ...


@runtime_checkable
class AgentPort(Protocol):
    """Keys, findings and the log of hosted agents (ADR-020). Unfiltered: ``context_core.agent_service`` decides who sees what."""

    async def add_agent_key(
        self, *, agent_id: str, unit_id: str, created_by: str, created_email: str, expires_at: str
    ) -> tuple[dict[str, Any], str]:
        """The key's row and the key itself, which is not kept."""
        ...

    async def verify_agent_key(self, plaintext: str) -> dict[str, Any] | None:
        """The row of a key that is right, not revoked and not out of date."""
        ...

    async def touch_agent_key(self, key_id: str) -> None: ...
    async def list_agent_keys(self, unit_ids: Iterable[str]) -> list[dict[str, Any]]: ...
    async def revoke_agent_key(self, key_id: str, *, revoked_by: str) -> bool: ...
    async def get_finding(self, finding_id: str) -> dict[str, Any] | None: ...
    async def save_finding(self, row: dict[str, Any]) -> None:
        """Add a finding, or write over the earlier one with the same id."""
        ...

    async def decide_finding(self, finding_id: str, *, status: str, body: dict[str, Any], decided_by: str) -> bool:
        """False when it is no longer open."""
        ...

    async def list_findings(
        self, unit_ids: Iterable[str], *, wall_sides: Iterable[str], statuses: Iterable[str] = ("open",), agent_id: str | None = None, limit: int = 500
    ) -> list[dict[str, Any]]:
        """Newest first. The sides are chosen before the limit, or a full list would tell of rows left out of it."""
        ...

    async def add_agent_log(self, row: dict[str, Any]) -> None: ...
    async def list_agent_log(
        self, unit_ids: Iterable[str], *, wall_sides: Iterable[str], agent_id: str | None = None, run_id: str | None = None, action: str | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        """Newest first."""
        ...

    async def clear_agent_log(self, before: str) -> None: ...


@runtime_checkable
class TransferPort(Protocol):
    """Moves everything in a database, table by table, as plain rows (``context_storage.move``).

    Rows are dictionaries of text, numbers, booleans and None. They include private-side text, personal notes
    and hashed access tokens, so they may only go straight into another database.
    """

    tables: tuple[str, ...]

    async def used_tables(self) -> list[str]:
        """Tables that already hold something someone put there. A new, empty lake has none."""
        ...

    def hold(self) -> AbstractContextManager[None]:
        """While this is open, nobody else can write to the database."""
        ...

    def read(self, table: str) -> AsyncIterator[list[dict[str, Any]]]:
        """Every row of a table, in batches, in the order it was written where that matters."""
        ...

    def replace_all(self) -> AbstractAsyncContextManager[Callable[[str, list[dict[str, Any]]], Awaitable[None]]]:
        """A transaction that clears the database and yields ``write(table, rows)``. Kept only if it exits cleanly."""
        ...


def port_members(port: type) -> frozenset[str]:
    """The names a class must have to fill ``port``."""
    return frozenset(n for n in {*vars(port), *port.__annotations__} if not n.startswith("_"))


@dataclass(frozen=True)
class Storage:
    """One database, ready to use: what a storage module returns (ADR-015).

    Checked when it is made, so a module that lacks a method stops the server from starting instead of
    failing on the first request that needs it.
    """

    store: StorePort
    ledger: LedgerPort
    suggestions: SuggestionPort
    transfer: TransferPort | None = None  # without it the database works, but a lake cannot be moved to or from it
    proposals: ProposalPort | None = None  # required too: checked below
    usage: UsagePort | None = None  # without it the lake works, but stewards cannot see what gets used
    agents: AgentPort | None = None  # without it the lake works, but no hosted agent can be let in

    def __post_init__(self) -> None:
        missing = [
            f"{field}.{name}"
            for field, port in (("store", StorePort), ("ledger", LedgerPort), ("suggestions", SuggestionPort), ("proposals", ProposalPort))
            for name in sorted(port_members(port))
            if getattr(getattr(self, field), name, None) is None
        ]
        if missing:
            raise TypeError("This storage module is incomplete. Missing: " + ", ".join(missing))


@runtime_checkable
class RetrievalPort(Protocol):
    """ACL-enforced search, facet filtering, and neighbour traversal port."""

    async def filter_items(self, flt: SearchFilter, *, principal: Principal) -> list[SearchHit]: ...
    async def search(
        self,
        query: str,
        *,
        flt: SearchFilter | None = None,
        principal: Principal,
        limit: int = 25,
    ) -> list[SearchHit]: ...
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
    ) -> GraphPayload: ...


@runtime_checkable
class GraphProjectionPort(Protocol):
    """Deterministic post-ACL diagnostic graph projection and reverse impact traversal."""

    async def project_graph(
        self,
        *,
        principal: Principal,
        lens: GraphLens = "topic",
        focus_id: str | None = None,
        hops: int = 2,
        search_query: str | None = None,
        filters: SearchFilter | None = None,
        as_of: datetime | None = None,
        recorded_as_of: datetime | None = None,
    ) -> GraphPayload: ...
    async def impact_traversal(
        self,
        node_id: str,
        *,
        principal: Principal,
        max_depth: int = 5,
        as_of: datetime | None = None,
        recorded_as_of: datetime | None = None,
    ) -> ImpactGraphPayload: ...


@runtime_checkable
class StalenessCheckable(Protocol):
    """Optional deterministic zero-LLM SHA-256 staleness verification capability."""

    async def diff_staleness(self, *, wall_side: str | None = None) -> StalenessReport: ...
