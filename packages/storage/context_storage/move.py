"""Moves a lake from one database to another (runbook 09).

    python -m context_storage.move --to context_storage.postgres_store:create

``--from`` defaults to SQLite. Each side is named the way ``ECL_STORAGE`` names it and reads its own settings from
the environment (``CONTEXT_LAKE_DB``, ``ECL_POSTGRES_URL``). Stop the lake first. The old database is brought up to
this version's tables, as starting the lake would do, and otherwise only read. The new one must be empty, and nothing
is kept in it unless every row arrives unchanged.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from collections.abc import Callable, Mapping
from importlib import import_module
from pathlib import Path
from typing import Any

from context_core.policy import PolicyEngine
from context_core.ports import Storage, TransferPort

SQLITE = "context_storage.sqlite_store:create"


class MoveError(RuntimeError):
    """The move stopped. The new database holds nothing from it."""


class _Tally:
    """Counts rows and adds up their hashes, so two copies can be compared whatever order they come in."""

    def __init__(self) -> None:
        self.rows = 0
        self.total = 0

    def add(self, rows: list[dict[str, Any]]) -> None:
        for row in rows:
            text = json.dumps(row, sort_keys=True, ensure_ascii=False)
            self.total = (self.total + int.from_bytes(hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest())) % (1 << 256)
        self.rows += len(rows)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Tally) and (self.rows, self.total) == (other.rows, other.total)


async def _tally(transfer: TransferPort, table: str) -> _Tally:
    tally = _Tally()
    async for rows in transfer.read(table):
        tally.add(rows)
    return tally


async def move(source: TransferPort, target: TransferPort, *, say: Callable[[str], None] = lambda _line: None) -> dict[str, int]:
    """Copy every table and return the number of rows in each."""
    if set(source.tables) != set(target.tables):
        raise MoveError("The two databases do not hold the same tables; use one version of the lake for both")
    if used := await target.used_tables():
        raise MoveError(f"The new database is not empty (it has rows in {', '.join(used)}); start with an empty one")
    held = set(await source.used_tables())
    if held & {"entities", "claims"} and "vc_record_versions" not in held:
        raise MoveError("The old lake has records but no history. On SQLite, its .versions.sqlite3 file must be beside it")
    try:
        return await _copy(source, target, say)
    except BaseException as exc:
        async with target.replace_all():
            pass  # keep nothing that was not checked
        if isinstance(exc, MoveError) or not isinstance(exc, Exception):
            raise
        # A database error can quote the row it stopped at, which may be someone's private note.
        raise MoveError(f"a database error stopped it ({type(exc).__name__})") from None


async def _copy(source: TransferPort, target: TransferPort, say: Callable[[str], None]) -> dict[str, int]:
    copied: dict[str, _Tally] = {}
    with source.hold():
        async with target.replace_all() as write:
            for table in source.tables:
                copied[table] = _Tally()
                async for rows in source.read(table):
                    copied[table].add(rows)
                    try:
                        await write(table, rows)
                    except Exception as exc:
                        raise MoveError(f"the new database refused rows of {table} ({type(exc).__name__})") from None
                say(f"{table}: {copied[table].rows}")
    for table in target.tables:
        if await _tally(target, table) != copied[table]:
            raise MoveError(f"{table} did not arrive unchanged")
    return {t: n.rows for t, n in copied.items()}


def _open(spec: str, env: Mapping[str, str]) -> Storage:
    module, _, name = spec.partition(":")
    return getattr(import_module(module), name or "create")(env, policy=PolicyEngine(), repo_root=Path.cwd())


async def _run(source_spec: str, target_spec: str, env: Mapping[str, str]) -> None:
    if source_spec == target_spec:
        raise MoveError("--from and --to name the same database")
    db_path = (env.get("CONTEXT_LAKE_DB") or "").strip()
    if source_spec == SQLITE and not Path(db_path).is_file():
        raise MoveError("CONTEXT_LAKE_DB must name the SQLite file to move from")
    if target_spec == SQLITE and db_path in ("", ":memory:"):
        raise MoveError("CONTEXT_LAKE_DB must name the SQLite file to move to")
    opened: list[Storage] = []
    try:
        for spec in (source_spec, target_spec):
            opened.append(_open(spec, env))
        source, target = (s.transfer for s in opened)
        if source is None or target is None:
            raise MoveError("one of these databases does not support moving (it has no TransferPort)")
        counts = await move(source, target, say=print)
    finally:
        for storage in opened:
            await storage.store.close()
            storage.ledger.close()
    print(f"Moved {sum(counts.values())} rows and checked each one. Start the lake with ECL_STORAGE={target_spec}")


def main(argv: list[str] | None = None) -> int:
    args = argparse.ArgumentParser(prog="python -m context_storage.move", description="Move a lake to another database.")
    args.add_argument("--from", dest="source", default=SQLITE, metavar="MODULE:FUNCTION")
    args.add_argument("--to", dest="target", required=True, metavar="MODULE:FUNCTION")
    chosen = args.parse_args(argv)
    try:
        asyncio.run(_run(chosen.source, chosen.target, os.environ))
    except MoveError as exc:
        print(f"Not moved: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
