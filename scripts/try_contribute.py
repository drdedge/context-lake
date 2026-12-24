#!/usr/bin/env python3
"""Run two regular sweeps on invented data, with no assistant, model or outside account.

The first is done with the person: they answer questions, confirm the names and read every record. The second runs a week
later with nobody there: it shows only what is new, sends what passes every check and keeps the rest back. It prints
the three proposals. With --send it also gives them to a running lake, using ECL_URL and ECL_TOKEN.
The team is team-clo-analytics from config/org.example.yaml, so use a token of one of its members.

  python scripts/try_contribute.py
  ECL_URL=http://localhost:8000/ecl ECL_TOKEN=ecl_... python scripts/try_contribute.py --send
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import try_baseline

SCRIPT = try_baseline.REPO_ROOT / "plugin" / "skills" / "ecl-contribute" / "scripts" / "contribute.py"


def contribute(keep: Path, *args: str, given: str = "") -> str:
    done = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *args], input=given, env=os.environ | {"ECL_CONTRIBUTE_DIR": str(keep)},
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    if done.returncode:
        raise SystemExit(f"contribute.py {args[0]} stopped:\n{done.stdout}{done.stderr}")
    return done.stdout


def listing(rows: list[dict[str, Any]]) -> str:
    """What a connector would give for these invented messages."""
    now = datetime.now(timezone.utc)
    return "\n".join(
        json.dumps({k: v for k, v in row.items() if k != "days_ago"} | {"title": row["title"].format(n=n + 1), "date": (now - timedelta(days=days)).isoformat()})
        for row in rows for n, days in enumerate(row["days_ago"])
    )


def write_tasks(folder: Path, later: dict[str, Any]) -> list[str]:
    """Logs of two invented tasks, one of Claude Code and one of Codex."""
    folders = []
    for name in ("claude_task", "codex_task"):
        path = folder / name / "2026" / "task.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text("\n".join(json.dumps(row) for row in later[name]), encoding="utf-8")
        folders.append(str(folder / name))
    return folders


def first_sweep(folder: Path, keep: Path) -> dict[str, Any]:
    """With the person there. Returns the proposal they approved."""
    chats = try_baseline.write_sources(folder)
    contribute(keep, "setup", "--own-domain", "meridian.example", "--source", "sent mail", "--source", "the tapes folder", "--leave-out", "HR", "--apps", "--team", "team-clo-analytics", "--team-name", "CLO Analytics")
    contribute(keep, "begin")
    contribute(keep, "scan", str(folder / "mail"))
    contribute(keep, "scan", str(folder / "drive"))
    contribute(keep, "ingest", given=chats)
    print(contribute(keep, "summary"))
    try_baseline.interview(keep / "sweep")
    contribute(keep, "check")
    shown = contribute(keep, "records")
    proposal = json.loads(contribute(keep, "records", "--approved", shown.rsplit("Code: ", 1)[1].strip()))
    contribute(keep, "done", "--sent", "prop-first")
    return proposal


def second_sweep(folder: Path, keep: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """With nobody there. Returns the person's own proposal, and the one for their team."""
    later = json.loads((try_baseline.DATA / "later.json").read_text(encoding="utf-8"))
    contribute(keep, "schedule", "weekly")
    contribute(keep, "begin", "--unattended", "--last", "answered")
    contribute(keep, "scan", str(folder / "mail"))
    contribute(keep, "scan", str(folder / "drive"))
    contribute(keep, "ingest", given=listing([*json.loads((try_baseline.DATA / "sources.json").read_text(encoding="utf-8"))["listing"], *later["listing"]]))
    print(contribute(keep, "apps", *write_tasks(folder / "tasks", later)))
    print(contribute(keep, "summary"))
    path = keep / "sweep" / "draft.json"
    draft = json.loads(path.read_text(encoding="utf-8")) | later["draft"]
    draft["terms"] |= {"Quillbase": "system", "Morgan Vale": "team"}  # an assistant that tries to confirm names itself
    path.write_text(json.dumps(draft), encoding="utf-8")
    mine = json.loads(contribute(keep, "records", "--unattended"))
    team = json.loads(contribute(keep, "records", "--unattended", "--team"))
    print(contribute(keep, "done"))
    return mine, team


def main() -> int:
    parser = argparse.ArgumentParser(description="Run two regular sweeps on invented data.")
    parser.add_argument("--send", action="store_true", help="give the proposals to the lake at ECL_URL, using ECL_TOKEN")
    args = parser.parse_args()
    refused = False
    with tempfile.TemporaryDirectory() as name:
        folder, keep = Path(name), Path(name) / "kept"
        proposals = [first_sweep(folder, keep), *second_sweep(folder, keep)]
        print(contribute(keep, "status"))
        contribute(keep, "forget")
        assert not keep.exists()
    for proposal in proposals:
        print(json.dumps(proposal, indent=2, ensure_ascii=False))
        if args.send:
            answer = try_baseline.send(proposal)
            refused |= any(item["status"] == "refused" for item in answer["items"])
            print(*(f"{item['key']} {item['status']} {' '.join(item.get('reasons') or [])}" for item in answer["items"]), sep="\n")
            print(f"proposal_id={answer['proposal_id']} review_url={answer['review_url']}\n")
    return int(refused)


if __name__ == "__main__":
    raise SystemExit(main())
