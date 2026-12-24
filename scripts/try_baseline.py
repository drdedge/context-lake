#!/usr/bin/env python3
"""Run the whole baseline interview on invented data, with no assistant, model or outside account.

It makes a mailbox and folder from fixtures/baseline, counts them, answers every question from a script, checks
the result and prints two proposals: the person's own records, and the parts they offer to their team. With --send it
also gives both to a running lake, using ECL_URL and ECL_TOKEN, and prints a line for each, proposal_id=... review_url=..., where the person approves it.
The team is team-clo-analytics from config/org.example.yaml, so use a token of one of its members.

  python scripts/try_baseline.py
  ECL_URL=http://localhost:8000/ecl ECL_TOKEN=ecl_... python scripts/try_baseline.py --send
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "plugin" / "skills" / "ecl-baseline" / "scripts" / "baseline.py"
DATA = REPO_ROOT / "fixtures" / "baseline"


def _json(name: str) -> dict[str, Any]:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def write_sources(folder: Path) -> str:
    """Make the invented mailbox and files. Returns the listing a connector would give."""
    sources, now = _json("sources.json"), datetime.now(timezone.utc)
    (folder / "mail").mkdir(parents=True)
    for m, item in enumerate(sources["mail"]):
        for n, days in enumerate(item["days_ago"]):
            message = EmailMessage()
            message["From"], message["To"] = item["from"], "Riley Patel <riley.patel@meridian.example>"
            message["Subject"], message["Date"] = item["subject"].format(n=n + 1), format_datetime(now - timedelta(days=days))
            message.set_content(item["body"])
            (folder / "mail" / f"{m}-{n}.eml").write_bytes(message.as_bytes())
    for item in sources["files"]:
        for n, days in enumerate(item["days_ago"]):
            path = folder / "drive" / item["path"].format(n=n + 1)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(item["text"], encoding="utf-8")
            stamp = (now - timedelta(days=days)).timestamp()
            os.utime(path, (stamp, stamp))
    return "\n".join(
        json.dumps({k: v for k, v in item.items() if k != "days_ago"} | {"title": item["title"].format(n=n + 1), "date": (now - timedelta(days=days)).isoformat()})
        for item in sources["listing"] for n, days in enumerate(item["days_ago"])
    )


def baseline(work: Path, *args: str, given: str = "") -> str:
    done = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *args], input=given, env=os.environ | {"ECL_BASELINE_DIR": str(work)},
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    if done.returncode:
        raise SystemExit(f"baseline.py {args[0]} stopped:\n{done.stdout}{done.stderr}")
    return done.stdout


def _put(draft: Any, path: str, value: Any) -> None:
    *parents, last = path.split(".")
    for key in parents:
        draft = draft[int(key)] if isinstance(draft, list) else draft[key]
    if isinstance(draft, list):
        draft[int(last) : int(last) + 1] = [value]
    else:
        draft[last] = value


def interview(work: Path) -> int:
    """Answer each round of questions as the person would, until none are open. Returns the number of rounds."""
    answers, path, rounds = _json("answers.json"), work / "draft.json", 0
    draft = _json("first_draft.json")
    draft["terms"] |= answers["terms"]
    path.write_text(json.dumps(draft), encoding="utf-8")
    while asked := re.findall(r"\[([a-z]+(?::[a-z0-9:-]+)?)\]$", baseline(work, "questions"), re.MULTILINE):
        rounds += 1
        for key in asked:
            if answers.get(key):
                _put(draft, *answers[key])
            if key.startswith("probe:") or not answers.get(key):
                draft["answered"][key] = "asked"
        path.write_text(json.dumps(draft), encoding="utf-8")
        if rounds > 20:
            raise SystemExit(f"The interview does not end: {asked}")
    return rounds


def approved(work: Path, *team: str) -> dict[str, Any]:
    """Show the records, take the code as the person's yes, and return the proposal."""
    shown = baseline(work, "records", *team)
    print(shown)
    return json.loads(baseline(work, "records", *team, "--approved", shown.rsplit("Code: ", 1)[1].strip()))


def run(folder: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """The whole baseline. Returns the person's own proposal, and the one they offer to their team."""
    work = folder / "work"
    listing = write_sources(folder)
    baseline(work, "start", "--own-domain", _json("sources.json")["own_domain"])
    print(baseline(work, "scan", str(folder / "mail")), baseline(work, "scan", str(folder / "drive")), baseline(work, "ingest", given=listing), sep="")
    print(baseline(work, "summary"))
    print(f"Interview: {interview(work)} rounds of questions\n")
    baseline(work, "check")
    mine = approved(work)
    team = approved(work, "--team", "team-clo-analytics", "--team-name", "CLO Analytics")
    baseline(work, "finish")
    assert not work.exists()
    return mine, team


def send(proposal: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        os.environ["ECL_URL"].rstrip("/") + "/agent/v1/proposals", data=json.dumps(proposal).encode(), method="POST",
        headers={"Authorization": f"Bearer {os.environ['ECL_TOKEN']}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the baseline interview on invented data.")
    parser.add_argument("--send", action="store_true", help="give the proposals to the lake at ECL_URL, using ECL_TOKEN")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        proposals = run(Path(folder))
    refused = False
    for proposal in proposals if args.send else ():
        answer = send(proposal)
        for item in answer["items"]:
            print(item["key"], item["status"], *(item.get("reasons") or []))
            refused |= item["status"] == "refused"
        print(f"proposal_id={answer['proposal_id']} review_url={answer['review_url']}\n")
    return int(refused)


if __name__ == "__main__":
    raise SystemExit(main())
