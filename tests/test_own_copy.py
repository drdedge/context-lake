"""What a firm relies on when it runs its own copy: nothing loads from outside, and the package list is right."""

from __future__ import annotations

import re
import sys
from typing import Any

import httpx

from conftest import REPO_ROOT
from context_api.prefix import BasePathMiddleware

sys.path.insert(0, str(REPO_ROOT / "scripts"))
from third_party import PAGE, npm_packages, python_versions  # noqa: E402

LOADS = re.compile(r"""(?:src|href)\s*=\s*["']([^"']+)["']|@import\s+["']([^"']+)|url\(\s*["']?([^"')]+)""")


def loaded_by(html: str) -> set[str]:
    """What a browser fetches for this page. Links people click are not fetched."""
    return {next(filter(None, found)) for found in LOADS.findall(re.sub(r"<a\s[^>]*>", "", html))}


async def test_the_api_page_loads_only_from_the_lake(api_app: Any) -> None:
    transport = httpx.ASGITransport(app=BasePathMiddleware(api_app, "/ecl"))
    async with httpx.AsyncClient(transport=transport, base_url="http://lake") as c:
        page = await c.get("/ecl/docs")
        assert page.status_code == 200 and '"validatorUrl": null' in page.text
        files = loaded_by(page.text)
        assert len(files) == 3
        for name in files | {"openapi.json"}:
            assert "//" not in name
            assert (await c.get(str(page.url.join(name)))).status_code == 200, name
        old = await c.get("/ecl/redoc")
        assert str(old.url.join(old.headers["location"])) == "http://lake/ecl/docs"


def test_our_own_pages_load_nothing_from_outside() -> None:
    for page in ("docs/explainer/index.html", "apps/web/index.html", "packages/mcp/context_mcp/proposal_card.html"):
        outside = {u for u in loaded_by((REPO_ROOT / page).read_text("utf-8")) if u.startswith(("http:", "https:", "//"))}
        assert not outside, page


def test_the_package_list_matches_the_locked_versions() -> None:
    listed = {tuple(cell.strip() for cell in line.split("|")[1:3]) for line in PAGE.read_text("utf-8").splitlines() if line.startswith("| ")}
    locked = set(python_versions().items())
    for lock in ("apps/web/package-lock.json", "tests/e2e/package-lock.json"):
        locked |= {(name, info["version"]) for name, info in npm_packages(lock)}
    assert not locked - listed, "run python scripts/third_party.py"
