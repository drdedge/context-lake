"""Additive migrations: an old-shape DB gains new columns without data loss; initialize is idempotent."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from conftest import REPO_ROOT
from context_storage.sqlite_store import SqliteBitemporalStore
from context_storage.store_schema import SCHEMA_VERSION
from context_core.models import Claim
from context_demo import seed_store_from_fixtures


def _make_old_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute(
        """CREATE TABLE personal_memories (
        memory_id VARCHAR(128) PRIMARY KEY, user_id VARCHAR(128) NOT NULL, scope_type VARCHAR(32) NOT NULL,
        skill_id VARCHAR(128), "key" VARCHAR(256) NOT NULL, content TEXT NOT NULL, tags_json TEXT NOT NULL,
        linked_entity_ids_json TEXT NOT NULL, linked_topic_ids_json TEXT NOT NULL,
        created_at VARCHAR(64) NOT NULL, updated_at VARCHAR(64) NOT NULL)"""
    )
    con.execute(
        "INSERT INTO personal_memories VALUES ('m1','u1','user',NULL,'k','old body','[]','[]','[]',"
        "'2025-01-01T00:00:00Z','2025-01-01T00:00:00Z')"
    )
    con.commit()
    con.close()


def _cols(path: Path) -> set[str]:
    con = sqlite3.connect(path)
    try:
        return {r[1] for r in con.execute("PRAGMA table_info(personal_memories)")}
    finally:
        con.close()


async def test_old_personal_memories_gains_meta_json(tmp_path: Path) -> None:
    db = tmp_path / "old.sqlite3"
    _make_old_db(db)
    assert "meta_json" not in _cols(db)

    for _ in range(2):  # second pass proves idempotence
        store = SqliteBitemporalStore(db, repo_root=REPO_ROOT)
        await store.initialize()
        await store.close()

    assert "meta_json" in _cols(db)
    con = sqlite3.connect(db)
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert con.execute("SELECT content, meta_json FROM personal_memories WHERE memory_id='m1'").fetchone() == (
            "old body",
            "{}",
        )
        assert con.execute("SELECT name FROM sqlite_master WHERE name='api_tokens'").fetchone()
    finally:
        con.close()

    # the migrated row reads back with defaults for the new fields
    store = SqliteBitemporalStore(db, repo_root=REPO_ROOT)
    await store.initialize()
    try:
        (m,) = (await store.export_state())["memories"]
        assert (m.memory_type, m.description, m.origin, m.external_key) == ("note", "", "lake-ui", None)
    finally:
        await store.close()


async def test_old_db_gains_curation_suggestions_table(tmp_path: Path) -> None:
    """Schema 3 adds curation_suggestions to an existing database without touching its rows."""
    db = tmp_path / "old2.sqlite3"
    _make_old_db(db)
    con = sqlite3.connect(db)
    con.execute("PRAGMA user_version = 2")
    con.commit()
    con.close()

    store = SqliteBitemporalStore(db, repo_root=REPO_ROOT)
    await store.initialize()
    await store.close()

    con = sqlite3.connect(db)
    try:
        assert SCHEMA_VERSION >= 3
        assert con.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        cols = {r[1] for r in con.execute("PRAGMA table_info(curation_suggestions)")}
        assert {"suggestion_id", "kind", "fingerprint", "target_type", "target_id", "payload_json", "status", "snooze_until"} <= cols
        assert con.execute("SELECT content FROM personal_memories WHERE memory_id='m1'").fetchone() == ("old body",)
    finally:
        con.close()

    # dismissed fingerprints survive a restart
    from context_storage.curation_store import CurationStore

    store = SqliteBitemporalStore(db, repo_root=REPO_ROOT)
    await store.initialize()
    try:
        cur = CurationStore(store)
        s = {"id": "sug-test", "kind": "promote_feedback", "fingerprint": "f" * 64, "target_type": "user", "target_id": "u1", "payload": {"summary": "x"}}
        await cur.sync_derived([s])
        await cur.set_status("sug-test", "dismissed")
    finally:
        await store.close()
    store = SqliteBitemporalStore(db, repo_root=REPO_ROOT)
    await store.initialize()
    try:
        cur = CurationStore(store)
        await cur.sync_derived([s])
        assert (await cur.get("sug-test"))["status"] == "dismissed"
        await cur.sync_derived([])
        assert (await cur.get("sug-test"))["status"] == "dismissed"  # never pruned
    finally:
        await store.close()


async def test_older_convention_statuses_become_convention(tmp_path: Path) -> None:
    """Schema 4 renames project_convention and skill_convention; old history payloads still load."""
    db = tmp_path / "old3.sqlite3"
    store = SqliteBitemporalStore(db, repo_root=REPO_ROOT)
    await store.initialize()
    await seed_store_from_fixtures(store, repo_root=REPO_ROOT)
    await store.close()

    claim_id = "clm-dir-project-audit-rounding"
    con = sqlite3.connect(db)
    con.execute("UPDATE claims SET epistemic_status='project_convention' WHERE claim_id=?", (claim_id,))
    facts_before = con.execute("SELECT count(*) FROM claims WHERE epistemic_status='approved_fact'").fetchone()
    con.execute("PRAGMA user_version = 3")
    con.commit()
    con.close()

    store = SqliteBitemporalStore(db, repo_root=REPO_ROOT)
    await store.initialize()
    claims = {c.claim_id: c for c in (await store.export_state())["claims"]}
    await store.close()
    assert claims[claim_id].epistemic_status == "convention"

    con = sqlite3.connect(db)
    try:
        left = con.execute("SELECT count(*) FROM claims WHERE epistemic_status IN ('project_convention','skill_convention')")
        assert left.fetchone() == (0,)
        assert con.execute("SELECT count(*) FROM claims WHERE epistemic_status='approved_fact'").fetchone() == facts_before
    finally:
        con.close()

    old_payload = claims[claim_id].model_dump(mode="json") | {"epistemic_status": "skill_convention"}
    assert Claim.model_validate(old_payload).epistemic_status == "convention"


async def test_old_db_gains_usage_tables(tmp_path: Path) -> None:
    """Schemas 8 and 9 add the usage totals to an existing database without touching its rows."""
    db = tmp_path / "old8.sqlite3"
    _make_old_db(db)
    con = sqlite3.connect(db)
    con.execute("PRAGMA user_version = 7")
    con.commit()
    con.close()

    store = SqliteBitemporalStore(db, repo_root=REPO_ROOT)
    await store.initialize()
    await store.close()

    con = sqlite3.connect(db)
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION >= 8
        assert con.execute("SELECT COUNT(*) FROM usage_pages").fetchone() == con.execute("SELECT COUNT(*) FROM usage_searches").fetchone() == (0,)
        assert con.execute("SELECT COUNT(*) FROM usage_topics").fetchone() == (0,)
        assert con.execute("SELECT content FROM personal_memories WHERE memory_id='m1'").fetchone() == ("old body",)
    finally:
        con.close()


async def test_old_db_gains_hosted_agent_tables(tmp_path: Path) -> None:
    """Schema 10 adds the keys, findings and log of hosted agents to an existing database without touching its rows."""
    db = tmp_path / "old10.sqlite3"
    _make_old_db(db)
    con = sqlite3.connect(db)
    con.execute("PRAGMA user_version = 9")
    con.commit()
    con.close()

    store = SqliteBitemporalStore(db, repo_root=REPO_ROOT)
    await store.initialize()
    await store.close()

    con = sqlite3.connect(db)
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION >= 10
        for table in ("agent_keys", "agent_findings", "agent_log"):
            assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
        assert con.execute("SELECT content FROM personal_memories WHERE memory_id='m1'").fetchone() == ("old body",)
    finally:
        con.close()
