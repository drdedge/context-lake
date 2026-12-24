"""Microsoft Entra sign-in: checks an OAuth access token and says whose it is.

Install with ``pip install -e ".[signin-entra]"`` and set ``AUTH_MODE=entra_jwt``, ``ENTRA_JWKS_URL``,
``ENTRA_ISSUER`` and ``ENTRA_AUDIENCE``. Something in front of the lake (a gateway or the web client)
runs the login itself and sends the token as ``Authorization: Bearer <token>``.

Groups, roles and wall side inside the token are ignored on purpose: a token cannot grant access.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

import jwt

from context_core.access import SignedIn
from context_core.exceptions import AuthenticationError

logger = logging.getLogger(__name__)


class EntraSignIn:
    """RS256 only, with issuer, audience and expiry always checked. Unset configuration refuses everyone."""

    def __init__(
        self, *, jwks_url: str = "", issuer: str = "", audience: str = "", public_key_pem: str | bytes | None = None
    ) -> None:
        self._issuer, self._audience, self._pem = issuer, audience, public_key_pem
        self._jwks = jwt.PyJWKClient(jwks_url, lifespan=3600) if jwks_url else None
        self._ready = bool(issuer and audience and (self._jwks or public_key_pem))
        if not self._ready:
            logger.error("Entra sign-in needs ENTRA_JWKS_URL, ENTRA_ISSUER and ENTRA_AUDIENCE; refusing all sign-ins")

    async def sign_in(self, headers: Mapping[str, str]) -> SignedIn:
        scheme, _, token = (headers.get("authorization") or headers.get("Authorization") or "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise AuthenticationError("Missing Bearer token")
        if not self._ready:
            raise AuthenticationError("Sign-in is not configured")
        # The first call for a signing key goes over the network, so keep it off the event loop
        claims = await asyncio.to_thread(self._verify, token.strip())
        login = str(claims.get("preferred_username") or "").strip().lower()
        if claims.get("idtyp") == "app" or not login:
            raise AuthenticationError("The token does not belong to a person")
        return SignedIn(login=login, display_name=str(claims.get("name") or login))

    def _verify(self, token: str) -> dict[str, Any]:
        try:
            key = self._pem or self._jwks.get_signing_key_from_jwt(token).key  # type: ignore[union-attr]
            return jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                issuer=self._issuer,
                audience=self._audience,
                options={"require": ["exp", "iss", "aud"]},
            )
        except jwt.PyJWTError as exc:
            raise AuthenticationError("The sign-in token is invalid or has expired") from exc


def create(env: Mapping[str, str]) -> EntraSignIn:
    """Entry point named by ``ECL_SIGN_IN_MODULE``."""
    return EntraSignIn(
        jwks_url=(env.get("ENTRA_JWKS_URL") or "").strip(),
        issuer=(env.get("ENTRA_ISSUER") or "").strip(),
        audience=(env.get("ENTRA_AUDIENCE") or "").strip(),
    )
