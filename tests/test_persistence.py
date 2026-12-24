"""A file-backed store survives dispose/re-open, and is_empty reflects entities/claims."""

from __future__ import annotations

from pathlib import Path

from conftest import REPO_ROOT, build_principal_from_fixture
from context_storage.sqlite_store import SqliteBitemporalStore
from context_core.models import MemoryUpsertInput
from context_demo import load_fixture_bundle


async def test_data_survives_reopen(tmp_path: Path) -> None:
    db = tmp_path / "lake.sqlite3"
    bundle = load_fixture_bundle(REPO_ROOT)
    steward = build_principal_from_fixture("user:fund-steward")

    store = SqliteBitemporalStore(db, repo_root=REPO_ROOT)
    await store.initialize()
    assert await store.is_empty() is True
    await store.import_state(bundle, reset_epochs=True)
    assert await store.is_empty() is False
    mem = await store.upsert_memory(
        MemoryUpsertInput(
            key="",
            external_key="proj/feedback-x",
            content="Prefer tables.",
            memory_type="feedback",
            description="formatting preference",
            origin="claude-code",
        ),
        principal=steward,
    )
    assert mem.key == "proj/feedback-x"
    n_claims = len((await store.export_state())["claims"])
    await store.close()

    store2 = SqliteBitemporalStore(db, repo_root=REPO_ROOT)
    await store2.initialize()
    try:
        assert await store2.is_empty() is False
        assert len((await store2.export_state())["claims"]) == n_claims > 0
        got = await store2.get_memory(mem.memory_id, principal=steward)
        assert got is not None
        assert (got.memory_type, got.description, got.origin, got.external_key) == (
            "feedback",
            "formatting preference",
            "claude-code",
            "proj/feedback-x",
        )
        # upsert keyed by (user, scope, key) stays idempotent when only external_key is supplied
        again = await store2.upsert_memory(
            MemoryUpsertInput(key="", external_key="proj/feedback-x", content="v2"), principal=steward
        )
        assert again.memory_id == mem.memory_id
        assert [m.key for m in await store2.list_memories(principal=steward)].count("proj/feedback-x") == 1
    finally:
        await store2.close()


async def test_meta_json_export_import_roundtrip(tmp_path: Path) -> None:
    steward = build_principal_from_fixture("user:fund-steward")
    a = SqliteBitemporalStore(tmp_path / "a.sqlite3", repo_root=REPO_ROOT)
    b = SqliteBitemporalStore(tmp_path / "b.sqlite3", repo_root=REPO_ROOT)
    try:
        await a.initialize()
        await a.upsert_memory(
            MemoryUpsertInput(
                key="k1", content="c", memory_type="reference", description="d", origin="mcp", external_key="e/k1"
            ),
            principal=steward,
        )
        await b.import_state(await a.export_state(), reset_epochs=True)
        m = next(x for x in await b.list_memories(principal=steward) if x.key == "k1")
        assert (m.memory_type, m.description, m.origin, m.external_key) == ("reference", "d", "mcp", "e/k1")
    finally:
        await a.close()
        await b.close()
