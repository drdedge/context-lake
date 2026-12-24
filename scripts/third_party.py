"""Write docs/third-party.md: every outside package, its version, its licence and where it is used.

Run it after changing constraints.txt or a package-lock.json, in the environment the tests use. The versions come from
those files and the licences from the packages themselves.
"""

from __future__ import annotations

import json
import re
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "third-party.md"
CORE, ENTRA, POSTGRES, TESTS = "the image", "`signin-entra` only", "`postgres` only", "tests only"


def python_versions() -> dict[str, str]:
    lines = (ROOT / "constraints.txt").read_text("utf-8").splitlines()
    return {m[1]: m[2] for line in lines if (m := re.match(r"([\w.-]+)==([^\s;]+)", line))}


def _key(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _needs(name: str, extras: frozenset[str], seen: set[tuple[str, frozenset[str]]]) -> None:
    """Every package that ``name`` pulls in on this machine, itself included."""
    from packaging.requirements import Requirement

    if (_key(name), extras) in seen:
        return
    try:
        requires = distribution(name).requires or []
    except PackageNotFoundError:  # for another system, such as pywin32
        return
    seen.add((_key(name), extras))
    for text in requires:
        need = Requirement(text)
        if need.marker is None or any(need.marker.evaluate({"extra": e}) for e in extras | {""}):
            _needs(need.name, frozenset(need.extras), seen)


def _reach(*extras: str) -> set[str]:
    seen: set[tuple[str, frozenset[str]]] = set()
    _needs("enterprise-context-lake", frozenset(extras), seen)
    return {name for name, _ in seen}


def _licence(name: str) -> str:
    try:
        meta = distribution(name).metadata
    except PackageNotFoundError:
        return "not installed here (another system)"
    if meta.get("License-Expression"):
        return meta["License-Expression"]
    named = [c.split(" :: ")[-1] for c in meta.get_all("Classifier") or [] if c.startswith("License ::") and c != "License :: OSI Approved"]
    short = (meta.get("License") or "").strip().splitlines()
    return ", ".join(named) or (short[0] if short and len(short[0]) < 60 else "see the package")


def python_rows() -> list[str]:
    core, entra, postgres = _reach(), _reach("signin-entra"), _reach("postgres")
    rows = []
    for name, version in python_versions().items():
        key = _key(name)
        where = CORE if key in core else ENTRA if key in entra else POSTGRES if key in postgres else TESTS
        licence = _licence(name)
        if licence.startswith("not installed"):
            where = "not in the image"
        rows.append(f"| {name} | {version} | {licence} | {where} |")
    return rows


def npm_packages(lock: str) -> list[tuple[str, dict]]:
    packages = json.loads((ROOT / lock).read_text("utf-8"))["packages"]
    return [(path.split("node_modules/")[-1], info) for path, info in packages.items() if path]


def npm_rows() -> list[str]:
    rows = set()
    for lock, dev in (("apps/web/package-lock.json", "build and tests only"), ("tests/e2e/package-lock.json", "tests only")):
        for name, info in npm_packages(lock):
            rows.add(f"| {name} | {info['version']} | {info.get('license', 'see the package')} | {dev if info.get('dev') else 'the web app'} |")
    return sorted(rows, key=str.lower)


def main() -> None:
    head = "| Package | Version | Licence | Where |\n|---|---|---|---|\n"
    PAGE.write_text(
        "# Third-party packages\n\n"
        "Written by `python scripts/third_party.py`; do not edit by hand. The licence is what each package says about itself. "
        "What the base images bring (Debian, Python and Node) is not listed: scan the built image for that. "
        "The hosted agents need no packages, unless you add the optional `anthropic` library.\n\n"
        "## Files kept in this repository\n\n" + head
        + "| swagger-ui-dist | 5.36.0 | Apache-2.0 | the image, for `/docs` |\n"
        "| English word list | see its licence file | [its own terms](../tests/fixtures/english-words.LICENSE.txt) | tests only |\n\n"
        "## Installed with the operating system\n\n" + head
        + "| ripgrep | from the base image or Debian | MIT or Unlicense | the image |\n\n"
        "## Python\n\n" + head + "\n".join(python_rows()) + "\n\n## JavaScript\n\n" + head + "\n".join(npm_rows()) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"Wrote {PAGE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
