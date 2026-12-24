"""Sign-in through any single sign-on proxy that can add two request headers.

Set ``AUTH_MODE=module`` and ``ECL_SIGN_IN_MODULE=context_signin.proxy:create``, then:

- ``ECL_PROXY_LOGIN_HEADER``: the header in which the proxy puts the person's email, such as ``X-Auth-Request-Email``.
- ``ECL_PROXY_SECRET``: at least 32 characters. The proxy sends it as ``X-ECL-Proxy-Secret`` on every request, which
  shows that a request came through the proxy and not straight to the app.

The proxy must replace both headers when they arrive from outside, or anyone could claim to be someone else.
"""

from __future__ import annotations

import hmac
import logging
from collections.abc import Mapping

from context_core.access import SignedIn
from context_core.exceptions import AuthenticationError

logger = logging.getLogger(__name__)

SECRET_HEADER = "X-ECL-Proxy-Secret"


def _only(headers: Mapping[str, str], name: str) -> str:
    """The header's value if it was sent exactly once and is plain text of a sensible length, otherwise empty."""
    getlist = getattr(headers, "getlist", None)
    values = getlist(name) if getlist else [v for k, v in headers.items() if k.lower() == name.lower()]
    value = values[0].strip() if len(values) == 1 else ""
    return value if len(value) <= 256 and value.isprintable() else ""


class ProxyHeaderSignIn:
    """Missing or weak settings refuse everyone."""

    def __init__(self, *, login_header: str, secret: str) -> None:
        self._login_header, self._secret = login_header, secret.encode()
        self._ready = bool(login_header) and len(secret) >= 32 and login_header.lower() != SECRET_HEADER.lower()
        if not self._ready:
            logger.error(
                "Proxy sign-in needs ECL_PROXY_LOGIN_HEADER and an ECL_PROXY_SECRET of at least 32 characters; "
                "refusing all sign-ins"
            )

    async def sign_in(self, headers: Mapping[str, str]) -> SignedIn:
        if not self._ready:
            raise AuthenticationError("Sign-in is not configured")
        if not hmac.compare_digest(_only(headers, SECRET_HEADER).encode(), self._secret):
            raise AuthenticationError("This request did not come through the sign-on proxy")
        login = _only(headers, self._login_header).lower()
        if not login:
            raise AuthenticationError("The sign-on proxy did not say who is signed in")
        return SignedIn(login=login, display_name=login)


def create(env: Mapping[str, str]) -> ProxyHeaderSignIn:
    """Entry point named by ``ECL_SIGN_IN_MODULE``."""
    return ProxyHeaderSignIn(
        login_header=(env.get("ECL_PROXY_LOGIN_HEADER") or "").strip(), secret=(env.get("ECL_PROXY_SECRET") or "").strip()
    )
