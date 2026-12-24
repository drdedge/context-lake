"""Pure ASGI sub-path support: serve the app under ECL_BASE_PATH (e.g. /ecl) with the prefix kept by the proxy."""

from __future__ import annotations

from urllib.parse import quote


class BasePathMiddleware:
    def __init__(self, app, base_path: str = "") -> None:
        self.app = app
        self.base = base_path.rstrip("/")

    async def __call__(self, scope, receive, send):
        if not self.base or scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        path = scope["path"]
        if path == "/healthz":
            return await self.app(scope, receive, send)
        prefix = self.base + "/"
        if path == self.base and scope["type"] == "http":
            location = prefix + (("?" + scope["query_string"].decode("latin-1")) if scope.get("query_string") else "")
            headers = [(b"location", quote(location, safe="/?&=%:+,;@~-._").encode("latin-1")), (b"content-length", b"0")]
            await send({"type": "http.response.start", "status": 307, "headers": headers})
            return await send({"type": "http.response.body", "body": b""})
        if path.startswith(prefix):
            scope = dict(scope, path=path[len(self.base) :], root_path="")
            raw = scope.get("raw_path")
            if raw and raw.startswith(self.base.encode()):
                scope["raw_path"] = raw[len(self.base) :]
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        await send({"type": "http.response.start", "status": 404, "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
        await send({"type": "http.response.body", "body": b"Not Found"})
