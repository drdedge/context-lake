"""Auth modes: mock / portal / entra_jwt, PAT-only MCP gate, org decoration and seeding.

Apps are built with explicit kwargs (conftest pins AUTH_MODE=mock in the environment).
"""

from __future__ import annotations

import asyncio
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest

from conftest import REPO_ROOT, get_create_app, mock_headers

SLUG = "meridian/ecl"
ORG_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "org.test.yaml"
UNIT_KEYS = ("unit:firm", "unit:bu-a", "unit:bu-b", "unit:team-a1", "unit:team-b1")


def portal(email: str, *, app: str = SLUG, roles: str | None = None, user: str | None = None) -> dict[str, str]:
    h = {"X-Portal-Email": email, "X-Portal-App": app}
    if user:
        h["X-Portal-User"] = user
    if roles:
        h["X-Portal-Roles"] = roles
    return h


@asynccontextmanager
async def running_app(tmp_path: Path, **overrides: Any):
    kwargs: dict[str, Any] = {
        "db_path": tmp_path / "auth.sqlite3",
        "runtime_dir": tmp_path,
        "repo_root": REPO_ROOT,
        "seed_fixtures": False,
        "auth_mode": "portal",
        "portal_app": SLUG,
        "portal_prefix": "X-Portal-",
        "default_user_id": None,
    }
    kwargs.update(overrides)
    app = get_create_app()(**kwargs)
    ready, stop = asyncio.Event(), asyncio.Event()
    err: list[BaseException] = []

    async def _run() -> None:
        try:
            async with app.router.lifespan_context(app):
                ready.set()
                await stop.wait()
        except BaseException as exc:  # noqa: BLE001
            err.append(exc)
            ready.set()

    task = asyncio.create_task(_run())
    await ready.wait()
    if err:
        await task
        raise err[0]
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
            yield app, c
    finally:
        stop.set()
        await task


@pytest.fixture
def org_yaml(tmp_path: Path) -> str:
    dest = tmp_path / "org.yaml"
    shutil.copy(ORG_FIXTURE, dest)
    return str(dest)


async def test_portal_without_headers_is_401(tmp_path: Path, org_yaml: str) -> None:
    async with running_app(tmp_path, org_config=org_yaml) as (_, c):
        assert (await c.get("/api/v1/me")).status_code == 401


async def test_portal_me_returns_units_and_no_store(tmp_path: Path, org_yaml: str) -> None:
    async with running_app(tmp_path, org_config=org_yaml) as (_, c):
        r = await c.get("/api/v1/me", headers=portal("tward@corp.meridian.example", roles="analyst"))
        assert r.status_code == 200
        body = r.json()
        assert r.headers["cache-control"] == "no-store"
        assert body["user_id"] == "tess.ward@meridian.example"  # alias maps to primary email
        assert [u["unit_id"] for u in body["units"]] == ["team-a1", "bu-a", "firm"]
        assert body["steward_units"] == ["team-a1"]
        assert body["wall_side"] == "public_side"
        assert "unit:team-a1" in body["groups"] and "firm-all" in body["groups"]
        assert "analyst" in body["roles"]


async def test_portal_wall_side_from_yaml_and_unknown_user(tmp_path: Path, org_yaml: str) -> None:
    async with running_app(tmp_path, org_config=org_yaml) as (_, c):
        uma = (await c.get("/api/v1/me", headers=portal("Uma.King@meridian.example"))).json()
        assert uma["wall_side"] == "private_side"
        stranger = await c.get("/api/v1/me", headers=portal("new.person@meridian.example"))
        assert stranger.status_code == 403
        assert stranger.json()["error"]["code"] == "no_access"


async def test_portal_wrong_slug_and_duplicate_header_rejected(tmp_path: Path, org_yaml: str) -> None:
    async with running_app(tmp_path, org_config=org_yaml) as (_, c):
        assert (await c.get("/api/v1/me", headers=portal("a@meridian.example", app="other/app"))).status_code == 401
        dup = [("X-Portal-Email", "a@meridian.example"), ("X-Portal-Email", "b@meridian.example"), ("X-Portal-App", SLUG)]
        assert (await c.get("/api/v1/me", headers=dup)).status_code == 401
        ctrl = {"X-Portal-User": "bad\x01name", "X-Portal-App": SLUG}
        assert (await c.get("/api/v1/me", headers=ctrl)).status_code == 401
        assert (await c.get("/api/v1/me", headers=portal("x" * 300))).status_code == 401


async def test_portal_ignores_mock_headers_and_bearer(tmp_path: Path, org_yaml: str) -> None:
    async with running_app(tmp_path, org_config=org_yaml) as (_, c):
        assert (await c.get("/api/v1/me", headers=mock_headers("user:fund-steward"))).status_code == 401
        assert (await c.get("/api/v1/me", headers={"Authorization": "Bearer mock:user:fund-steward"})).status_code == 401
        h = portal("vic.hall@meridian.example")
        h["X-Mock-User"] = "user:fund-steward"
        body = (await c.get("/api/v1/me", headers=h)).json()
        assert body["user_id"] == "vic.hall@meridian.example"


async def test_mcp_gate_rejects_forged_portal_and_non_pat(tmp_path: Path, org_yaml: str) -> None:
    async with running_app(tmp_path, org_config=org_yaml) as (_, c):
        assert (await c.post("/mcp/", headers=portal("sam.rivera@meridian.example"), json={})).status_code == 401
        for auth in ("Bearer mock:user:fund-steward", "Bearer eyJhbGciOiJIUzI1NiJ9.e30.x", "Basic abc", "Bearer ecl_bad_token"):
            assert (await c.post("/mcp/", headers={"Authorization": auth}, json={})).status_code == 401


async def test_pat_passes_mcp_gate_and_revocation_expiry(tmp_path: Path, org_yaml: str) -> None:
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        store = app.state.runtime.registry.store
        _, good = await store.create_api_token("tess.ward@meridian.example", "laptop")
        rec, revoked = await store.create_api_token("tess.ward@meridian.example", "old")
        _, expired = await store.create_api_token("tess.ward@meridian.example", "stale", expires_in_days=-1)
        assert await store.revoke_api_token("tess.ward@meridian.example", rec["token_id"])

        async def post(tok: str, path: str = "/mcp/") -> int:
            return (await c.post(path, headers={"Authorization": f"Bearer {tok}"}, json={})).status_code

        assert await post(good) != 401
        assert await post(revoked) == 401
        assert await post(expired) == 401
        # a PAT does not authenticate the SSO surface
        assert (await c.get("/api/v1/me", headers={"Authorization": f"Bearer {good}"})).status_code == 401


async def test_pat_principal_resolution(tmp_path: Path, org_yaml: str) -> None:
    async with running_app(tmp_path, org_config=org_yaml) as (app, _):
        rt = app.state.runtime
        _, tok = await rt.registry.store.create_api_token("tess.ward@meridian.example", "t")
        p = await rt.auth.resolve_principal(
            {"authorization": f"Bearer {tok}", "x-portal-email": "evil@meridian.example"},
            store=rt.registry.store,
            surface="token",
        )
        assert p.user_id == "tess.ward@meridian.example"
        assert p.actor_mode == "obo" and p.channel_mode == "direct"
        assert p.unit_ids == ("team-a1", "bu-a", "firm")


@pytest.mark.parametrize("mode", ["portal", "entra_jwt"])
async def test_no_default_user_or_mock_bearer_outside_mock(tmp_path: Path, mode: str) -> None:
    async with running_app(tmp_path, auth_mode=mode, default_user_id="user:fund-steward") as (app, c):
        assert app.state.runtime.auth.default_user_id is None
        assert (await c.get("/api/v1/me")).status_code == 401
        assert (await c.get("/api/v1/me", headers={"Authorization": "Bearer mock:user:fund-steward"})).status_code == 401
        assert (await c.get("/api/v1/me", headers={"X-Mock-User": "user:fund-steward"})).status_code == 401


async def test_entra_ignores_x_mock_user_and_hs256_has_no_default_secret(tmp_path: Path) -> None:
    import jwt

    token = jwt.encode({"sub": "x"}, "meridian-local-dev-jwt-secret", algorithm="HS256")
    async with running_app(tmp_path, auth_mode="entra_jwt") as (_, c):
        r = await c.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401


async def test_mock_mode_unchanged(tmp_path: Path) -> None:
    async with running_app(tmp_path, auth_mode="mock", default_user_id="user:fund-steward") as (_, c):
        assert (await c.get("/api/v1/me")).json()["user_id"] == "user:fund-steward"
        r = await c.get("/api/v1/me", headers={"Authorization": "Bearer mock:user:public-analyst"})
        assert r.status_code == 200 and r.json()["user_id"] == "user:public-analyst"
        me = r.json()
        assert me["units"] == [] and me["steward_units"] == []


async def test_unit_entities_created_and_startup_idempotent(tmp_path: Path, org_yaml: str) -> None:
    for _ in range(2):
        async with running_app(tmp_path, org_config=org_yaml) as (app, _c):
            store = app.state.runtime.registry.store
            ents = [await store.get_entity_raw(k) for k in UNIT_KEYS]
            assert all(e is not None for e in ents)
            team = await store.get_entity_raw("unit:team-a1")
            assert team.entity_type == "team" and team.read_acl_groups == ["unit:team-a1"]
            assert team.write_acl_groups == ["unit:team-a1:stewards"]
            assert (await store.get_entity_raw("unit:firm")).read_acl_groups == ["firm-all"]
    async with running_app(tmp_path, org_config=org_yaml) as (app, _c):
        assert app.state.runtime.org is not None


async def test_demo_seed_skipped_on_non_empty_db(tmp_path: Path) -> None:
    async with running_app(tmp_path, auth_mode="mock", default_user_id="user:fund-steward", seed_fixtures=True) as (app, _c):
        store = app.state.runtime.registry.store
        from context_core.models import Entity

        await store.upsert_entity(Entity(entity_id="ent-marker", entity_type="concept", canonical_key="marker:keep", display_name="Marker"))
    async with running_app(tmp_path, auth_mode="mock", default_user_id="user:fund-steward", seed_fixtures=True) as (app, _c):
        assert await app.state.runtime.registry.store.get_entity_raw("marker:keep") is not None




async def test_principal_says_how_the_caller_signed_in(tmp_path: Path, org_yaml: str) -> None:
    """History and receipts record the sign-in type: single sign-on for people, access token for assistants."""
    async with running_app(tmp_path, org_config=org_yaml) as (app, c):
        hdrs = portal("tess.ward@meridian.example")
        assert (await c.get("/api/v1/me", headers=hdrs)).json()["auth_mode"] == "portal"
        token = (await c.post("/api/v1/tokens", headers=hdrs, json={"name": "laptop"})).json()["token"]
        ctx = app.state.runtime
        who = await ctx.auth.resolve_principal(
            {"authorization": f"Bearer {token}"}, store=ctx.registry.store, surface="token"
        )
        assert who.auth_mode == "access_token"


async def test_only_the_portals_own_headers_sign_anyone_in(tmp_path: Path, org_yaml: str) -> None:
    """The firm names its portal's headers in the settings; the example names must not work beside them."""
    sam, tess = "sam.rivera@meridian.example", "tess.ward@meridian.example"
    acme = {name.replace("X-Portal-", "X-Acme-"): value for name, value in portal(sam).items()}
    async with running_app(tmp_path, org_config=org_yaml, portal_prefix="X-Acme-") as (_, c):
        assert (await c.get("/api/v1/me", headers=acme)).status_code == 200
        assert (await c.get("/api/v1/me", headers=portal(sam))).status_code == 401
        assert (await c.get("/api/v1/me", headers={**portal(sam), "X-Acme-App": SLUG})).status_code == 401
        both = await c.get("/api/v1/me", headers={**acme, "X-Portal-Email": tess})
        assert both.json()["user_id"] == sam


@pytest.mark.parametrize("prefix", [None, "", " "])
async def test_no_prefix_signs_nobody_in(tmp_path: Path, org_yaml: str, prefix: str | None) -> None:
    bare = {name.removeprefix("X-Portal-"): value for name, value in portal("sam.rivera@meridian.example").items()}
    async with running_app(tmp_path, org_config=org_yaml, portal_prefix=prefix) as (_, c):
        for headers in (bare, portal("sam.rivera@meridian.example")):
            assert (await c.get("/api/v1/me", headers=headers)).status_code == 401


def test_an_unknown_mode_is_not_taken_for_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_MODE", "a-mode-from-another-version")
    with pytest.raises(ValueError, match="AUTH_MODE"):
        get_create_app()()
