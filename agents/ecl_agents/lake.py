"""A small client for the lake's agent connection: one MCP tool call is one HTTP request."""

from __future__ import annotations

import itertools
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

TRIES = 3


class LakeError(Exception):
    """The lake could not be reached, did not let us in, or answered with something unexpected."""


class Refused(LakeError):
    """The lake looked at one call and said no, with a reason. The run can go on."""


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect could carry the key to another address, or to a sign-in page."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _checked_url(url: str) -> str:
    parts = urlsplit(url.strip().rstrip("/"))
    host = parts.hostname or ""
    inside = host in ("localhost", "127.0.0.1", "::1") or (host[:1].isalpha() and "." not in host)  # this machine, or a container's name
    if not host or parts.username or parts.scheme not in ("https", "http") or (parts.scheme == "http" and not inside):
        raise LakeError("ECL_URL must be the https address of the lake, such as https://lake.example.com/ecl")
    return url.strip().rstrip("/") + "/agent-mcp"


class Lake:
    def __init__(self, url: str, key: str, *, timeout: float = 120, send: Callable[[bytes, dict[str, str]], bytes] | None = None) -> None:
        self.endpoint = _checked_url(url)
        if not key.startswith("ecla_"):
            raise LakeError("An agent key starts with ecla_. A person's own token does not work here")
        self._headers = {
            "Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": "ecl-agents",
        }
        self._timeout, self._ids = timeout, itertools.count(1)
        self._send = send or self._post
        self._opener = urllib.request.build_opener(_NoRedirects)

    def _post(self, body: bytes, headers: dict[str, str]) -> bytes:
        for attempt in itertools.count(1):
            try:
                with self._opener.open(urllib.request.Request(self.endpoint, data=body, headers=headers), timeout=self._timeout) as r:
                    return r.read()
            except urllib.error.HTTPError as exc:
                if exc.code == 401:
                    raise LakeError("The lake refused this key. A steward can see why on the Agents screen") from exc
                if exc.code not in (429, 502, 503, 504) or attempt == TRIES:
                    raise LakeError(f"The lake answered {exc.code}. Is {self.endpoint} let through by the sign-on proxy?") from exc
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                if attempt == TRIES:
                    raise LakeError(f"Cannot reach {self.endpoint}: {exc}") from exc
            # Asking again is safe: the lake never files the same thing twice
            time.sleep(2**attempt)
        raise AssertionError("unreachable")

    def _rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps({"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params}).encode()
        try:
            answer = json.loads(self._send(body, dict(self._headers)))
        except ValueError as exc:
            raise LakeError("The answer is not from the lake. A sign-in page may be in the way: see the hosting guide") from exc
        if not isinstance(answer, dict) or not isinstance(answer.get("result"), dict):
            raise LakeError(f"The lake could not do that: {(answer.get('error') or {}).get('message') if isinstance(answer, dict) else 'no result'}")
        return answer["result"]

    def tools(self) -> list[str]:
        return [t["name"] for t in self._rpc("tools/list", {})["tools"]]

    def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        result = self._rpc("tools/call", {"name": tool, "arguments": arguments})
        if result.get("isError"):
            raise Refused(" ".join(c.get("text", "") for c in result.get("content") or [])[:500] or "refused")
        return result.get("structuredContent") or {}
