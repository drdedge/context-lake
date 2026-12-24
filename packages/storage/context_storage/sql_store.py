"""Every record type over any SQL database (ADR-002, ADR-015). Each part lives in its own store_*.py file."""

from __future__ import annotations

from context_storage.store_access import AccessRecords
from context_storage.store_claims import ClaimRecords
from context_storage.store_entities import EntityRecords
from context_storage.store_personal import PersonalRecords
from context_storage.store_search import SearchReads
from context_storage.store_topics import TopicRecords
from context_storage.store_transfer import StateTransfer


class SqlStore(EntityRecords, ClaimRecords, TopicRecords, PersonalRecords, AccessRecords, SearchReads, StateTransfer):
    """Fills StorePort in standard SQL. A database adds its own hooks (see ``StoreBase``)."""
