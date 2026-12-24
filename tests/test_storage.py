"""Storage and querying are separate (ADR-015): the boundary, choosing a database, and moving between two."""

from __future__ import annotations

import ast
import shutil
import sqlite3
import traceback
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import REPO_ROOT, build_principal_from_fixture, mock_headers

from context_api.bootstrap import build_registry, load_storage
from context_api.settings import Settings, SettingsError
from context_core.exceptions import ContextLakeError
from context_core.models import MemoryUpsertInput
from context_core.policy import PolicyEngine
from context_core.ports import Storage
from context_core.versioned_store import VersionedStore
from context_demo import seed_store_from_fixtures
from context_storage import move as mover
from context_storage.sqlite_store import SqliteBitemporalStore, open_sqlite

analyst = build_principal_from_fixture("user:public-analyst")
deal = build_principal_from_fixture("user:private-deal-team")
pm = build_principal_from_fixture("user:pm-credit")


# ---------------------------------------------------------------------------
# The boundary
# ---------------------------------------------------------------------------


def _imports(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module.split(".")[0])
    return found


def test_only_start_up_knows_which_database_is_used() -> None:
    allowed = {"packages/api/context_api/bootstrap.py"}
    for path in (REPO_ROOT / "packages").rglob("*.py"):
        name = path.relative_to(REPO_ROOT).as_posix()
        if name.startswith("packages/storage/"):
            assert not _imports(path) & {"context_query", "context_api", "context_mcp"}, name
            continue
        used = _imports(path)
        assert name in allowed or "context_storage" not in used, name
        assert not used & {"sqlite3", "sqlalchemy", "aiosqlite"}, name
        assert "._engine" not in path.read_text(encoding="utf-8"), name
        if name.startswith("packages/query/"):
            assert not used & {"context_api", "context_mcp"}, name


def test_an_incomplete_module_is_refused_at_start_up() -> None:
    with pytest.raises(TypeError, match=r"store\.readable_acl_sets"):
        Storage(store=SimpleNamespace(), ledger=SimpleNamespace(), suggestions=SimpleNamespace())  # type: ignore[arg-type]


def test_code_cannot_reach_past_the_port() -> None:
    storage = open_sqlite()
    store = VersionedStore(storage.store, storage.ledger)
    assert store.get_entity_raw
    with pytest.raises(AttributeError, match="StorePort"):
        store._engine  # noqa: B018


# ---------------------------------------------------------------------------
# Choosing a database
# ---------------------------------------------------------------------------


def _load(spec: str, env: dict[str, str]) -> Storage:
    return load_storage(spec, policy=PolicyEngine(), repo_root=REPO_ROOT, env=env)


def test_the_setting_names_a_module(tmp_path: Path) -> None:
    db = tmp_path / "lake.sqlite3"
    assert isinstance(_load(mover.SQLITE, {"CONTEXT_LAKE_DB": str(db)}).store, SqliteBitemporalStore)
    assert Settings.from_env({"ECL_STORAGE": mover.SQLITE}).storage_module == mover.SQLITE
    for spec in ("no_such_module:create", "context_storage.sqlite_store:no_such_function"):
        with pytest.raises(RuntimeError, match="Cannot load the storage module"):
            _load(spec, {})
    with pytest.raises(RuntimeError, match="must return"):
        _load("builtins:dict", {})


def test_production_still_refuses_a_database_in_memory() -> None:
    prod = {"ENVIRONMENT": "production", "AUTH_MODE": "portal", "ECL_PORTAL_APP": "ecl", "ECL_PORTAL_HEADER_PREFIX": "X-Portal-", "ECL_ORG_CONFIG": "/app/org.yaml"}
    with pytest.raises(SettingsError, match="CONTEXT_LAKE_DB"):
        Settings.from_env(prod)
    for db in ("", ":memory:"):
        with pytest.raises(RuntimeError, match="must name a file"):
            _load(mover.SQLITE, prod | {"CONTEXT_LAKE_DB": db})
    with pytest.raises(RuntimeError, match="ECL_POSTGRES_URL"):
        _load("context_storage.postgres_store:create", prod)


# ---------------------------------------------------------------------------
# Moving
# ---------------------------------------------------------------------------


async def _filled(path: Path) -> tuple[Storage, str]:
    """A demo lake with one of each kind of private record on top. Returns it and an access token."""
    storage = open_sqlite(path, repo_root=REPO_ROOT)
    store = build_registry(storage, storage.store.policy).store
    await store.initialize()
    await seed_store_from_fixtures(store, repo_root=REPO_ROOT)
    await store.upsert_memory(MemoryUpsertInput(key="quoll", content="Quoll note, naïve “quotes” and\nlines"), principal=pm)
    _, token = await store.create_api_token(pm.user_id, "laptop")
    await store.revoke_principal("user:left-the-firm", reason="left", actor="test")
    await store.add_viewer_assignment(
        person="guest@example.com", as_member=False, target_type="topic", target_id="topic:financial", assigned_by="user:fund-steward")
    await storage.suggestions.add_notification(fingerprint="f-1", target_id="team-a1", payload={"text": "merged"})
    return storage, token


async def _close(*opened: Storage) -> None:
    for storage in opened:
        await storage.store.close()
        storage.ledger.close()


async def _check_same_lake(old: Storage, new: Storage, token: str) -> None:
    keys = {}
    for who in (analyst, deal, pm):
        before, after = [
            {e.canonical_key for e in await s.store.list_entities(principal=who, limit=None)} for s in (old, new)
        ]
        assert before == after and before
        keys[who.user_id] = after
        claims = [{c.claim_id: c for c in await s.store.query_claims(principal=who)} for s in (old, new)]
        assert claims[0] == claims[1]
    assert "proj:project-cobalt-lme" in keys[deal.user_id] - keys[analyst.user_id]
    assert [m.key for m in await new.store.list_memories(principal=pm)] == [m.key for m in await old.store.list_memories(principal=pm)]
    assert not [m for m in await new.store.list_memories(principal=analyst) if m.key == "quoll"]
    assert await new.store.verify_api_token(token) == pm.user_id
    assert await new.store.is_principal_revoked("user:left-the-firm")
    assert len(await new.store.list_viewer_assignments()) == 1
    assert await new.suggestions.list_for_targets([("unit", "team-a1")])
    record = next(iter(old.ledger.latest_hashes("entity")))
    assert new.ledger.list_versions("entity", record) == old.ledger.list_versions("entity", record)
    # History goes on from where it was
    version = old.ledger.latest_version("entity", record)
    assert version is not None and new.ledger.append_version(version).version_no == version.version_no + 1


async def test_a_lake_moves_whole(tmp_path: Path) -> None:
    old, token = await _filled(tmp_path / "old.sqlite3")
    new = open_sqlite(tmp_path / "new.sqlite3")
    counts = await mover.move(old.transfer, new.transfer)
    assert counts["claims"] and counts["personal_memories"] and counts["vc_record_versions"] and counts["api_tokens"]
    await _check_same_lake(old, new, token)
    with pytest.raises(mover.MoveError, match="not empty"):
        await mover.move(old.transfer, new.transfer)
    await _close(old, new)


async def test_a_failed_move_leaves_nothing_behind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old, _ = await _filled(tmp_path / "old.sqlite3")
    new = open_sqlite(tmp_path / "new.sqlite3")
    arrived = new.transfer.read

    async def damaged(table: str) -> Any:
        async for rows in arrived(table):
            yield [r | {"slug": "x"} for r in rows] if table == "topics" else rows

    async def broken(table: str) -> Any:
        raise OSError("Quoll note")
        yield

    for read, reason in ((damaged, "topics did not arrive"), (broken, "OSError")):
        monkeypatch.setattr(new.transfer, "read", read)
        with pytest.raises(mover.MoveError, match=reason) as failure:
            await mover.move(old.transfer, new.transfer)
        assert "Quoll" not in str(failure.value)
        assert await new.transfer.used_tables() == []
    await _close(old, new)


async def test_nobody_can_write_to_a_lake_being_moved(tmp_path: Path) -> None:
    old, _ = await _filled(tmp_path / "old.sqlite3")
    new = open_sqlite(tmp_path / "new.sqlite3")
    tried = []

    def edit_meanwhile(_line: str) -> None:
        for name in ("old.sqlite3", "old.sqlite3.versions.sqlite3"):
            with closing(sqlite3.connect(tmp_path / name, timeout=0)) as other:
                with pytest.raises(sqlite3.OperationalError, match="locked"):
                    other.execute("CREATE TABLE late (x)")
        tried.append(1)

    await mover.move(old.transfer, new.transfer, say=edit_meanwhile)
    assert tried
    await _close(old, new)


async def test_a_lake_without_its_history_is_not_moved(tmp_path: Path) -> None:
    old, _ = await _filled(tmp_path / "old.sqlite3")
    await _close(old)
    (tmp_path / "old.sqlite3.versions.sqlite3").unlink()
    old, new = open_sqlite(tmp_path / "old.sqlite3"), open_sqlite(tmp_path / "new.sqlite3")
    with pytest.raises(mover.MoveError, match="no history"):
        await mover.move(old.transfer, new.transfer)
    await _close(old, new)


async def test_a_replaced_database_file_is_noticed_by_search(tmp_path: Path) -> None:
    """Even when the first thing to happen after a restore is a write of this lake's own."""
    storage, token = await _filled(tmp_path / "lake.sqlite3")
    before = await storage.store.search_version()
    shutil.copy(tmp_path / "lake.sqlite3", tmp_path / "copy")
    (tmp_path / "copy").replace(tmp_path / "lake.sqlite3")
    assert await storage.store.verify_api_token(token)
    assert await storage.store.search_version() != before
    await _close(storage)


async def test_access_is_worked_out_again_from_each_record(tmp_path: Path) -> None:
    """A wrong access set in the old database is not carried over."""
    from sqlalchemy import text

    old, _ = await _filled(tmp_path / "old.sqlite3")
    async with old.store._engine.begin() as conn:  # type: ignore[attr-defined]
        await conn.execute(text(
            "UPDATE entities SET acl_set_id = (SELECT acl_set_id FROM entities WHERE wall_side = 'public_side' LIMIT 1)"))
    new = open_sqlite(tmp_path / "new.sqlite3")
    await mover.move(old.transfer, new.transfer)
    _, entities_seen = await new.store.readable_acl_sets(analyst)
    full, _ = await new.store.readable_acl_sets(analyst)
    rows, _, _ = await new.store.search_rows()
    hidden = next(r for r in rows if r.canonical_key == "proj:project-cobalt-lme")
    assert full and hidden.acl_set_id not in full | entities_seen
    await _close(old, new)


def test_the_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("CONTEXT_LAKE_DB", str(tmp_path / "typo.sqlite3"))
    assert mover.main(["--to", "context_storage.postgres_store:create"]) == 1
    assert "must name the SQLite file to move from" in capsys.readouterr().err
    assert not (tmp_path / "typo.sqlite3").exists()
    monkeypatch.setenv("CONTEXT_LAKE_DB", "")
    assert mover.main(["--from", "context_storage.postgres_store:create", "--to", mover.SQLITE]) == 1
    assert "must name the SQLite file to move to" in capsys.readouterr().err


async def test_moving_to_postgres_and_back(tmp_path: Path, postgres_url: Any) -> None:
    from context_storage.postgres_store import open_postgres

    old, token = await _filled(tmp_path / "old.sqlite3")
    there = open_postgres(postgres_url())
    back = open_sqlite(tmp_path / "back.sqlite3")
    assert await mover.move(old.transfer, there.transfer) == await mover.move(there.transfer, back.transfer)
    await _check_same_lake(old, there, token)
    await _check_same_lake(old, back, token)
    await _close(old, there, back)


async def test_one_lake_at_a_time_on_postgres(postgres_url: Any) -> None:
    from context_storage.postgres_store import open_postgres

    url = postgres_url()
    first = open_postgres(url)
    await first.store.initialize()
    with pytest.raises(RuntimeError, match="already running"):
        open_postgres(url, wait=0.1)
    await _close(first)
    second = open_postgres(url, wait=0.1)
    await second.store.initialize()
    await _close(second)


async def test_a_lake_that_lost_its_lock_stops_writing(postgres_url: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from context_storage import postgres_store
    from sqlalchemy import create_engine, text

    monkeypatch.setattr(postgres_store, "LOCK_CHECK_SECONDS", 0.0)
    url = postgres_url()
    first = postgres_store.open_postgres(url)
    await first.store.initialize()
    pid = first.store._lock_conn.execute(text("SELECT pg_backend_pid()")).scalar()  # type: ignore[attr-defined]
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text("SELECT pg_terminate_backend(:p, 2000)"), {"p": pid})
    second = postgres_store.open_postgres(url, wait=2.0)
    note = MemoryUpsertInput(key="late", content="Written too late")
    with pytest.raises(ContextLakeError, match="lost its hold"):
        await first.store.upsert_memory(note, principal=pm)
    # It takes over again by itself once the other lake has gone
    await _close(second)
    await first.store.upsert_memory(note, principal=pm)
    await _close(first)
    admin.dispose()


async def test_postgres_refusing_a_note_does_not_print_it(tmp_path: Path, postgres_url: Any) -> None:
    from context_storage.postgres_store import open_postgres

    old, _ = await _filled(tmp_path / "old.sqlite3")
    await old.store.upsert_memory(MemoryUpsertInput(key="nul", content="Bettong secret\0"), principal=pm)
    new = open_postgres(postgres_url())
    with pytest.raises(mover.MoveError, match="refused rows of personal_memories") as failure:
        await mover.move(old.transfer, new.transfer)
    assert "Bettong" not in "".join(traceback.format_exception(failure.value))
    assert await new.transfer.used_tables() == []
    await _close(old, new)


async def test_the_app_says_which_database_it_runs_on(api_app: Any, api_client: Any, request: pytest.FixtureRequest) -> None:
    """With the PostgreSQL URL set, the whole suite must really run there."""
    import os

    store = api_app.state.runtime.registry.store._inner
    assert type(store).__name__ == ("PostgresStore" if os.environ.get("ECL_TEST_POSTGRES_URL") else "SqliteBitemporalStore")
    assert (await api_client.get("/api/v1/wiki/pages/veh:alpha-credit-offshore-lp", headers=mock_headers("user:fund-steward"))).status_code == 200
