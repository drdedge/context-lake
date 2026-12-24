from __future__ import annotations

import httpx
import pytest
from context_api.prefix import BasePathMiddleware
from fastapi import FastAPI, Request

from tests.conftest import mock_headers

BASE = "/ecl"


def _tiny() -> FastAPI:
    app = FastAPI()

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.get("/api/v1/echo")
    async def echo(request: Request):
        return {"path": request.scope["path"], "root_path": request.scope["root_path"], "q": request.url.query}

    return app


def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_tiny_app_routing() -> None:
    async with _client(BasePathMiddleware(_tiny(), BASE)) as c:
        r = await c.get("/ecl", params={"a": "1"})
        assert r.status_code == 307 and r.headers["location"] == "/ecl/?a=1"
        assert (await c.get("/healthz")).status_code == 200
        assert (await c.get("/ecl/healthz")).status_code == 200
        r = await c.get("/ecl/api/v1/echo?x=2")
        assert r.json() == {"path": "/api/v1/echo", "root_path": "", "q": "x=2"}
        assert (await c.get("/api/v1/echo")).status_code == 404
        assert (await c.get("/other")).status_code == 404
        assert (await c.get("/eclipse")).status_code == 404


async def test_empty_base_path_is_passthrough() -> None:
    async with _client(BasePathMiddleware(_tiny(), "")) as c:
        assert (await c.get("/api/v1/echo")).status_code == 200
        assert (await c.get("/ecl/api/v1/echo")).status_code == 404


async def test_websocket_outside_prefix_is_closed() -> None:
    sent: list[dict] = []

    async def inner(scope, receive, send):  # pragma: no cover - must not be reached
        raise AssertionError

    async def send(msg):
        sent.append(msg)

    await BasePathMiddleware(inner, BASE)({"type": "websocket", "path": "/x"}, None, send)
    assert sent == [{"type": "websocket.close", "code": 1008}]


async def test_lifespan_passes_through() -> None:
    seen: list[str] = []

    async def inner(scope, receive, send):
        seen.append(scope["type"])

    await BasePathMiddleware(inner, BASE)({"type": "lifespan"}, None, None)
    assert seen == ["lifespan"]


@pytest.mark.asyncio
async def test_real_app_under_base_path(api_app) -> None:
    hdrs = mock_headers("user:fund-steward")
    async with _client(BasePathMiddleware(api_app, BASE)) as c:
        assert (await c.get("/ecl")).status_code == 307
        assert (await c.get("/healthz")).status_code == 200
        r = await c.get("/ecl/api/v1/me", headers=hdrs)
        assert r.status_code == 200
        assert (await c.get("/api/v1/me", headers=hdrs)).status_code == 404
        assert (await c.get("/other")).status_code == 404
        # Reaches the MCP mount behind the gate (mock default user passes; empty JSON body is rejected, not 404)
        r = await c.post("/ecl/mcp/", json={})
        assert r.status_code in (400, 401, 403, 406, 422, 503)
        r = await c.post("/ecl/mcp", json={})
        assert r.status_code in (400, 401, 403, 406, 422, 503)
