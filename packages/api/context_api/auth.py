"""Who is calling, and are they let in.

Sign-in answers who the person is: the single sign-on proxy headers by default, or a bolt-on module
(``ECL_SIGN_IN_MODULE``). Assistants always use the lake's own access tokens. The lake then decides
access for every one of them in the same place (``AuthService._admit``).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import import_module
from typing import Any, Literal, get_args

from context_core.access import SignedIn, SignInProvider, viewer_principal, with_viewing
from context_core.agents import is_agent_login
from context_core.exceptions import AccessDeniedError, AuthenticationError
from context_core.models import ActorMode, AuthMode, ChannelMode, Principal
from context_core.org import OrgDirectory
from context_core.policy import PrincipalDirectory
from context_core.ports import StorePort

logger = logging.getLogger(__name__)

ApiAuthMode = Literal["mock", "portal", "entra_jwt", "module"]


def _ci_header(headers: Mapping[str, str], *names: str) -> str | None:
    lower_map = {k.lower(): v for k, v in headers.items()}
    for name in names:
        val = lower_map.get(name.lower())
        if val is not None and val.strip():
            return val.strip()
    return None


def parse_if_match_epoch(headers: Mapping[str, str]) -> int | None:
    """Parse optional HTTP `If-Match` header into an integer `expected_data_epoch`."""
    raw = _ci_header(headers, "if-match")
    if not raw:
        return None
    cleaned = raw.strip()
    if cleaned.startswith("W/"):
        cleaned = cleaned[2:].strip()
    cleaned = cleaned.strip('"').strip("'")
    if cleaned.startswith("epoch:"):
        cleaned = cleaned[len("epoch:") :]
    if cleaned.isdigit():
        return int(cleaned)
    return None


@dataclass(frozen=True)
class PortalIdentity:
    login: str
    user: str
    email: str
    roles: tuple[str, ...]
    launch_id: str


def _one_header(headers: Mapping[str, str], name: str) -> str:
    """Exactly one value, <=256 chars, no control characters; otherwise empty (treated as absent)."""
    getlist = getattr(headers, "getlist", None)
    if getlist is not None:
        vals = list(getlist(name))
    else:
        vals = [v for k, v in headers.items() if k.lower() == name.lower()]
    if len(vals) != 1:
        return ""
    v = str(vals[0]).strip()
    if not v or len(v) > 256 or any(ord(c) < 32 or ord(c) == 127 for c in v):
        return ""
    return v


@lru_cache(maxsize=20)  # once for each name, not for every request
def _wrong_app(prefix: str, sent: str, expected: str) -> None:
    logger.warning("Refused: the portal sent %sApp %r but ECL_PORTAL_APP is %r", prefix, sent, expected)


def read_portal_identity(headers: Mapping[str, str], expected_slug: str, prefix: str) -> PortalIdentity | None:
    """Read the identity the portal adds to each request; None when absent, malformed or for another app."""
    user = _one_header(headers, prefix + "User")
    email = _one_header(headers, prefix + "Email")
    slug = _one_header(headers, prefix + "App")
    if not (user or email) or not expected_slug or not prefix or slug.lower() != expected_slug.strip().lower():
        if (user or email) and slug:
            _wrong_app(prefix, slug, expected_slug)
        return None
    return PortalIdentity(
        login=(email or user).lower(),
        user=user,
        email=email.lower(),
        roles=tuple(r.strip() for r in _one_header(headers, prefix + "Roles").split(",") if r.strip()),
        launch_id=_one_header(headers, prefix + "Launch-Id"),
    )


class PortalSignIn:
    """The default: identity headers set by the portal, the firm's own app that signs people in and hosts this one.

    ``prefix`` starts the name of each header, such as ``X-Portal-``. There is no default: with one the portal does not
    know, and so does not replace, anybody could write the headers themselves.
    """

    def __init__(self, app_slug: str, prefix: str) -> None:
        self._app_slug, self._prefix = app_slug, prefix

    async def sign_in(self, headers: Mapping[str, str]) -> SignedIn:
        # Authorization / X-Mock-* are ignored here: identity comes only from the portal's headers.
        ident = read_portal_identity(headers, self._app_slug, self._prefix)
        if ident is None:
            raise AuthenticationError("Missing or invalid portal identity headers")
        return SignedIn(login=ident.login, display_name=ident.user or ident.login, roles=ident.roles)


ENTRA_MODULE = "context_signin.entra:create"


def load_sign_in(spec: str, env: Mapping[str, str] | None = None) -> SignInProvider:
    """Build the provider named by ``package.module:function``; the function receives the environment."""
    module, _, name = spec.partition(":")
    try:
        factory: Any = getattr(import_module(module), name or "create")
    except (ImportError, AttributeError) as exc:
        raise RuntimeError(f"Cannot load the sign-in module {spec!r}: {exc}") from exc
    return factory(os.environ if env is None else env)


class AuthService:
    """Turns a request into the ``Principal`` every read and write is checked against, or refuses it."""

    def __init__(
        self,
        *,
        directory: PrincipalDirectory,
        auth_mode: ApiAuthMode | None = None,
        default_user_id: str | None = "user:fund-steward",
        default_actor_mode: ActorMode = "obo",
        default_channel_mode: ChannelMode = "direct",
        portal_app: str | None = None,
        portal_prefix: str | None = None,
        sign_in_module: str | None = None,
        org: OrgDirectory | None = None,
    ) -> None:
        self.directory = directory
        self.org = org
        env_mode = os.environ.get("AUTH_MODE", "mock").strip().lower()
        if not auth_mode and env_mode not in ("", *get_args(ApiAuthMode)):
            raise ValueError(f"AUTH_MODE={env_mode!r} is not a sign-in mode")
        self.auth_mode: ApiAuthMode = auth_mode or env_mode or "mock"  # type: ignore[assignment]
        self.sign_in: SignInProvider | None = None
        self._people_auth_mode: AuthMode = "local_mock"
        if self.auth_mode == "portal":
            self.sign_in = PortalSignIn((portal_app or "").strip(), (portal_prefix or "").strip())
            self._people_auth_mode = "portal"
        elif self.auth_mode == "entra_jwt":
            self.sign_in = load_sign_in(ENTRA_MODULE)
            self._people_auth_mode = "entra_jwt"
        elif self.auth_mode == "module":
            self.sign_in = load_sign_in(sign_in_module or os.environ.get("ECL_SIGN_IN_MODULE", ""))
            self._people_auth_mode = "sign_in_module"
        # A default user is a dev convenience: honoured in mock mode only.
        self.default_user_id = default_user_id if self.auth_mode == "mock" else None
        self.default_actor_mode: ActorMode = default_actor_mode
        self.default_channel_mode: ChannelMode = default_channel_mode

    def _resolve_mock(self, headers: Mapping[str, str], policy_epoch: int) -> Principal:
        actor_raw = _ci_header(headers, "x-mock-actor-mode", "x-actor-mode")
        channel_raw = _ci_header(headers, "x-mock-channel-mode", "x-channel-mode")
        overage_raw = _ci_header(headers, "x-mock-groups-overage", "x-groups-overage")
        auth_header = _ci_header(headers, "authorization")
        if auth_header:
            scheme, _, token = auth_header.partition(" ")
            token = token.strip()
            if scheme.lower() != "bearer" or not token.startswith("mock:"):
                raise AuthenticationError("Mock mode accepts only 'Bearer mock:<persona>'")
            user = token[5:].strip()
        else:
            user = _ci_header(headers, "x-mock-user", "x-principal-id") or self.default_user_id or ""
        if not user:
            raise AuthenticationError("Missing X-Mock-User / X-Principal-Id or Authorization header")
        return self.directory.resolve_mock_principal(
            user,
            actor_mode="service" if (actor_raw or self.default_actor_mode).lower() == "service" else "obo",
            channel_mode="shared" if (channel_raw or self.default_channel_mode).lower() == "shared" else "direct",
            force_overage=(overage_raw or "").lower() in ("true", "1", "yes"),
            policy_epoch=policy_epoch,
        )

    @staticmethod
    async def _token_owner(headers: Mapping[str, str], store: StorePort) -> SignedIn:
        """Assistants: only personal access tokens, whatever the sign-in mode for people."""
        auth_header = _ci_header(headers, "authorization")
        if not auth_header or not auth_header.lower().startswith("bearer "):
            raise AuthenticationError("Bearer personal access token required")
        token = auth_header[7:].strip()
        if not token.startswith("ecl_"):
            raise AuthenticationError("Invalid personal access token")
        user_id = await store.verify_api_token(token)
        if not user_id:
            raise AuthenticationError("Invalid, expired or revoked personal access token")
        return SignedIn(login=user_id)

    async def _admit(self, person: Principal, *, login: str, listed: bool, store: StorePort) -> Principal:
        """The one place access is granted: a member, a viewer of what was assigned, or refused."""
        scope = await store.viewer_scope([login, person.user_id, person.email], as_member=listed)
        if listed:
            member = self.org.decorate(person) if self.org is not None else person
            return with_viewing(member, scope) if scope is not None else member
        if scope is None:
            # Otherwise a colleague missing from the organisation file is invisible to whoever could fix it
            logger.warning("Refused %r: signed in, but has no access", login)
            raise AccessDeniedError(
                "You are signed in, but nobody has given you access to the Context Lake. "
                "Ask a steward of the team or topic you need to add you as a viewer."
            )
        return viewer_principal(person, scope)

    async def resolve_principal(
        self,
        headers: Mapping[str, str],
        *,
        store: StorePort,
        surface: Literal["sso", "token"] = "sso",
    ) -> Principal:
        """Identify the caller, check they were not revoked and decide what they may see.

        ``surface`` is "sso" for /api/v1/* (people) and "token" for /mcp/* and /agent/v1/* (assistants,
        personal access tokens only). In mock mode both surfaces behave the same.
        """
        if self.sign_in is None:
            person = self._resolve_mock(headers, (await store.get_epochs()).policy_epoch)
            login, listed = person.email, not self.directory.is_outside_org(person.user_id)
        else:
            if surface == "token":
                who, mode = await self._token_owner(headers, store), "access_token"
            else:
                who, mode = await self.sign_in.sign_in(headers), self._people_auth_mode
            login = who.login.strip().lower()
            email = self.org.listed_email(login) if self.org is not None else None
            ident = self.org.resolve_login(login) if self.org is not None else None
            listed = email is not None
            user_id = email or login
            person = Principal(
                user_id=user_id,
                display_name=(ident.display_name if ident is not None else "") or who.display_name or user_id,
                email=user_id if "@" in user_id else "",
                roles=frozenset(who.roles),
                auth_mode=mode,
            )

        # Hosted agents come in through /agent-mcp with their own keys, and nobody signs in under such a name
        if any(is_agent_login(name) for name in (login, person.user_id, person.email)):
            raise AuthenticationError("This name is kept for hosted agents")

        # Revocation takes effect immediately, against both the persona flag and the store's table
        if person.revoked or await store.is_principal_revoked(person.user_id):
            raise AuthenticationError("Principal account has been revoked")
        return await self._admit(person, login=login, listed=listed, store=store)
