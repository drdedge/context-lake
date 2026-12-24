"""Links into the web app, shared by the MCP tools and the curation inbox.

The web app is a single page served at the deployment's base path and navigates with hash routes
(apps/web/src/utils/wikiLinks.ts): ``#/page/<canonical_key>``, ``#/topic/<slug>``,
``#/inbox/<item id>``, ``#/proposal/<id>``, ``#/context`` (My Context) and ``#/layers``. A link is therefore
``{ECL_PUBLIC_URL}{ECL_BASE_PATH}/#/<route>``; without ECL_PUBLIC_URL it is root-relative.
"""

from __future__ import annotations

import os
from urllib.parse import quote


def _base_path(raw: str | None) -> str:
    value = (raw or "").strip().strip("/")
    return f"/{value}" if value else ""


def app_root() -> str:
    """The web app's URL, ending in "/" (e.g. ``https://lake.example/ecl/`` or ``/``)."""
    public = (os.environ.get("ECL_PUBLIC_URL") or "").strip().rstrip("/")
    base = _base_path(os.environ.get("ECL_BASE_PATH"))
    return f"{public.removesuffix(base)}{base}/"  # the address may be given with or without the base path


def _route(route: str) -> str:
    return f"{app_root()}#/{route}"


def page_url(canonical_key: str) -> str:
    return _route(f"page/{quote(canonical_key, safe=':')}")


def topic_url(slug: str) -> str:
    return _route(f"topic/{quote(slug, safe='')}")


def inbox_url(item_id: str | None = None) -> str:
    return _route(f"inbox/{quote(item_id, safe='')}" if item_id else "inbox")


def my_context_url() -> str:
    """Personal memories live on the My Context page."""
    return _route("context")


def proposal_url(proposal_id: str) -> str:
    """Where a person approves what their assistant proposed (signed in, never with an assistant's token)."""
    return _route(f"proposal/{quote(proposal_id, safe='')}")
