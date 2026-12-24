"""Runtime wiring for Enterprise Context Lake (AdapterRegistry, Auth, FastMCP)."""

from __future__ import annotations

import logging
import os
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from context_core.agent_service import AgentService
from context_core.change_service import ChangeSetService
from context_core.models import ActorMode, ChannelMode, Entity
from context_core.filing import end_topic_viewing
from context_core.hierarchies import Hierarchies, HierarchyError, PageKinds, released
from context_core.org import FIRM_STEWARD_GROUP, OrgDirectory
from context_core.policy import PolicyEngine, PrincipalDirectory
from context_core.ports import Storage
from context_core.registry import AdapterRegistry
from context_core.usage import Usage
from context_core.versioned_store import VersionedStore
from context_core.vocabulary import VocabTerm, validate_term_change
from context_core.wiki import WikiService
from context_mcp.runtime import LakeRuntime
from context_query.query_words import without_filler, words_of
from context_query.retrieval import LakeRetriever
from context_storage import open_copy, open_sqlite

from context_api.auth import ApiAuthMode, AuthService
from context_api.events import EventBus

__all__ = ["AppRuntimeContext", "build_runtime_context_sync", "create_runtime_context", "load_storage", "open_copy"]

logger = logging.getLogger(__name__)

load_dotenv(override=False)

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[3]


def load_storage(spec: str, *, policy: PolicyEngine, repo_root: Path, env: Mapping[str, str] | None = None) -> Storage:
    """Open the database named by ``package.module:function``; the function receives the environment (ADR-015)."""
    module, _, name = spec.partition(":")
    try:
        factory: Any = getattr(import_module(module), name or "create")
    except (ImportError, AttributeError) as exc:
        raise RuntimeError(f"Cannot load the storage module {spec!r}: {exc}") from exc
    storage = factory(os.environ if env is None else env, policy=policy, repo_root=repo_root)
    if not isinstance(storage, Storage):
        raise RuntimeError(f"The storage module {spec!r} must return a context_core.ports.Storage")
    return storage


def _topics_in(org: OrgDirectory | None) -> Callable[[str], list[str]]:
    """Finds the organisation file's topics that a search names, by search's own rules, the longest names first. Topics
    made in the app are left out: anyone could make one to find out who searches for a word.

    Each name is taken apart once, and looked up by one of its words, because this runs for every search.
    """
    nodes = org.hierarchies.nodes.values() if org is not None and org.hierarchies else ()
    replaced: dict[str, list[str]] = {}
    for n in nodes:
        if n.replaced_by:
            replaced.setdefault(n.replaced_by, []).extend((n.label, *n.synonyms))
    named: dict[str, list[tuple[frozenset[str], str]]] = {}
    for n in nodes:
        if not n.retired:
            for name in (n.label, n.id, *n.synonyms, *replaced.get(n.id, ())):
                for words in {frozenset(words_of(name)), frozenset(words_of(name.replace("-", " ")))} - {frozenset()}:
                    named.setdefault(min(words), []).append((words, n.id))

    def find(text: str) -> list[str]:
        asked = set(words_of(without_filler(text) or text))
        best: dict[str, int] = {}
        for word in asked:
            for words, topic in named.get(word, ()):
                if words <= asked:
                    best[topic] = max(best.get(topic, 0), len(words))
        return sorted(best, key=lambda t: (-best[t], t))

    return find


def build_registry(storage: Storage, policy: PolicyEngine, org: OrgDirectory | None = None) -> AdapterRegistry:
    """Put search, history and the approval rules on top of a database.

    The store is wrapped in a VersionedStore, so every write is recorded in history and goes through the
    approval rules (ADR-007), whichever database is underneath.
    """
    store = VersionedStore(storage.store, storage.ledger)
    versions = ChangeSetService(get_store=lambda: store, ledger=storage.ledger, policy=policy)
    store.set_gate(versions.gate_direct_write)
    return AdapterRegistry(
        store=store,
        retrieval=LakeRetriever(store, policy),
        policy=policy,
        ledger=storage.ledger,
        versions=versions,
        curation=storage.suggestions,
        proposals=storage.proposals,
        usage=Usage(storage.usage, org=org, topics_in=_topics_in(org)),
    )


@dataclass
class AppRuntimeContext:
    """Lifecycle-managed runtime container owned by FastAPI lifespan or stdio MCP."""

    repo_root: Path
    runtime_dir: Path
    registry: AdapterRegistry
    auth: AuthService
    events: EventBus
    mcp_runtime: LakeRuntime
    agents: AgentService
    wiki: Any = None
    seed_fixtures: bool = True
    org: OrgDirectory | None = None
    _initialized: bool = False
    _temp_dir: tempfile.TemporaryDirectory[str] | None = None

    async def initialize(self) -> None:
        if self._initialized:
            return
        try:
            await self._start()
        except BaseException:
            await self.close()  # let go of the database, so a corrected start is not refused
            raise
        self._initialized = True

    async def _start(self) -> None:
        await self.registry.store.initialize()
        if self.seed_fixtures:
            if await self.registry.store.is_empty():
                from context_demo import seed_store_from_fixtures

                await seed_store_from_fixtures(self.registry.store, repo_root=self.repo_root)
            else:
                logger.info("skipping demo seed: database not empty")
        if self.org is not None:
            await self._upsert_unit_entities()
            await self._add_page_kinds(self.org.page_kinds)
            await self._sync_hierarchies(self.org.hierarchies)
            await self._end_outsider_viewing_of_members()
        await self._end_viewing_of_retired_topics()

    async def _add_page_kinds(self, kinds: PageKinds) -> None:
        store = self.registry.store
        for k in kinds.add:
            index = await store.vocabulary_index()
            if not index.is_known("entity_type", k.under):
                raise HierarchyError([f"page_kinds: '{k.id}' sits under '{k.under}', which is not a kind of page"])
            old = index.get("entity_type", k.id)
            values = {"label": k.label, "description": k.description, "parent_key": k.under, "status": "active"}
            term = old.model_copy(update=values) if old else VocabTerm(vocab="entity_type", key=k.id, created_by="organisation-file", **values)
            validate_term_change(term, index)
            if term != old:
                await store.upsert_vocab_term(term)

    async def _sync_hierarchies(self, hierarchies: Hierarchies | None) -> None:
        """Make the topics match the organisation file. Stops start-up when that would hide pages in use."""
        store = self.registry.store
        self.registry.versions.topics_from_file = hierarchies is not None
        topics, filed = await store.topics_in_use()
        if hierarchies is None:
            for t in released(topics):
                await store.upsert_topic(t)
            return
        for warning in hierarchies.warnings:
            logger.warning("Organisation file: %s", warning)
        viewed = {r["target_id"] for r in await store.list_viewer_assignments() if r["target_type"] == "topic"}
        plan = hierarchies.plan(topics, filed=filed, viewed=viewed, owner_group=FIRM_STEWARD_GROUP)
        if plan.problems:
            raise HierarchyError(plan.problems)
        for t in plan.save:
            await store.upsert_topic(t)
        for old, new in plan.renamed:
            await store.move_viewer_assignments(old, new)
        for old in plan.ended:
            logger.warning("Organisation file: '%s' is now part of another topic, so access people were given to it has ended", old)
        await end_topic_viewing(store, set(plan.ended), ended_by="system:topic-merged")
        for change in plan.changes:
            logger.info("Topics: %s", change)

    async def _end_viewing_of_retired_topics(self) -> None:
        """End what was shared through a topic that is no longer used, so bringing it back does not share it again."""
        store = self.registry.store
        retired = {t.topic_id for t in await store.all_topics() if t.status == "archived"}
        await end_topic_viewing(store, retired, ended_by="system:topic-retired")

    async def _end_outsider_viewing_of_members(self) -> None:
        """End what someone was given as an outsider once they are in the organisation file.

        Otherwise it would come back to life when they leave the firm and are taken out of the file again.
        """
        store = self.registry.store
        for row in await store.list_viewer_assignments():
            if not row["as_member"] and self.org.listed_email(row["person"]) is not None:  # type: ignore[union-attr]
                await store.end_viewer_assignment(row["assignment_id"], ended_by="system:now-in-organisation-file")

    async def _upsert_unit_entities(self) -> None:
        """Mirror org units as entities (idempotent: existing ones are left alone)."""
        store = self.registry.store
        for d in self.org.unit_entities():  # type: ignore[union-attr]
            key = d["canonical_key"]
            if await store.get_entity_raw(key) is not None:
                continue
            await store.upsert_entity(Entity(entity_id="ent-" + key.replace(":", "-"), **d))

    async def close(self) -> None:
        self.events.clear()
        if self._initialized:
            await self.registry.usage.close()
        await self.registry.close_all()
        self.registry.ledger.close()
        if self._temp_dir is not None:
            try:
                self._temp_dir.cleanup()
            except Exception:
                pass
            self._temp_dir = None
        self._initialized = False


async def create_runtime_context(
    *,
    repo_root: Path | str | None = None,
    db_path: Path | str | None = None,
    runtime_dir: Path | str | None = None,
    fixtures_dir: Path | str | None = None,
    auth_mode: ApiAuthMode | None = None,
    default_user_id: str | None = "user:fund-steward",
    default_actor_mode: ActorMode = "obo",
    default_channel_mode: ChannelMode = "direct",
    seed_fixtures: bool = True,
    ephemeral: bool = False,
    portal_app: str | None = None,
    portal_prefix: str | None = None,
    sign_in_module: str | None = None,
    storage_module: str | None = None,
    org_config: Path | str | None = None,
    org: OrgDirectory | None = None,
) -> AppRuntimeContext:
    """Build and initialize a complete AppRuntimeContext for FastAPI or stdio FastMCP."""
    ctx = build_runtime_context_sync(
        repo_root=repo_root,
        db_path=db_path,
        runtime_dir=runtime_dir,
        fixtures_dir=fixtures_dir,
        auth_mode=auth_mode,
        default_user_id=default_user_id,
        default_actor_mode=default_actor_mode,
        default_channel_mode=default_channel_mode,
        seed_fixtures=seed_fixtures,
        ephemeral=ephemeral,
        portal_app=portal_app,
        portal_prefix=portal_prefix,
        sign_in_module=sign_in_module,
        storage_module=storage_module,
        org_config=org_config,
        org=org,
    )
    await ctx.initialize()
    return ctx


def build_runtime_context_sync(
    *,
    repo_root: Path | str | None = None,
    db_path: Path | str | None = None,
    runtime_dir: Path | str | None = None,
    fixtures_dir: Path | str | None = None,
    auth_mode: ApiAuthMode | None = None,
    default_user_id: str | None = "user:fund-steward",
    default_actor_mode: ActorMode = "obo",
    default_channel_mode: ChannelMode = "direct",
    seed_fixtures: bool = True,
    ephemeral: bool = False,
    portal_app: str | None = None,
    portal_prefix: str | None = None,
    sign_in_module: str | None = None,
    storage_module: str | None = None,
    org_config: Path | str | None = None,
    org: OrgDirectory | None = None,
) -> AppRuntimeContext:
    """Synchronously construct AppRuntimeContext (initialized inside FastAPI lifespan)."""
    root = Path(repo_root).resolve() if repo_root else DEFAULT_REPO_ROOT
    temp_dir_obj: tempfile.TemporaryDirectory[str] | None = None

    if runtime_dir is not None:
        rdir = Path(runtime_dir).resolve()
        rdir.mkdir(parents=True, exist_ok=True)
    elif ephemeral:
        temp_dir_obj = tempfile.TemporaryDirectory(prefix="context-lake-")
        rdir = Path(temp_dir_obj.name)
    else:
        rdir = root / "data" / "runtime"
        rdir.mkdir(parents=True, exist_ok=True)

    policy = PolicyEngine()
    events = EventBus()
    storage = (
        load_storage(storage_module, policy=policy, repo_root=root)
        if storage_module
        else open_sqlite(db_path, policy=policy, repo_root=root)
    )

    fdir = Path(fixtures_dir).resolve() if fixtures_dir else (root / "fixtures")
    principals_path = fdir / "principals.json"
    directory = PrincipalDirectory(principals_path if principals_path.is_file() else None)

    if org is None and org_config:
        org = OrgDirectory.load(org_config)
    registry = build_registry(storage, policy, org)

    auth = AuthService(
        directory=directory,
        auth_mode=auth_mode,
        portal_app=portal_app,
        portal_prefix=portal_prefix,
        sign_in_module=sign_in_module,
        org=org,
        default_user_id=default_user_id,
        default_actor_mode=default_actor_mode,
        default_channel_mode=default_channel_mode,
    )

    default_principal = None
    if auth.default_user_id and os.environ.get("ENVIRONMENT", "").lower() != "production":
        try:
            default_principal = directory.resolve_mock_principal(
                auth.default_user_id,
                actor_mode=default_actor_mode,
                channel_mode=default_channel_mode,
            )
        except Exception:
            default_principal = None

    async def _resolve_for_mcp(headers: Any) -> Any:
        return await auth.resolve_principal(headers, store=registry.store, surface="token")

    wiki = WikiService(
        get_store=lambda: registry.store,
        get_retrieval=lambda: registry.retrieval,
    )

    mcp_runtime = LakeRuntime(
        get_store=lambda: registry.store,
        get_retrieval=lambda: registry.retrieval,
        get_policy=lambda: registry.policy,
        get_graph=lambda: registry.graph,
        principal_resolver=_resolve_for_mcp,
        default_principal=default_principal,
        extra={
            "wiki": wiki,
            "versions": lambda: registry.versions,
            "org": org,
            "curation": lambda: registry.curation,
            "proposals": lambda: registry.proposals,
            "directory": directory,
            "usage": registry.usage,
        },
    )

    registry.versions.get_org = lambda: mcp_runtime.extra["org"]

    return AppRuntimeContext(
        repo_root=root,
        runtime_dir=rdir,
        registry=registry,
        auth=auth,
        events=events,
        mcp_runtime=mcp_runtime,
        agents=AgentService(mcp_runtime, storage.agents),
        wiki=wiki,
        seed_fixtures=seed_fixtures,
        org=org,
        _temp_dir=temp_dir_obj,
    )
