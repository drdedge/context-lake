"""Default ASGI entrypoint for Uvicorn (`uvicorn context_api.main:app --host 127.0.0.1 --port 8000`).

Configuration comes from environment variables via `Settings.from_env()`; with nothing set this is the local
dev setup (mock auth, in-memory DB, demo fixtures). Bad configuration fails fast with a clear message.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from pathlib import Path

import yaml
from context_core.org import OrgDirectory

from context_api.app import create_app
from context_api.prefix import BasePathMiddleware
from context_api.settings import Settings, SettingsError


WEB_PAGE = Path(__file__).resolve().parents[3] / "apps" / "web" / "dist" / "index.html"
log = logging.getLogger("ecl.start")


def load_org(path: str | None) -> OrgDirectory | None:
    """The organisation file, or a one-line reason why it can't be used."""
    if not path:
        return None
    try:
        org = OrgDirectory.load(path)
    except yaml.YAMLError as exc:
        raise SettingsError(f"the organisation file {path} is not valid YAML: {' '.join(str(exc).split())}") from exc
    except (OSError, ValueError) as exc:
        raise SettingsError(f"the organisation file {path} cannot be used: {getattr(exc, 'strerror', None) or exc}") from exc
    if org.warnings:
        log.warning("The organisation file may have %d slips. `python -m context_api.hierarchies check %s` lists them", len(org.warnings), path)
    return org


def check_folder(settings: Settings) -> None:
    """A database that cannot be written otherwise shows up as a page of errors from inside the driver."""
    if settings.storage_module or settings.db == ":memory:":
        return
    db = Path(settings.db)
    for place in (db.parent, db):
        if place.exists() and not os.access(place, os.W_OK):
            who = f"uid {os.getuid()}" if hasattr(os, "getuid") else "this user"
            raise SettingsError(f"{place} is not writable by {who}, which the app runs as. Change the owner of the volume")


def check_web_build(settings: Settings, page: Path = WEB_PAGE) -> None:
    """The path is built into the web app. With another one the app starts, reports healthy and shows a blank page."""
    found = re.search(r'src="([^"]*)/assets/', page.read_text("utf-8")) if page.is_file() else None
    if found and settings.environment == "production" and found[1] != settings.base_path:
        raise SettingsError(
            f"ECL_BASE_PATH is {settings.base_path or '/'} but the web app was built for {found[1] or '/'}. "
            f"Rebuild with --build-arg VITE_BASE_PATH={settings.base_path}/ or change ECL_BASE_PATH"
        )


def build_app(settings: Settings):
    check_folder(settings)
    check_web_build(settings)
    kwargs: dict = {
        "db_path": settings.db,
        "runtime_dir": settings.runtime_dir,
        "seed_fixtures": settings.seed == "demo",  # seeds only when the store is empty
        "auth_mode": settings.auth_mode,
        "portal_app": settings.portal_app,
        "portal_prefix": settings.portal_prefix,
        "org": load_org(settings.org_config),
        "sign_in_module": settings.sign_in_module,
        "storage_module": settings.storage_module,
    }
    if settings.auth_mode != "mock":
        kwargs["default_user_id"] = None  # default user only in mock mode
    return BasePathMiddleware(create_app(**kwargs), settings.base_path)


# Suggestions, search text and the like are prepared on other threads. With the default 5 ms turns, each of the many
# short database waits in a request can lose 5 ms to them.
sys.setswitchinterval(0.0005)

try:
    app = build_app(Settings.from_env())
except SettingsError as exc:
    sys.exit(f"Configuration error: {exc}")
