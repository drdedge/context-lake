"""The ecl-contribute skill on invented data: only what is new is shown, and nobody's absence lets a name through."""

from __future__ import annotations

import ast
import json
import runpy
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "plugin" / "skills" / "ecl-contribute" / "scripts" / "contribute.py"
SECRETS = ("falcon", "vale", "5,000,000", "waiver", "northbridge")


class Sweep:
    """One person's settings and sweeps in a temporary folder."""

    def __init__(self, folder: Path) -> None:
        self.keep, self.sources = folder / "kept", folder / "sources"
        self.sources.mkdir()

    def run(self, *args: str, given: str = "", code: int = 0, **env: str) -> str:
        done = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), *args], input=given, capture_output=True, text=True, encoding="utf-8", timeout=60,
            env={"ECL_CONTRIBUTE_DIR": str(self.keep), "PATH": "", "SYSTEMROOT": "C:\\Windows", "HOME": str(self.sources), **env},
        )
        assert done.returncode == code, done.stdout + done.stderr
        return done.stdout if not code else done.stdout + done.stderr

    def draft(self, **parts: Any) -> None:
        path = self.keep / "sweep" / "draft.json"
        path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | parts), encoding="utf-8")

    def read(self, name: str) -> dict[str, Any]:
        return json.loads((self.keep / name).read_text(encoding="utf-8"))

    def confirm(self, **terms: str) -> None:
        """Names the person agreed to in an earlier sweep."""
        (self.keep / "settings.json").write_text(json.dumps(self.read("settings.json") | {"terms": terms}), encoding="utf-8")


@pytest.fixture
def sweep(tmp_path: Path) -> Sweep:
    s = Sweep(tmp_path)
    s.run("setup", "--own-domain", "meridian.example", "--source", "sent mail", "--apps", "--team", "team-clo-analytics", "--team-name", "CLO Analytics")
    s.run("schedule", "weekly")
    s.run("begin")
    return s


def test_two_sweeps_on_invented_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.syspath_prepend(str(REPO_ROOT / "scripts"))
    demo = runpy.run_path(str(REPO_ROOT / "scripts" / "try_contribute.py"))
    keep = tmp_path / "kept"
    first = demo["first_sweep"](tmp_path, keep)
    assert len(first["items"]) == 6
    capsys.readouterr()
    mine, team = demo["second_sweep"](tmp_path, keep)
    shown = capsys.readouterr().out
    assert "Weekly funding forecast" in shown and "Weekly test summary" not in shown  # only what is new
    # Names confirmed the first time still count. Names the assistant added to the draft itself do not.
    assert [i["title"] for i in mine["items"]] == ["Weekly funding forecast"] and mine["items"][0]["to"] == "personal"
    assert [i["to"] for i in team["items"]] == ["team-clo-analytics"]
    assert "Not confirmed by you" in mine["items"][0]["evidence"] and "Nobody has checked it" in mine["reason"]
    sent = json.dumps([mine, team]).lower()
    assert not [s for s in (*SECRETS, "quillbase") if s in sent]
    held = {h["record"]["name"]: h["why"] for h in json.loads((keep / "held.json").read_text(encoding="utf-8"))["held"]}
    assert set(held) == {"Quillbase", "Waiver replies", "Cash balances"} and "'Morgan Vale' is not confirmed" in held["Waiver replies"]
    assert not (keep / "sweep" / "scan.json").exists()


def test_what_is_kept_between_sweeps_is_private_and_holds_no_titles(sweep: Sweep) -> None:
    rows = [{"source": "chat", "title": f"Rate reset note {n}", "from": "treasury@meridian.example", "from_name": "Treasury", "date": f"2026-12-{n:02}T09:00:00Z"} for n in (1, 8, 15)]
    sweep.run("ingest", given="\n".join(map(json.dumps, rows)))
    out = sweep.run("summary")
    assert "Rate reset note" in out
    sweep.run("done")
    kept = (sweep.keep / "settings.json").read_text(encoding="utf-8")
    assert sweep.read("settings.json")["seen"] and "reset" not in kept.lower() and "treasury" not in kept.lower()
    if sys.platform != "win32":
        assert stat.S_IMODE((sweep.keep / "settings.json").stat().st_mode) == 0o600
    sweep.run("forget")
    assert not sweep.keep.exists()


def test_apps_come_from_tool_names_and_nothing_else(sweep: Sweep) -> None:
    later = json.loads((REPO_ROOT / "fixtures/baseline/later.json").read_text(encoding="utf-8"))
    for where, rows in ((".claude/projects/p", later["claude_task"]), (".codex/sessions/2026", later["codex_task"])):
        (sweep.sources / where).mkdir(parents=True)
        (sweep.sources / where / "t.jsonl").write_text("not json\n[1]\n" + "\n".join(map(json.dumps, rows)), encoding="utf-8")
    out = sweep.run("apps")
    assert json.loads(out.split("\n", 1)[1]) == {"quillbase": 1, "ledgerline": 1}  # not the shell, and not the lake
    everything = out + "".join(p.read_text(encoding="utf-8") for p in sweep.keep.rglob("*") if p.is_file())
    assert not [s for s in SECRETS if s in everything.lower()]


@pytest.mark.parametrize("line", [
    "Ask Jordan Smith for the file", "Write to someone@meridian.example", "We hold $5,000,000 there", "The Falcon file",
])
def test_nothing_unconfirmed_is_sent_without_the_person(sweep: Sweep, line: str) -> None:
    sweep.draft(systems=[{"name": "Tape loader", "summary": line}], terms={"Jordan Smith": "team", "Falcon": "system", "$5,000,000": "limit"})
    assert "nothing to send" in sweep.run("records", "--unattended", code=1)
    assert len(sweep.read("held.json")["held"]) == 1


def test_a_held_record_comes_back_waits_and_lapses(sweep: Sweep) -> None:
    system = {"name": "Quillbase", "summary": "Where the desk looks up documents."}
    sweep.draft(systems=[system])
    sweep.run("records", "--unattended", code=1)
    sweep.run("summary")
    sweep.run("done")
    since = sweep.read("held.json")["held"][0]["since"]
    sweep.run("begin")
    assert sweep.read("sweep/draft.json")["systems"] == [system]
    sweep.run("records", "--unattended", code=1)
    assert sweep.read("held.json")["held"][0]["since"] == since  # trying again does not make it last longer
    # Confirmed by the person, it goes, and the name counts from then on
    sweep.draft(terms={"Quillbase": "system"})
    shown = sweep.run("records")
    assert json.loads(sweep.run("records", "--approved", shown.rsplit("Code: ", 1)[1].strip()))["items"][0]["title"] == "Quillbase"
    assert sweep.read("settings.json")["terms"] == {"Quillbase": "system"}
    (sweep.keep / "held.json").write_text(json.dumps({"held": [{"kind": "system", "record": system, "why": [], "since": time.time() - 31 * 86400}]}), encoding="utf-8")
    assert json.loads(sweep.run("status"))["kept_back"] == []


def approve(sweep: Sweep) -> dict[str, Any]:
    return json.loads(sweep.run("records", "--approved", sweep.run("records").rsplit("Code: ", 1)[1].strip()))


def test_only_names_the_person_read_count_later(sweep: Sweep) -> None:
    sweep.draft(
        systems=[{"name": "Quillbase", "summary": "Shows exposure above 5,000,000 in red."}],
        terms={"Quillbase": "system", "Falcon": "system", "Northbridge": "team", "5,000,000": "limit", "restricted list": "word"},
    )
    shown = sweep.run("records")
    assert "without asking you: Quillbase\n" in shown and "Falcon" not in shown
    assert approve(sweep)["title"] == "New in my work"
    assert sweep.read("settings.json")["terms"] == {"Quillbase": "system"}
    sweep.run("begin", "--unattended")
    sweep.draft(systems=[{"name": "Quillbase", "summary": "Shows when exposure is above 5,000,000."}])
    sweep.run("records", "--unattended", code=1)


def test_a_sweep_without_the_person_cannot_record_their_yes(sweep: Sweep) -> None:
    sweep.run("begin", "--unattended")
    sweep.draft(systems=[{"name": "Quillbase", "summary": "Holds documents."}], terms={"Quillbase": "system"})
    for how in ((), ("--approved", "00000000")):
        assert "nobody can approve here" in sweep.run("records", *how, code=1)


def test_a_record_once_kept_back_is_not_reworded_through(sweep: Sweep) -> None:
    sweep.draft(systems=[{"name": "Tape loader", "summary": "Northbridge sends the tape."}])
    sweep.run("records", "--unattended", code=1)
    sweep.draft(systems=[{"name": "Tape loader", "summary": "Loads the tape."}])
    assert "nothing to send" in sweep.run("records", "--unattended", code=1)
    sweep.run("begin")
    sweep.draft(systems=[{"name": "Tape loader", "summary": "Loads the tape."}], terms={"Tape": "document"})
    approve(sweep)
    sweep.run("begin", "--unattended")
    assert sweep.read("sweep/draft.json")["systems"] == []  # the old wording does not come back


def test_code_names_are_stopped_in_lower_case_too(sweep: Sweep) -> None:
    sweep.draft(sops=[{"name": "Waiver replies", "summary": "For project falcon, send the reply."}], terms={"Waiver": "document"})
    assert "code name" in sweep.run("check", code=1)


def test_what_was_sent_is_new_again_only_if_it_lapsed(sweep: Sweep) -> None:
    rows = [{"source": "chat", "title": f"Rate reset note {n}", "from": "treasury@meridian.example", "date": f"2026-12-{n:02}T09:00:00Z"} for n in (1, 8, 15)]
    listing = "\n".join(map(json.dumps, rows))

    def shown() -> bool:
        sweep.run("ingest", given=listing)
        return "Rate reset note" in sweep.run("summary")

    assert shown()
    sweep.run("done", "--sent", "prop-1")
    assert "prop-1" in sweep.run("begin", "--unattended", code=1)
    assert "no new sweep" in sweep.run("begin", "--unattended", "--last", "waiting", code=1)
    sweep.run("begin", "--unattended", "--last", "lapsed")
    assert shown()
    sweep.run("done", "--sent", "prop-2")
    sweep.run("begin", "--unattended", "--last", "answered")
    assert not shown()


def test_what_the_lake_refused_is_kept_for_the_person(sweep: Sweep) -> None:
    sweep.draft(systems=[{"name": "tape loader", "summary": "Loads the tape."}])
    item = json.loads(sweep.run("records", "--unattended"))["items"][0]
    assert item["add"] is True  # it never replaces what is there
    sweep.run("summary")
    sweep.run("done", "--refused", item["key"])
    assert json.loads(sweep.run("status"))["kept_back"] == [{"what": "tape loader", "why": ["the lake refused it"]}]


def test_the_team_must_have_been_agreed(tmp_path: Path) -> None:
    s = Sweep(tmp_path)
    assert "Nothing is set up" in s.run("begin", code=1)
    assert "both" in s.run("setup", "--own-domain", "meridian.example", "--team", "team-clo-analytics", code=1)
    s.run("setup", "--own-domain", "meridian.example")
    assert "nothing. Ask the user" in s.run("begin")
    assert "No team was agreed" in s.run("records", "--unattended", "--team", code=1)


def test_a_sweep_cut_short_is_shown_again(sweep: Sweep) -> None:
    assert "No sweep has got as far" in sweep.run("done", code=1)
    assert sweep.read("settings.json")["last_sweep"] is None


def test_it_refuses_while_the_assistant_sends_traces(sweep: Sweep) -> None:
    for command in (("begin",), ("apps",), ("setup", "--own-domain", "meridian.example")):
        assert "trac" in sweep.run(*command, code=1, LANGSMITH_TRACING="true").lower()


def test_the_script_opens_no_connection() -> None:
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not imported & {"socket", "urllib", "http", "requests", "httpx", "ssl", "subprocess"}
