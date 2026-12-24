"""Bolt-on sign-in: a module says who the caller is, and only the lake decides what they may see."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from conftest import REPO_ROOT
from context_core.exceptions import AuthenticationError
from context_signin.entra import EntraSignIn, create
from context_signin.proxy import create as create_proxy
from test_auth_modes import org_yaml, running_app  # noqa: F401

ISS, AUD = "https://login.example/tenant/v2.0", "api://context-lake"


def _keys() -> tuple[bytes, bytes]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return (
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
        key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo),
    )


PRIVATE, PUBLIC = _keys()


def _token(key: Any = PRIVATE, alg: str = "RS256", **over: Any) -> str:
    claims = {
        "iss": ISS, "aud": AUD, "exp": int(time.time()) + 300, "name": "Vic Hall",
        "preferred_username": "Vic.Hall@meridian.example", **over,
    }
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm=alg)


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def entra_app(tmp_path: Path, org_yaml: str, monkeypatch: pytest.MonkeyPatch):  # noqa: F811
    monkeypatch.setattr(
        "context_signin.entra.create", lambda env: EntraSignIn(issuer=ISS, audience=AUD, public_key_pem=PUBLIC)
    )
    return running_app(tmp_path, auth_mode="entra_jwt", org_config=org_yaml)


async def test_entra_identifies_and_the_org_file_decides(entra_app: Any) -> None:
    async with entra_app as (_, c):
        # Claims about groups, roles and wall side in the token are ignored
        r = await c.get("/api/v1/me", headers=_bearer(_token(
            groups=["fund-stewards", "unit:team-a1"], roles=["admin"], wall_side="above_the_wall",
        )))
        me = r.json()
        assert r.status_code == 200 and me["user_id"] == "vic.hall@meridian.example"
        assert me["auth_mode"] == "entra_jwt" and me["wall_side"] == "public_side" and me["steward_units"] == []
        assert not {"fund-stewards", "unit:team-a1"} & set(me["groups"]) and me["roles"] == []
        assert (await c.get("/api/v1/me", headers=_bearer(_token(preferred_username="x@else.example")))).status_code == 403
        # The two surfaces stay apart
        assert (await c.post("/mcp/", headers=_bearer(_token()), json={})).status_code == 401
        pat = (await c.post("/api/v1/tokens", headers=_bearer(_token()), json={"name": "a"})).json()["token"]
        assert (await c.get("/agent/v1/layers.md", headers=_bearer(pat))).status_code == 200
        assert (await c.get("/api/v1/me", headers=_bearer(pat))).status_code == 401


@pytest.mark.parametrize(
    "token",
    [
        _token(key=_keys()[0]),
        _token(iss="https://login.example/other/v2.0"),
        _token(aud="api://something-else"),
        _token(exp=int(time.time()) - 5),
        _token(exp=None),
        _token(preferred_username=None, email="vic.hall@meridian.example"),
        _token(idtyp="app"),
        _token(key="s" * 32, alg="HS256"),
        "not-a-token",
    ],
    ids=["wrong-key", "issuer", "audience", "expired", "no-expiry", "no-username", "app-token", "hs256", "garbage"],
)
async def test_entra_refuses_bad_tokens(entra_app: Any, token: str) -> None:
    async with entra_app as (_, c):
        assert (await c.get("/api/v1/me", headers=_bearer(token))).status_code == 401


async def test_unconfigured_entra_refuses_everyone() -> None:
    with pytest.raises(AuthenticationError):
        await create({}).sign_in(_bearer(_token()))


async def test_any_module_can_be_bolted_on(tmp_path: Path, org_yaml: str, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    (tmp_path / "firm_sign_in.py").write_text(
        "from context_core.access import SignedIn\n"
        "class P:\n"
        "    async def sign_in(self, headers):\n"
        "        return SignedIn(login=headers['x-firm-user'])\n"
        "def create(env):\n"
        "    return P()\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    async with running_app(tmp_path, auth_mode="module", sign_in_module="firm_sign_in:create", org_config=org_yaml) as (_, c):
        me = (await c.get("/api/v1/me", headers={"X-Firm-User": "vic.hall@meridian.example"})).json()
        assert me["user_id"] == "vic.hall@meridian.example" and me["auth_mode"] == "sign_in_module"
        assert (await c.get("/api/v1/me", headers={"X-Firm-User": "someone@else.example"})).status_code == 403


PROXY = {"ECL_PROXY_LOGIN_HEADER": "X-Auth-Request-Email", "ECL_PROXY_SECRET": "s" * 32}
VIA_PROXY = {"X-Auth-Request-Email": "Vic.Hall@meridian.example", "X-ECL-Proxy-Secret": "s" * 32}


async def test_any_proxy_can_sign_people_in(tmp_path: Path, org_yaml: str, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    for name, value in PROXY.items():
        monkeypatch.setenv(name, value)
    async with running_app(
        tmp_path, auth_mode="module", sign_in_module="context_signin.proxy:create", org_config=org_yaml
    ) as (_, c):
        assert (await c.get("/api/v1/me", headers=VIA_PROXY)).json()["user_id"] == "vic.hall@meridian.example"
        login, secret = VIA_PROXY.items()
        for headers, status in (
            ([login], 401),
            ([secret], 401),
            ([login, (secret[0], "t" * 32)], 401),
            ([login, (secret[0], "é" * 32)], 401),
            ([login, (login[0], "sam.rivera@meridian.example"), secret], 401),
            ([login, secret, (secret[0], "t" * 32)], 401),
            ([(login[0], "x@else.example"), secret], 403),
        ):
            sent = [(k, v.encode()) for k, v in headers]
            assert (await c.get("/api/v1/me", headers=sent)).status_code == status, headers
        # An assistant's surface takes tokens only, whatever the proxy says
        assert (await c.post("/mcp/", headers=VIA_PROXY, json={})).status_code == 401


@pytest.mark.parametrize(
    "env",
    [{}, PROXY | {"ECL_PROXY_SECRET": "short"}, PROXY | {"ECL_PROXY_LOGIN_HEADER": ""}, PROXY | {"ECL_PROXY_LOGIN_HEADER": "x-ecl-proxy-secret"}],
    ids=["nothing", "short-secret", "no-header", "secret-as-login"],
)
async def test_a_proxy_without_safe_settings_refuses_everyone(env: dict[str, str]) -> None:
    with pytest.raises(AuthenticationError):
        await create_proxy(env).sign_in(VIA_PROXY | {"X-ECL-Proxy-Secret": env.get("ECL_PROXY_SECRET", "")})


def test_core_does_not_load_the_sign_in_package() -> None:
    code = "import sys, context_api.main; sys.exit(any(m.startswith('context_signin') for m in sys.modules))"
    env_path = ":".join(str(REPO_ROOT / "packages" / p) for p in ("core", "adapters", "api", "mcp", "demo", "signin"))
    res = subprocess.run([sys.executable, "-c", code], env={"PYTHONPATH": env_path, "PATH": ""}, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
