"""POST /agent/v1/memory/sync and GET /agent/v1/memory/state."""

from __future__ import annotations

import hashlib

from conftest import mock_headers

H = mock_headers("user:pm-credit")
OTHER = mock_headers("user:public-analyst")


def item(key: str, content: str = "Prefer short answers.", mtype: str = "feedback", desc: str = "d") -> dict:
    return {
        "external_key": key,
        "memory_type": mtype,
        "name": key.split("/")[-1],
        "description": desc,
        "content": content,
        "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
    }


async def sync(client, items, *, supersede=True, headers=H, origin="claude-code"):
    r = await client.post(
        "/agent/v1/memory/sync",
        json={"origin": origin, "items": items, "supersede_missing": supersede},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return r.json()


async def test_create_update_unchanged_delete(api_client) -> None:
    a, b = item("proj/a"), item("proj/b", "Second note.")
    r = await sync(api_client, [a, b])
    assert sorted(r["created"]) == ["proj/a", "proj/b"] and not r["skipped"]

    again = await sync(api_client, [a, b])
    assert sorted(again["unchanged"]) == ["proj/a", "proj/b"]
    assert not (again["created"] or again["updated"] or again["deleted"])

    a2 = item("proj/a", "Changed body.")
    r = await sync(api_client, [a2, b])
    assert r["updated"] == ["proj/a"] and r["unchanged"] == ["proj/b"]

    r = await sync(api_client, [a2])
    assert r["deleted"] == ["proj/b"]

    state = (await api_client.get("/agent/v1/memory/state?origin=claude-code", headers=H)).json()
    assert state == {"proj/a": hashlib.sha256(b"Changed body.").hexdigest()}


async def test_description_change_updates_and_memory_fields_persist(api_client) -> None:
    await sync(api_client, [item("p/x", desc="old")])
    r = await sync(api_client, [item("p/x", desc="new")])
    assert r["updated"] == ["p/x"]
    mems = (await api_client.get("/api/v1/memory/notes", headers=H)).json()
    (m,) = [m for m in mems["items"] if m.get("external_key") == "p/x"]
    assert m["origin"] == "claude-code" and m["memory_type"] == "feedback" and m["key"] == "p/x"
    assert m["description"] == "new"


async def test_no_supersede_keeps_missing(api_client) -> None:
    await sync(api_client, [item("p/a"), item("p/b", "bb")])
    r = await sync(api_client, [item("p/a")], supersede=False)
    assert r["deleted"] == []
    state = (await api_client.get("/agent/v1/memory/state?origin=claude-code", headers=H)).json()
    assert set(state) == {"p/a", "p/b"}


async def test_secret_and_long_reference_skipped(api_client) -> None:
    bad = item("p/secret", "password = hunter2hunter2")
    long_ref = item("p/ref", "x" * 501, mtype="reference")
    ok_ref = item("p/ref-ok", "see wiki page", mtype="reference")
    r = await sync(api_client, [bad, long_ref, ok_ref])
    assert r["created"] == ["p/ref-ok"]
    by_key = {s["external_key"]: s["reasons"] for s in r["skipped"]}
    assert set(by_key) == {"p/secret", "p/ref"}
    assert "hunter2" not in str(r)
    assert any("secret" in x for x in by_key["p/secret"])
    state = (await api_client.get("/agent/v1/memory/state?origin=claude-code", headers=H)).json()
    assert set(state) == {"p/ref-ok"}


async def test_skipped_key_is_not_deleted_and_isolation(api_client) -> None:
    await sync(api_client, [item("p/a")])
    r = await sync(api_client, [item("p/a", "api_key password: abcdef123")])
    assert r["deleted"] == [] and r["skipped"]
    assert "p/a" in (await api_client.get("/agent/v1/memory/state?origin=claude-code", headers=H)).json()
    other = await api_client.get("/agent/v1/memory/state?origin=claude-code", headers=OTHER)
    assert other.json() == {}
    assert (await sync(api_client, [], headers=OTHER))["deleted"] == []


async def test_origins_are_independent(api_client) -> None:
    await sync(api_client, [item("p/a")])
    r = await sync(api_client, [item("p/c")], origin="codex")
    assert r["deleted"] == [] and r["created"] == ["p/c"]
    assert set((await api_client.get("/agent/v1/memory/state?origin=claude-code", headers=H)).json()) == {"p/a"}
