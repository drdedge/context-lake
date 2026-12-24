"""Check the hierarchies in an organisation file before deploying it (ADR-018).

    python -m context_api.hierarchies check config/org.yaml             # the file on its own
    python -m context_api.hierarchies check config/org.yaml --lake      # and what it would change in the lake

``--lake`` reads the SQLite file named by CONTEXT_LAKE_DB. It works on a copy, so nothing in the lake changes
and the lake can keep running.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import yaml

from context_core.hierarchies import Hierarchies, Plan
from context_core.org import FIRM_STEWARD_GROUP, OrgDirectory

from context_api.bootstrap import open_copy


def outline(found: Hierarchies) -> list[str]:
    out = []
    for h in found.trees.values():
        nodes = [n for n in found.nodes.values() if n.hierarchy == h.id]
        out.append(f"{h.label} ({h.id}): {sum(not n.retired for n in nodes)} topics, {sum(n.retired for n in nodes)} retired")
    return out


async def plan_for(found: Hierarchies, lake: Path) -> Plan:
    with open_copy(lake) as storage:
        try:
            await storage.store.initialize()
            topics, filed = await storage.store.topics_in_use()
            viewed = {r["target_id"] for r in await storage.store.list_viewer_assignments() if r["target_type"] == "topic"}
        finally:
            await storage.store.close()
            storage.ledger.close()
    return found.plan(topics, filed=filed, viewed=viewed, owner_group=FIRM_STEWARD_GROUP)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m context_api.hierarchies", description="Check the firm's hierarchies.")
    check = parser.add_subparsers(dest="command", required=True).add_parser("check", help="check an organisation file")
    check.add_argument("file", type=Path)
    check.add_argument("--lake", action="store_true", help="also compare it with the lake in CONTEXT_LAKE_DB")
    args = parser.parse_args(argv)
    try:
        org = OrgDirectory.load(args.file)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"{args.file} cannot be used. {exc}", file=sys.stderr)
        return 1
    for warning in org.warnings:
        print(f"Check: {warning}")
    if org.hierarchies is None:
        print("This file has no hierarchies. Topics are made in the app.")
        return 0
    print("\n".join(outline(org.hierarchies)))
    for warning in org.hierarchies.warnings:
        print(f"Note: {warning}")
    print("Everyone in the firm can read these names, public side included. Do not name a topic after a private-side deal.")
    if args.lake:
        lake = Path(os.environ.get("CONTEXT_LAKE_DB") or "")
        if not lake.is_file():
            if os.environ.get("CONTEXT_LAKE_DB"):
                print("There is no lake yet, so there is nothing to compare with. The file is fine.")
                return 0
            print("CONTEXT_LAKE_DB does not name a SQLite file", file=sys.stderr)
            return 1
        plan = asyncio.run(plan_for(org.hierarchies, lake))
        print("\nOn the next start:" if plan.changes else "\nNothing would change in the lake.")
        print("\n".join(f"- {c}" for c in plan.changes))
        if plan.problems:
            print("\nThe lake would not start:\n" + "\n".join(f"- {p}" for p in plan.problems), file=sys.stderr)
            return 1
    print("The file is fine.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
