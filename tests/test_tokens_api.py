"""Personal access token endpoints (SSO surface)."""

from __future__ import annotations

from conftest import mock_headers

ALICE = mock_headers("user:pm-credit")
BOB = mock_headers("user:public-analyst")


async def test_create_shows_plaintext_once_and_list_hides_it(api_client) -> None:
    r = await api_client.post("/api/v1/tokens", json={"name": "laptop"}, headers=ALICE)
    assert r.status_code == 201
    body = r.json()
    assert set(body) == {"token_id", "name", "created_at", "expires_at", "token"}
    assert body["token"].startswith(f"ecl_{body['token_id']}_")
    assert body["expires_at"] and body["name"] == "laptop"

    listed = await api_client.get("/api/v1/tokens", headers=ALICE)
    assert listed.status_code == 200
    rows = listed.json()
    assert [t["token_id"] for t in rows] == [body["token_id"]]
    assert "token" not in rows[0] and "secret_sha256" not in rows[0]
    assert body["token"].split("_", 2)[2] not in listed.text
    assert {"created_at", "expires_at", "last_used_at", "revoked_at"} <= set(rows[0])


async def test_expiry_validation(api_client) -> None:
    for days in (0, 366):
        r = await api_client.post("/api/v1/tokens", json={"name": "x", "expires_in_days": days}, headers=ALICE)
        assert r.status_code in (400, 422)
    ok = await api_client.post("/api/v1/tokens", json={"name": "x", "expires_in_days": 30}, headers=ALICE)
    assert ok.status_code == 201


async def test_delete_and_other_users_token_is_404(api_client) -> None:
    tid = (await api_client.post("/api/v1/tokens", json={"name": "a"}, headers=ALICE)).json()["token_id"]

    assert (await api_client.delete(f"/api/v1/tokens/{tid}", headers=BOB)).status_code == 404
    assert (await api_client.get("/api/v1/tokens", headers=BOB)).json() == []

    assert (await api_client.delete(f"/api/v1/tokens/{tid}", headers=ALICE)).status_code == 204
    assert (await api_client.delete(f"/api/v1/tokens/{tid}", headers=ALICE)).status_code == 404
    (row,) = (await api_client.get("/api/v1/tokens", headers=ALICE)).json()
    assert row["revoked_at"] is not None
