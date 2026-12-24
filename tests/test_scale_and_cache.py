"""Regression tests for the performance work: no silent truncation at scale, and the SQLite
scan cache never serves data older than the last write (in-process or from another connection)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from conftest import REPO_ROOT, build_principal_from_fixture

def _scaled_bundle(extra: int) -> dict:
    """The fixture bundle plus ``extra`` filler entities (enough to cross the old 2,000-row cap)."""
    from context_demo import load_fixture_bundle

    bundle = load_fixture_bundle(REPO_ROOT)
    template = bundle["entities"][0]
    bundle["entities"] = list(bundle["entities"]) + [
        template.model_copy(
            update={
                "entity_id": f"{template.entity_id}~s{i}",
                "canonical_key": f"{template.canonical_key}~s{i}",
                "display_name": f"{template.display_name} {i}",
            }
        )
        for i in range(1, extra + 1)
    ]
    return bundle


@pytest.fixture
async def sqlite_store(tmp_path: Path):
    from context_storage.sqlite_store import SqliteBitemporalStore

    store = SqliteBitemporalStore(tmp_path / "scale.sqlite3", repo_root=REPO_ROOT)
    await store.initialize()
    try:
        yield store
    finally:
        await store.close()


async def test_no_truncation_above_2000_entities(sqlite_store) -> None:
    from context_query.retrieval import LakeRetriever
    from context_core.graph import GraphProjectionService

    bundle = _scaled_bundle(2100)
    assert len(bundle["entities"]) > 2000
    await sqlite_store.import_state(bundle, reset_epochs=True)
    steward = build_principal_from_fixture("user:fund-steward")

    all_visible = await sqlite_store.list_entities(principal=steward, limit=None)
    assert len(all_visible) > 2000

    # The fixture vehicle sorts after the 2,000th canonical key; it used to vanish from search/graph
    retr = LakeRetriever(sqlite_store)
    hits = await retr.search("veh:alpha-credit-offshore-lp", principal=steward, limit=5)
    assert any(h.canonical_key == "veh:alpha-credit-offshore-lp" for h in hits)
    neigh = await retr.neighbours("veh:alpha-credit-offshore-lp", depth=1, direction="both", principal=steward)
    assert neigh.nodes

    graph = await GraphProjectionService(sqlite_store).project_graph(principal=steward)
    assert len(graph.nodes) == len(all_visible)


async def test_scan_cache_sees_in_process_writes(sqlite_store) -> None:
    from context_demo import load_fixture_bundle

    await sqlite_store.import_state(load_fixture_bundle(REPO_ROOT), reset_epochs=True)
    steward = build_principal_from_fixture("user:fund-steward")

    before = {e.canonical_key: e for e in await sqlite_store.list_entities(principal=steward, limit=None)}
    target = before["veh:alpha-credit-offshore-lp"]
    await sqlite_store.upsert_entity(target.model_copy(update={"display_name": "Renamed In Process"}))
    after = {e.entity_id: e for e in await sqlite_store.list_entities(principal=steward, limit=None)}
    assert after[target.entity_id].display_name == "Renamed In Process"

    # Mutating a returned object must not leak into later reads (cache hands out copies)
    after[target.entity_id].display_name = "MUTATED"
    again = {e.entity_id: e for e in await sqlite_store.list_entities(principal=steward, limit=None)}
    assert again[target.entity_id].display_name == "Renamed In Process"


async def test_scan_cache_sees_writes_from_other_connections(sqlite_store, tmp_path: Path) -> None:
    from context_demo import load_fixture_bundle

    await sqlite_store.import_state(load_fixture_bundle(REPO_ROOT), reset_epochs=True)
    steward = build_principal_from_fixture("user:fund-steward")
    claims = await sqlite_store.query_claims(principal=steward)  # warms the cache
    some = claims[0]

    raw = sqlite3.connect(tmp_path / "scale.sqlite3")
    try:
        raw.execute("UPDATE claims SET object_value = ? WHERE claim_id = ?", ("changed-elsewhere", some.claim_id))
        raw.execute("UPDATE entities SET display_name = ? WHERE entity_id = ?", ("Changed Elsewhere", some.subject_id))
        raw.commit()
    finally:
        raw.close()

    claims2 = {c.claim_id: c for c in await sqlite_store.query_claims(principal=steward)}
    assert claims2[some.claim_id].object_value == "changed-elsewhere"
    ents = {e.entity_id: e for e in await sqlite_store.list_entities(principal=steward, limit=None)}
    assert ents[some.subject_id].display_name == "Changed Elsewhere"


async def test_revocation_applies_immediately_with_warm_cache(sqlite_store) -> None:
    from context_demo import load_fixture_bundle

    await sqlite_store.import_state(load_fixture_bundle(REPO_ROOT), reset_epochs=True)
    analyst = build_principal_from_fixture("user:public-analyst")
    assert await sqlite_store.list_entities(principal=analyst, limit=None)
    assert await sqlite_store.query_claims(principal=analyst)
    await sqlite_store.revoke_principal(analyst.user_id, reason="test", actor="system:test")
    assert await sqlite_store.list_entities(principal=analyst, limit=None) == []
    assert await sqlite_store.query_claims(principal=analyst) == []


def test_clone_model_is_deep() -> None:
    from context_core.models import clone_model
    from context_demo import load_fixture_bundle

    bundle = load_fixture_bundle(REPO_ROOT)
    for key in ("entities", "claims", "conflict_sets", "topics", "knowledge_items", "memories", "watchlists"):
        for obj in bundle[key]:
            copy = clone_model(obj)
            assert copy == obj
            assert copy.model_dump() == obj.model_copy(deep=True).model_dump()
    claim = bundle["claims"][0]
    copy = clone_model(claim)
    copy.provenance.evidence_uri = "mutated://x"
    copy.acl.read_acl_groups.append("mutated-group")
    assert claim.provenance.evidence_uri != "mutated://x"
    assert "mutated-group" not in claim.acl.read_acl_groups
    for key in ("conflict_sets", "watchlists"):
        for obj in bundle[key]:
            assert clone_model(obj).model_dump(exclude_unset=True) == obj.model_dump(exclude_unset=True)


async def test_import_repeated_conflict_set_keeps_last_members(sqlite_store) -> None:
    from context_demo import load_fixture_bundle

    bundle = load_fixture_bundle(REPO_ROOT)
    cs = next(c for c in bundle["conflict_sets"] if len(c.claim_ids) > 1)
    bundle["conflict_sets"].append(cs.model_copy(update={"claim_ids": cs.claim_ids[-1:]}))
    await sqlite_store.import_state(bundle, reset_epochs=True)
    exported = await sqlite_store.export_state()
    got = next(c for c in exported["conflict_sets"] if c.conflict_set_id == cs.conflict_set_id)
    assert got.claim_ids == cs.claim_ids[-1:]


async def test_the_scan_cache_is_kept_only_while_other_tables_are_written(sqlite_store) -> None:
    """A receipt being written changes nothing here. A change to the pages does, from before it is saved."""
    from context_demo import load_fixture_bundle
    from sqlalchemy import text

    await sqlite_store.import_state(load_fixture_bundle(REPO_ROOT), reset_epochs=True)
    steward = build_principal_from_fixture("user:fund-steward")
    page = (await sqlite_store.list_entities(principal=steward, limit=None))[0]
    warm = sqlite_store._scan_cache["entities"]

    async with sqlite_store._write_lock, sqlite_store._engine.begin() as conn:
        await conn.execute(text("UPDATE api_tokens SET name = 'x'"))
        assert await sqlite_store.list_entities(principal=steward, limit=None)
        assert sqlite_store._scan_cache["entities"] is warm

    async with sqlite_store._write_lock, sqlite_store._engine.begin() as conn:
        await conn.execute(text("UPDATE entities SET display_name = 'Saved' WHERE entity_id = :i"), {"i": page.entity_id})
        unsaved = await sqlite_store.list_entities(principal=steward, limit=None)  # the old text, and not kept
        assert unsaved[0].display_name == page.display_name
        assert sqlite_store._scan_cache["entities"] is warm
    assert (await sqlite_store.list_entities(principal=steward, limit=None))[0].display_name == "Saved"


async def test_counting_reads_check_access_and_leave_the_shared_records_alone(sqlite_store) -> None:
    from context_demo import load_fixture_bundle

    await sqlite_store.import_state(load_fixture_bundle(REPO_ROOT), reset_epochs=True)
    for who in ("user:fund-steward", "user:public-analyst"):
        caller = build_principal_from_fixture(who)
        assert [c.claim_id for c in await sqlite_store.visible_claims(principal=caller)] == [
            c.claim_id for c in await sqlite_store.query_claims(principal=caller)
        ]
        assert await sqlite_store.list_entities(principal=caller, limit=None, shared=True) == await sqlite_store.list_entities(
            principal=caller, limit=None
        )
    for name, fresh in (("claims", sqlite_store._row_to_claim), ("entities", sqlite_store._row_to_entity)):
        assert all(kept == fresh(row) for row, kept in sqlite_store._converted[name].values())


async def test_writers_do_not_wait_for_readers(sqlite_store, tmp_path: Path) -> None:
    reader = sqlite3.connect(tmp_path / "scale.sqlite3", isolation_level=None)
    try:
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM entities").fetchone()  # a read that is still open
        await sqlite_store.revoke_principal("someone", reason="test", actor="system:test")
        assert await sqlite_store.is_principal_revoked("someone")
    finally:
        reader.close()


async def test_reading_the_graph_leaves_the_garbage_collector_as_it_was(sqlite_store) -> None:
    import gc

    from context_core.exceptions import NotFoundError
    from context_core.graph import GraphProjectionService
    from context_demo import load_fixture_bundle

    await sqlite_store.import_state(load_fixture_bundle(REPO_ROOT), reset_epochs=True)
    service = GraphProjectionService(sqlite_store)
    steward = build_principal_from_fixture("user:fund-steward")
    await service.project_graph(principal=steward)
    assert gc.isenabled()
    with pytest.raises(NotFoundError):
        await service.project_graph(principal=steward, focus_id="no-such-page")
    assert gc.isenabled()
