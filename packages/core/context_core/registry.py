"""AdapterRegistry: the services wired together at start-up (ADR-002)."""

from __future__ import annotations

from typing import Any

from context_core.graph import GraphProjectionService
from context_core.policy import PolicyEngine
from context_core.ports import LedgerPort, ProposalPort, RetrievalPort, StorePort, SuggestionPort
from context_core.usage import Usage


class AdapterRegistry:
    """Holds the store, search, graph, policy, version ledger, change-set service and curation store."""

    def __init__(
        self,
        *,
        store: StorePort,
        retrieval: RetrievalPort,
        policy: PolicyEngine,
        ledger: LedgerPort,
        versions: Any,
        curation: SuggestionPort,
        proposals: ProposalPort,
        usage: Usage,
    ) -> None:
        self.store = store
        self.retrieval = retrieval
        self.policy = policy
        self.graph = GraphProjectionService(store, policy)
        self.ledger = ledger
        self.versions = versions
        self.curation = curation
        self.proposals = proposals
        self.usage = usage

    async def close_all(self) -> None:
        await self.store.close()
