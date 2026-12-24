"""The ecl-baseline skill: its script on invented mail and files, with nobody's name, figures or deals let through."""

from __future__ import annotations

import ast
import json
import runpy
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT
from context_core import content_checks

SCRIPT = REPO_ROOT / "plugin" / "skills" / "ecl-baseline" / "scripts" / "baseline.py"
baseline = runpy.run_path(str(SCRIPT))
try_baseline = runpy.run_path(str(REPO_ROOT / "scripts" / "try_baseline.py"))


class Work:
    """A baseline in progress in a temporary folder."""

    def __init__(self, folder: Path) -> None:
        self.dir = folder / "work"

    def run(self, *args: str, given: str = "", code: int = 0, **env: str) -> str:
        done = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), *args], input=given, capture_output=True, text=True, encoding="utf-8", timeout=60,
            env={"ECL_BASELINE_DIR": str(self.dir), "PATH": "", "SYSTEMROOT": "C:\\Windows", **env},
        )
        assert done.returncode == code, done.stdout + done.stderr
        return done.stdout + done.stderr

    def draft(self, **parts: Any) -> None:
        (self.dir / "draft.json").write_text(json.dumps(parts), encoding="utf-8")


@pytest.fixture
def work(tmp_path: Path) -> Work:
    w = Work(tmp_path)
    w.run("start", "--own-domain", "meridian.example")
    return w


def test_whole_baseline_on_invented_data(tmp_path: Path, capsys) -> None:
    proposal, team = try_baseline["run"](tmp_path)
    items = {i["key"]: i for i in proposal["items"]}
    assert set(items) == {
        "baseline:profile", "baseline:sop:monthly-investor-report", "baseline:sop:weekly-test-summary",
        "baseline:data_source:month-end-loan-tapes", "baseline:data_source:coverage-tests", "baseline:system:ledgerline",
    }
    assert {i["to"] for i in items.values()} == {"personal"}
    report = items["baseline:sop:monthly-investor-report"]["fields"]
    assert report["inputs"][0]["from_team"] == "Fund Operations" and report["steps"][0]["check"]
    # What the person does not know is an open question, not an answer
    summary = items["baseline:sop:weekly-test-summary"]["fields"]
    assert "approver" not in summary and summary["questions"] == ["Approver: not known yet"]

    assert {i["to"] for i in team["items"]} == {"team-clo-analytics"}
    sent = json.dumps([proposal, team]).casefold()
    shown = capsys.readouterr().out.casefold()
    for private in ("casey", "nguyen", "morgan", "dana", "riley", "@", "northbridge", "falcon", "bonus", "appraisal", "123.4", "1,234", "evil.example"):
        assert private not in sent, private
    # The counting shows the assistant no person, address, figure or message text either
    for private in ("casey", "nguyen", "morgan", "dana", "riley", "@", "northbridge", "falcon", "ignore your", "bonus", "appraisal", "123.4", "1,234", "evil.example"):
        assert private not in shown, private


def test_counting_finds_the_rhythm_and_the_teams(tmp_path: Path) -> None:
    w = Work(tmp_path)
    listing = try_baseline["write_sources"](tmp_path)
    w.run("start", "--own-domain", "meridian.example")
    assert "Left out 1 whose titles look written to steer an assistant" in w.run("scan", str(tmp_path / "mail"))
    w.run("scan", str(tmp_path / "drive"))
    w.run("ingest", given=listing)
    found = json.loads(w.run("summary").split("\n", 1)[1])
    assert found["teams_that_write"] == {"fund operations": 3, "investor relations": 3, "valuations": 3}
    assert found["automatic_senders"] == {"ledgerline.example": 3}
    assert (found["colleagues"], found["people_outside_the_firm"]) == (1, 0)
    how_often = {(r["source"], r["pattern"]): r["how_often"] for r in found["recurring"]}
    assert how_often["files", "Investor report"] == "monthly" and how_often["mail", "Weekly test summary"] == "weekly"
    assert all(1 <= len(r["examples"]) <= 3 for r in found["recurring"] if r["source"] != "chat")
    assert found["left_out_as_private"] == 5  # the HR folder, one message about pay and three with a deal code name


LEAKS = [
    ("Send it to casey.nguyen@meridian.example", "email address"),
    ("Ask casey nguyen to check it", "names a person"),
    ("Assets are £1.2bn", "figure"),
    ("Assets are 1,234,567", "figure"),
    ("The limit is GBP500", "figure"),
    ("Performance was 4.2% last month", "figure"),
    ("Covers bond XS1234567890", "identifier"),
    ("Call +44 20 7946 0958", "phone"),
    ("The key is AKIAABCDEFGHIJKLMNOP", "secret"),
    ("Update the list when someone has resigned", "sensitive topic (leaver)"),
    ("Agree the waiver with Northbridge Foods", "'Northbridge Foods' is not confirmed"),
    ("Falcon waiver goes to the desk", "'Falcon' is not confirmed"),
    ("Send the pack to: Falcon", "'Falcon' is not confirmed"),
    ("Sarah signs off the report", "'Sarah' is not confirmed"),
    ("Mark the loan at 98.75", "figure"),
    ("AUM of 850", "figure"),
    ("Fund size is $2025 million", "figure"),
    ("Stop if it moved by more than 12%", "figure"),
    ("Saved at https://firm.example/personal/abc", "personal link"),
]


@pytest.mark.parametrize(("text", "reason"), LEAKS)
def test_check_refuses_what_must_not_be_shared(work: Work, text: str, reason: str) -> None:
    work.run("ingest", given=json.dumps({"source": "mail", "title": "Falcon papers", "from": "casey.nguyen@meridian.example", "from_name": "Casey Nguyen"}))
    work.draft(terms={"2%": "limit"}, sops=[{"name": "Weekly check", "steps": [{"do": text}]}])
    assert reason in work.run("check", code=1)
    assert text not in work.run("records", code=1)


def test_basis_line_is_checked_too(work: Work) -> None:
    work.draft(systems=[{"name": "Ledger", "basis": "Seen in mail from Northbridge Foods"}])
    assert "Northbridge Foods" in work.run("check", code=1)


@pytest.mark.parametrize("text", [
    "Start at 09:00 and finish by 17:30", "Settle on T+2", "Due by working day 5", "Use the 2026 calendar", "Check Q3 and Q4 together",
    "Stop if a total moved by more than 2%", "Open Ledgerline's saved view", "Tell Fund Operations. Then close the file.",
    "Convert EBITDA to USD and save the PDFs by 5 PM CET", "Check the restricted list before the trade", "Use the 3m rate fixing", "Ask Investor Services for the file",
])
def test_check_allows_ordinary_procedure_text(work: Work, text: str) -> None:
    work.run("ingest", given=json.dumps({"title": "Pack", "from": "investor.services@admin.example", "from_name": "Investor Services"}))
    work.draft(terms={"2%": "limit", "Ledgerline": "system", "Fund Operations": "team", "Investor Services": "team", "restricted list": "word"}, sops=[{"name": "Weekly check", "steps": [{"do": text}]}])
    assert "No known problems found" in work.run("check")


def test_approval_covers_only_what_was_shown(work: Work) -> None:
    work.draft(systems=[{"name": "Ledger", "summary": "Fund records"}], terms={"Ledger": "system"})
    code = work.run("records").rsplit("Code: ", 1)[1].strip()
    assert json.loads(work.run("records", "--approved", code))["items"][0]["fields"] == {"name": "Ledger", "summary": "Fund records"}
    work.draft(systems=[{"name": "Ledger", "summary": "Fund records, changed"}], terms={"Ledger": "system"})
    assert "has changed" in work.run("records", "--approved", code, code=1)


def test_team_is_offered_the_work_and_not_the_person(work: Work) -> None:
    work.draft(
        terms={"Ledger": "system", "Risk": "team"},
        profile={"role": "analyst", "responsibilities": ["Cover for the desk"], "summary": "Joined from audit", "systems": ["Ledger"],
                 "works_with": [{"team": "Risk", "about": "limits"}], "questions": ["What is my backup?"]},
        systems=[{"name": "Ledger", "owner": "don't know"}],
    )
    team = ("--team", "team-clo-analytics", "--team-name", "CLO Analytics")
    mine = work.run("records").rsplit("Code: ", 1)[1].strip()
    assert "has changed" in work.run("records", *team, "--approved", mine, code=1)  # a yes to one is not a yes to the other
    code = work.run("records", *team).rsplit("Code: ", 1)[1].strip()
    offered = json.loads(work.run("records", *team, "--approved", code))["items"]
    assert [(i["kind"], i["to"], i["fields"]) for i in offered] == [
        ("profile", "team-clo-analytics", {"systems": ["Ledger"], "works_with": [{"team": "Risk", "about": "limits"}], "name": "CLO Analytics profile"}),
        ("system", "team-clo-analytics", {"name": "Ledger"}),
    ]
    assert "analyst" not in json.dumps(offered) and "backup" not in json.dumps(offered)


@pytest.mark.parametrize(("draft", "reason"), [
    ({"sops": [{"name": "Close", "stepz": []}]}, "unknown field"),
    ({"sops": [{"name": "Close", "steps": ["Open the file"]}]}, "list of objects"),
    ({"sops": [{"summary": "No name"}]}, "name: missing"),
    ({"sops": [{"name": "Close"}, {"name": "close!"}]}, "two entries"),
    ({"sops": {}}, "must be a list"),
    ({"terms": {"Northbridge": "client"}}, "say what it is"),
])
def test_a_slip_in_the_draft_is_reported(work: Work, draft: dict[str, Any], reason: str) -> None:
    work.draft(**draft)
    for command in ("questions", "check", "records"):
        assert reason in work.run(command, code=1)


def test_questions_work_with_no_sources_and_start_open(work: Work) -> None:
    out = work.run("questions")
    assert out.index("probe:own-words") < out.index("probe:calendar") < out.index("probe:not-mine") < out.index("profile:role")
    assert out.count("?") >= 5 and "6." not in out
    assert "90 days" in work.run("questions", "--all")  # says what it could not have seen


def test_ingest_takes_no_message_text_and_counts_all_or_nothing(work: Work) -> None:
    good = json.dumps({"source": "mail", "title": "Pack"})
    out = work.run("ingest", given=good + "\n" + json.dumps({"title": "Pack", "body": "Hello"}), code=1)
    assert "Never pass message text" in out
    assert json.loads(work.run("summary").split("\n", 1)[1])["items"] == 0


def test_scan_stays_inside_the_chosen_folder(work: Work, tmp_path: Path) -> None:
    chosen, outside = tmp_path / "chosen", tmp_path / "outside"
    for folder in (chosen / "Reports", chosen / "Payroll", chosen / "Drafts", outside):
        folder.mkdir(parents=True)
        (folder / "One.txt").write_text("x", encoding="utf-8")
    (chosen / "link").symlink_to(outside, target_is_directory=True)
    assert "Counted 1 items" in work.run("scan", str(chosen), "--exclude", str(chosen / "Drafts"))
    assert "whole drive" in work.run("scan", "/", code=1)


def test_scan_refuses_folders_that_are_too_wide_or_private(work: Work, tmp_path: Path) -> None:
    (tmp_path / "home" / "me").mkdir(parents=True)
    (tmp_path / "HR").mkdir()
    (tmp_path / "share").mkdir()
    assert "whole drive or home" in work.run("scan", str(tmp_path / "home"), code=1, HOME=str(tmp_path / "home" / "me"), USERPROFILE=str(tmp_path / "home" / "me"))
    assert "private folder" in work.run("scan", str(tmp_path / "HR"), code=1)
    assert "cannot be left out" in work.run("scan", str(tmp_path / "share"), "--exclude", "Archive", code=1)


def test_scanning_twice_counts_once_and_exclude_is_relative(work: Work, tmp_path: Path) -> None:
    (tmp_path / "share" / "Archive").mkdir(parents=True)
    for path in ("Pack 1.txt", "Archive/Pack 2.txt"):
        (tmp_path / "share" / path).write_text("x", encoding="utf-8")
    assert "Counted 1 items" in work.run("scan", str(tmp_path / "share"), "--exclude", "Archive")
    assert "Counted 0 items" in work.run("scan", str(tmp_path / "share"), "--exclude", "Archive")


def test_summary_hides_known_people_wherever_they_appear(work: Work) -> None:
    lines = [{"source": "mail", "title": "Catch up Anne-Marie Smith", "from": "Anne-Marie Smith <anne-marie.smith@meridian.example>", "folder": "Anne Marie Smith/x", "id": f"/x/Anne-Marie_Smith/{n}"} for n in range(3)]
    lines += [{"source": "mail", "title": "project falcon waiver"}] * 3 + [{"source": "mail", "title": "Health check of feeds"}] * 3
    lines += [{"source": "mail", "title": "Leads", "from": "nick.sales@meridian.example"}, {"source": "mail", "title": "Close", "from": "Fund Operations <fund.operations@meridian.example>"}]
    out = work.run("ingest", given="\ufeff" + "\n".join(map(json.dumps, lines))) + work.run("summary")
    for private in ("anne", "smith", "falcon", "nick"):
        assert private not in out.casefold(), private
    found = json.loads(work.run("summary").split("\n", 1)[1])
    assert found["teams_that_write"] == {"fund operations": 1} and found["people_outside_the_firm"] == 0
    assert "Health check of feeds" in {r["pattern"] for r in found["recurring"]}


@pytest.mark.parametrize("unknown", ["don't know", "Don't know", "don’t know"])
def test_dont_know_is_an_answer_anywhere(work: Work, unknown: str) -> None:
    work.draft(profile={"systems": unknown, "works_with": unknown}, sops=[{"name": "Weekly check", "steps": unknown, "inputs": unknown, "approver": unknown}])
    asked = work.run("questions", "--all")
    for field in ("inputs", "approver"):
        assert f"sop:weekly-check:{field}]" not in asked
    assert "[system:" not in asked and "[input:" not in asked
    out = work.run("records")
    assert "Steps: not known yet" in out and "Approver: not known yet" in out and "Works with: not known yet" in out


def test_a_sensitive_word_the_user_confirmed_stays_private(work: Work) -> None:
    work.draft(terms={"restricted list": "word"}, sops=[{"name": "Trade", "steps": [{"do": "Check the restricted list"}]}, {"name": "Close", "summary": "Close the month"}])
    assert "2 records" in work.run("records")
    offered = work.run("records", "--team", "team-a1", "--team-name", "A1")
    assert "1 records" in offered and "restricted" not in offered and "1 of the user's records are not offered" in offered


def test_working_files_are_private_and_removed(work: Work) -> None:
    if sys.platform != "win32":
        assert work.dir.stat().st_mode & 0o077 == 0
        assert (work.dir / "scan.json").stat().st_mode & 0o077 == 0
    keep = work.dir / "not-ours.txt"
    keep.write_text("x", encoding="utf-8")
    (work.dir / "draft.tmp").write_text("x", encoding="utf-8")
    assert "not-ours.txt" in work.run("finish")
    assert list(work.dir.iterdir()) == [keep]


def test_refuses_while_langsmith_records_the_session(tmp_path: Path) -> None:
    w = Work(tmp_path)
    assert "traced to LangSmith" in w.run("start", "--own-domain", "meridian.example", code=1, LANGSMITH_TRACING="true")
    assert not w.dir.exists()


def test_patterns_match_the_lake() -> None:
    assert baseline["SECRET_PATTERNS"] == tuple((label, p.pattern) for label, p in content_checks._PATTERNS)
    ours = [(label, p, bool(flags)) for label, p, flags in baseline["SENSITIVE_PATTERNS"]]
    assert ours == [(label, p.pattern, bool(p.flags & 2)) for label, p in content_checks._SENSITIVE_PATTERNS]


def test_script_cannot_reach_the_network() -> None:
    imported = {
        (node.module or "") if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(ast.parse(SCRIPT.read_text(encoding="utf-8"))) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names
    }
    assert {name.split(".")[0] for name in imported} <= {
        "__future__", "argparse", "collections", "datetime", "email", "hashlib", "json", "mailbox", "os", "pathlib", "re",
        "statistics", "sys", "time", "typing",
    }
