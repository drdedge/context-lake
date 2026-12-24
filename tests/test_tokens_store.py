"""Personal access tokens: only sha256(secret) is stored; verify/revoke/expiry/last_used behave."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from conftest import REPO_ROOT
from context_storage.sqlite_store import SqliteBitemporalStore


async def _store(tmp_path: Path) -> SqliteBitemporalStore:
    s = SqliteBitemporalStore(tmp_path / "t.sqlite3", repo_root=REPO_ROOT)
    await s.initialize()
    return s


async def test_create_verify_list_revoke(tmp_path: Path) -> None:
    s = await _store(tmp_path)
    try:
        rec, plain = await s.create_api_token("u1", "laptop")
        assert plain.startswith(f"ecl_{rec['token_id']}_")
        assert rec["expires_at"] is not None and rec["last_used_at"] is None

        assert await s.verify_api_token(plain) == "u1"
        (listed,) = await s.list_api_tokens("u1")
        assert listed["last_used_at"] is not None
        assert "secret_sha256" not in listed and plain.split("_", 2)[2] not in str(listed)
        assert await s.list_api_tokens("u2") == []

        assert await s.verify_api_token(plain[:-1] + ("A" if plain[-1] != "A" else "B")) is None
        assert await s.verify_api_token("ecl_nope_x") is None
        assert await s.verify_api_token("garbage") is None

        assert await s.revoke_api_token("u2", rec["token_id"]) is False  # not the owner
        assert await s.revoke_api_token("u1", rec["token_id"]) is True
        assert await s.revoke_api_token("u1", rec["token_id"]) is False
        assert await s.verify_api_token(plain) is None
        assert (await s.list_api_tokens("u1"))[0]["revoked_at"] is not None
    finally:
        await s.close()


async def test_expired_token_rejected(tmp_path: Path) -> None:
    s = await _store(tmp_path)
    try:
        rec, plain = await s.create_api_token("u1", "short")
        con = sqlite3.connect(tmp_path / "t.sqlite3")
        con.execute("UPDATE api_tokens SET expires_at='2000-01-01T00:00:00Z'")
        con.commit()
        con.close()
        assert await s.verify_api_token(plain) is None
        _, no_expiry = await s.create_api_token("u1", "forever", expires_in_days=None)
        assert await s.verify_api_token(no_expiry) == "u1"
    finally:
        await s.close()


async def test_plaintext_not_stored_and_not_exported(tmp_path: Path) -> None:
    s = await _store(tmp_path)
    try:
        rec, plain = await s.create_api_token("u1", "laptop")
        secret = plain.split("_", 2)[2]
        state = await s.export_state()
        assert "api_tokens" not in state and "tokens" not in state
        assert secret not in repr(state)
        con = sqlite3.connect(tmp_path / "t.sqlite3")
        rows = con.execute("SELECT * FROM api_tokens").fetchall()
        con.close()
        assert rows and all(secret not in str(r) for r in rows)
        # import_state does not wipe tokens
        await s.import_state(state, reset_epochs=True)
        assert await s.verify_api_token(plain) == "u1"
    finally:
        await s.close()
