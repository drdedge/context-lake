"""Deployment settings read from the environment (single place for hosting configuration)."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

ENVIRONMENTS = ("dev", "test", "production")
AUTH_MODES = ("mock", "portal", "entra_jwt", "module")
SEED_MODES = ("none", "demo")


class SettingsError(ValueError):
    """Raised when the environment describes an invalid or unsafe configuration."""


def normalise_base_path(raw: str | None) -> str:
    """Return "" or a path with a leading slash and no trailing slash (e.g. "/ecl")."""
    value = (raw or "").strip().strip("/")
    return f"/{value}" if value else ""


@dataclass(frozen=True)
class Settings:
    environment: str = "dev"
    db: str = ":memory:"
    runtime_dir: str | None = None
    base_path: str = ""
    seed: str = "demo"
    org_config: str | None = None
    features: frozenset[str] = field(default_factory=frozenset)
    auth_mode: str = "mock"
    portal_app: str | None = None
    portal_prefix: str | None = None
    sign_in_module: str | None = None
    storage_module: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env

        def get(name: str) -> str:
            return (env.get(name) or "").strip()

        environment = get("ENVIRONMENT").lower() or "dev"
        if environment not in ENVIRONMENTS:
            raise SettingsError(f"ENVIRONMENT must be one of {', '.join(ENVIRONMENTS)} (got {environment!r})")
        prod = environment == "production"

        storage_module = get("ECL_STORAGE") or None  # it reads and checks its own settings
        db = get("CONTEXT_LAKE_DB")
        if prod and not db and not storage_module:
            raise SettingsError("CONTEXT_LAKE_DB is required when ENVIRONMENT=production")
        if prod and db == ":memory:" and not storage_module:
            raise SettingsError("CONTEXT_LAKE_DB=:memory: is refused when ENVIRONMENT=production; use a file path")
        db = db or ":memory:"

        seed = get("CONTEXT_LAKE_SEED").lower() or ("none" if prod else "demo")
        if seed not in SEED_MODES:
            raise SettingsError(f"CONTEXT_LAKE_SEED must be one of {', '.join(SEED_MODES)} (got {seed!r})")

        auth_mode = get("AUTH_MODE").lower() or ("portal" if prod else "mock")
        if auth_mode not in AUTH_MODES:
            raise SettingsError(f"AUTH_MODE must be one of {', '.join(AUTH_MODES)} (got {auth_mode!r})")
        if prod and auth_mode == "mock":
            raise SettingsError("AUTH_MODE=mock is refused when ENVIRONMENT=production")
        slug = get("ECL_PORTAL_APP") or None
        if auth_mode == "portal" and not slug:
            raise SettingsError("ECL_PORTAL_APP is required when AUTH_MODE=portal")
        prefix = get("ECL_PORTAL_HEADER_PREFIX") or None
        own_prefix = re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*-", prefix or "") and prefix.lower() not in ("x-", "x-forwarded-")
        if auth_mode == "portal" and not own_prefix:
            raise SettingsError(
                "ECL_PORTAL_HEADER_PREFIX is required when AUTH_MODE=portal: the start of the header names your portal "
                "sends, ending in a hyphen, such as X-Portal- (not X- or X-Forwarded-, which other software uses)"
            )

        module = get("ECL_SIGN_IN_MODULE") or None
        if auth_mode == "module" and not module:
            raise SettingsError("ECL_SIGN_IN_MODULE (package.module:function) is required when AUTH_MODE=module")
        org_config = get("ECL_ORG_CONFIG") or None
        if prod and not org_config:
            raise SettingsError(
                "ECL_ORG_CONFIG is required when ENVIRONMENT=production: it lists who has access, "
                "and without it everyone would be refused"
            )

        features = frozenset(f.strip().lower() for f in get("ECL_FEATURES").split(",") if f.strip())
        return cls(
            environment=environment,
            db=db,
            runtime_dir=get("CONTEXT_LAKE_RUNTIME_DIR") or None,
            base_path=normalise_base_path(get("ECL_BASE_PATH")),
            seed=seed,
            org_config=org_config,
            features=features,
            auth_mode=auth_mode,
            portal_app=slug,
            portal_prefix=prefix,
            sign_in_module=module,
            storage_module=storage_module,
        )
