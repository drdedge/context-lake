"""scripts/ecl_sync.py: frontmatter parsing, push payload, pull ETag handling, never-fail behaviour."""

from __future__ import annotations

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from conftest import REPO_ROOT

_spec = importlib.util.spec_from_file_location("ecl_sync", REPO_ROOT / "scripts" / "ecl_sync.py")
ecl_sync = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ecl_sync)  # type: ignore[union-attr]


@pytest.fixture(autouse=True)
def _home(monkeypatch, tmp_path_factory) -> None:
    """The record of what was sent lives in the home folder; keep tests out of the real one."""
    home = str(tmp_path_factory.mktemp("home"))
    monkeypatch.setenv("HOME", home)
    monkeypatch.setenv("USERPROFILE", home)


def write_mem(root: Path, project: str, fname: str, text: str) -> None:
    d = root / project / "memory"
    d.mkdir(parents=True, exist_ok=True)
    (d / fname).write_text(text, encoding="utf-8", newline="\n")


class Lake:
    """Tiny fake lake server recording requests."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.etag = '"v1"'
        self.layers = b"# Layers\n"
        self.notes: dict[str, str] = {}  # what GET /agent/v1/memory/state reports; not counted in `requests`
        self.reply: dict | None = None  # replaces the normal reply to a push
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): ...

            def do_GET(self):
                if "/memory/state" in self.path:
                    out = json.dumps(outer.notes).encode()
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(out)
                    return
                outer.requests.append({"method": "GET", "path": self.path, "headers": dict(self.headers)})
                if self.headers.get("If-None-Match") == outer.etag:
                    self.send_response(304)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("ETag", outer.etag)
                self.send_header("Content-Length", str(len(outer.layers)))
                self.end_headers()
                self.wfile.write(outer.layers)

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                outer.requests.append(
                    {"method": "POST", "path": self.path, "headers": dict(self.headers), "body": json.loads(raw)}
                )
                body = outer.requests[-1]["body"]
                reply = outer.reply
                if reply is None:
                    created = {i["external_key"]: i["content_sha256"] for i in body["items"]}
                    outer.notes = {k: v for k, v in outer.notes.items() if k not in body["delete"]} | created
                    reply = {"created": list(created), "updated": [], "unchanged": [], "deleted": list(body["delete"]), "skipped": []}
                out = json.dumps(reply)
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out.encode())

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}/ecl"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def lake(monkeypatch):
    srv = Lake()
    monkeypatch.setenv("ECL_URL", srv.url + "/")
    monkeypatch.setenv("ECL_TOKEN", "ecl_testtoken_abcdefghijklmnop")
    yield srv
    srv.close()


def test_frontmatter_parsing() -> None:
    meta, body = ecl_sync.parse_memory_file(
        "---\nname: prefer-uv\ndescription: \"Use uv, not pip\"\ntype: feedback\n---\n\nBody line\n\n**Why:** speed\n"
    )
    assert meta == {"name": "prefer-uv", "description": "Use uv, not pip", "type": "feedback"}
    assert body == "Body line\n\n**Why:** speed"
    assert ecl_sync.parse_memory_file("no frontmatter") == ({}, "no frontmatter")


def test_build_items_keys_types_and_secret_skip(tmp_path: Path) -> None:
    write_mem(tmp_path, "-proj-a", "x.md", "---\nname: alpha\ndescription: d\ntype: user\n---\nhello")
    write_mem(tmp_path, "-proj-a", "no_name.md", "---\ndescription: d\ntype: project\n---\nbody")
    write_mem(tmp_path, "-proj-a", "MEMORY.md", "- [alpha](x.md)")
    write_mem(tmp_path, "-proj-a", "bad.md", "---\nname: leak\ntype: feedback\n---\npassword = hunter2hunter2")
    write_mem(tmp_path, "-proj-a", "ref.md", "---\nname: big\ntype: reference\n---\n" + "y" * 600)
    write_mem(tmp_path, "-proj-a", "weird.md", "---\nname: weird\ntype: bogus\n---\nz")
    items, skipped = ecl_sync.build_items(tmp_path, set(ecl_sync.VALID_TYPES))
    assert sorted(i["external_key"] for i in items) == ["-proj-a/alpha", "-proj-a/no_name"]
    assert {s["external_key"] for s in skipped} == {"-proj-a/leak", "-proj-a/big", "-proj-a/weird"}
    assert "hunter2" not in json.dumps(skipped)
    only_user, _ = ecl_sync.build_items(tmp_path, {"user"})
    assert [i["external_key"] for i in only_user] == ["-proj-a/alpha"]


def test_secret_patterns_match_server() -> None:
    from context_core import content_checks

    server = [(label, pat.pattern) for label, pat in content_checks._PATTERNS]
    assert list(ecl_sync.SECRET_PATTERNS) == server


def test_pull_writes_atomically_and_honours_etag(lake, tmp_path: Path) -> None:
    out = tmp_path / "ecl" / "layers.md"
    assert ecl_sync.main(["pull", "--out", str(out), "--quiet"]) == 0
    assert out.read_bytes() == b"# Layers\n"
    assert (tmp_path / "ecl" / "layers.md.etag").read_text() == '"v1"'
    assert lake.requests[0]["path"] == "/ecl/agent/v1/layers.md"
    assert lake.requests[0]["headers"]["Authorization"] == "Bearer ecl_testtoken_abcdefghijklmnop"
    assert "If-None-Match" not in lake.requests[0]["headers"]

    out.write_bytes(b"local edit marker")
    assert ecl_sync.main(["pull", "--out", str(out), "--quiet"]) == 0
    assert lake.requests[1]["headers"]["If-None-Match"] == '"v1"'
    assert out.read_bytes() == b"local edit marker"  # 304: untouched

    lake.etag, lake.layers = '"v2"', b"# New\n"
    assert ecl_sync.main(["pull", "--out", str(out), "--quiet"]) == 0
    assert out.read_bytes() == b"# New\n"
    assert not list(out.parent.glob("*.tmp*"))


def test_a_session_is_told_when_its_briefing_was_not_checked(lake, tmp_path: Path, monkeypatch, capsys) -> None:
    out = tmp_path / "ecl" / "layers.md"
    pull = ["pull", "--out", str(out), "--quiet"]
    monkeypatch.setenv("ECL_TOKEN", "")
    assert ecl_sync.main(pull) == 0
    assert capsys.readouterr().out == ""  # nothing saved, so nothing to warn about

    monkeypatch.setenv("ECL_TOKEN", "ecl_testtoken_abcdefghijklmnop")
    assert ecl_sync.main(pull) == 0
    assert capsys.readouterr().out == ""
    checked = out.with_name("layers.md.checked")
    assert checked.read_text() == ecl_sync.date.today().isoformat()

    checked.write_text("2026-01-02")
    monkeypatch.setattr(ecl_sync, "_request", lambda *a, **k: (_ for _ in ()).throw(ecl_sync.SyncError("HTTP 401 from https://x", ecl_sync._REFUSED[401])))
    assert ecl_sync.main(pull) == 0
    said = capsys.readouterr().out
    assert "last checked on 2026-01-02" in said and "may have run out" in said and "https://" not in said
    assert out.read_bytes() == b"# Layers\n"

    monkeypatch.setattr(ecl_sync, "_request", lambda *a, **k: (_ for _ in ()).throw(ecl_sync.SwitchedOff()))
    checked.unlink()
    assert ecl_sync.main(pull) == 0
    assert "switched the briefing off" in capsys.readouterr().out


def test_push_posts_expected_payload(lake, tmp_path: Path, capsys) -> None:
    write_mem(tmp_path, "-proj-a", "x.md", "---\nname: alpha\ndescription: d\ntype: feedback\n---\nhello")
    write_mem(tmp_path, "-proj-a", "bad.md", "---\nname: leak\ntype: feedback\n---\ntoken ghp_" + "a" * 36)
    assert ecl_sync.main(["push", "--root", str(tmp_path), "--no-supersede"]) == 0
    (req,) = lake.requests
    assert req["path"] == "/ecl/agent/v1/memory/sync"
    body = req["body"]
    assert body["origin"] == "claude-code" and body["supersede_missing"] is False
    (it,) = body["items"]
    assert it == {
        "external_key": "-proj-a/alpha",
        "memory_type": "feedback",
        "name": "alpha",
        "description": "d",
        "content": "hello",
        "content_sha256": "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824",
    }
    cap = capsys.readouterr()
    assert "1 created" in cap.out and "skipped -proj-a/leak" in cap.err


def test_push_with_no_notes_never_reaches_the_lake(lake, tmp_path: Path, capsys) -> None:
    """An empty folder is a new or reset machine, not a wish to delete every note."""
    assert ecl_sync.main(["push", "--root", str(tmp_path / "missing")]) == 0
    write_mem(tmp_path, "p", "bad.md", "---\nname: leak\ntype: feedback\n---\npassword = hunter2hunter2")
    assert ecl_sync.main(["push", "--root", str(tmp_path)]) == 0
    assert lake.requests == [] and "0 created, 0 updated, 0 unchanged, 0 deleted, 1 skipped" in capsys.readouterr().out


def _note(name: str, body: str, kind: str = "feedback") -> str:
    return f"---\nname: {name}\ntype: {kind}\n---\n{body}"


def test_push_sends_only_changes_and_removes_only_its_own(lake, tmp_path: Path) -> None:
    write_mem(tmp_path, "p", "a.md", _note("a", "one"))
    write_mem(tmp_path, "p", "b.md", _note("b", "two", "project"))
    push = ["push", "--root", str(tmp_path), "--quiet"]
    ecl_sync.main(push)
    ecl_sync.main(push)  # nothing changed
    assert len(lake.requests) == 1 and lake.requests[0]["body"]["delete"] == {}

    write_mem(tmp_path, "p", "a.md", _note("a", "password = hunter2hunter2"))  # skipped, but still here
    (tmp_path / "p" / "memory" / "b.md").unlink()
    write_mem(tmp_path, "p", "c.md", _note("c", "three"))
    ecl_sync.main([*push, "--types", "feedback"])  # b is a project note, so this run leaves it alone
    ecl_sync.main(push)
    second, third = (r["body"] for r in lake.requests[1:])
    assert [i["external_key"] for i in second["items"]] == ["p/c"] and second["delete"] == {}
    assert third["items"] == [] and list(third["delete"]) == ["p/b"]
    assert all(r["body"]["supersede_missing"] is False for r in lake.requests)

    ecl_sync.main([*push, "--resend"])
    assert [i["external_key"] for i in lake.requests[3]["body"]["items"]] == ["p/c"]


def test_only_what_the_lake_confirms_is_recorded(lake, tmp_path: Path) -> None:
    push = ["push", "--root", str(tmp_path), "--quiet"]
    write_mem(tmp_path, "p", "a.md", _note("a", "one"))
    lake.reply = {}  # a 200 from something that is not the lake
    ecl_sync.main(push)
    lake.reply = None
    ecl_sync.main(push)
    write_mem(tmp_path, "p", "b.md", _note("b", "two"))
    ecl_sync.main(push)
    (tmp_path / "p" / "memory" / "a.md").unlink()
    lake.reply = {"created": []}  # an older lake ignores `delete`
    ecl_sync.main(push)
    lake.reply = None
    ecl_sync.main(push)
    sent = [([i["external_key"] for i in r["body"]["items"]], list(r["body"]["delete"])) for r in lake.requests]
    assert sent == [(["p/a"], []), (["p/a"], []), (["p/b"], []), ([], ["p/a"]), ([], ["p/a"])]


def test_another_account_or_a_reset_lake_gets_every_note(lake, tmp_path: Path) -> None:
    write_mem(tmp_path, "p", "a.md", _note("a", "one"))
    push = ["push", "--root", str(tmp_path), "--quiet"]
    ecl_sync.main(push)
    lake.notes = {}
    ecl_sync.main(push)
    assert [len(r["body"]["items"]) for r in lake.requests] == [1, 1]


def test_large_folders_go_in_batches_and_long_notes_are_skipped(lake, tmp_path: Path) -> None:
    for n in range(230):
        write_mem(tmp_path, "p", f"n{n}.md", _note(f"n{n}", "text"))
    write_mem(tmp_path, "p", "long.md", _note("long", "y" * 20_001))
    ecl_sync.main(["push", "--root", str(tmp_path), "--quiet"])
    assert [len(r["body"]["items"]) for r in lake.requests] == [100, 100, 30]
    assert len(lake.notes) == 230 and "p/long" not in lake.notes


def test_limits_match_the_server() -> None:
    from context_api.agent_routes import SyncItem
    from context_core import memory_sync

    assert ecl_sync.MAX_CONTENT_CHARS == memory_sync.MAX_CONTENT_CHARS and ecl_sync.BATCH <= memory_sync.MAX_ITEMS
    assert SyncItem.model_json_schema()["properties"]["external_key"]["maxLength"] == ecl_sync.MAX_KEY_CHARS


def test_failed_push_is_sent_again(lake, monkeypatch, tmp_path: Path) -> None:
    write_mem(tmp_path, "p", "a.md", _note("a", "one"))
    good = ecl_sync._OPENER
    monkeypatch.setattr(ecl_sync, "_OPENER", ecl_sync.urllib.request.build_opener())
    monkeypatch.setattr(ecl_sync._OPENER, "open", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    ecl_sync.main(["push", "--root", str(tmp_path)])
    monkeypatch.setattr(ecl_sync, "_OPENER", good)
    ecl_sync.main(["push", "--root", str(tmp_path)])
    assert len(lake.requests) == 1


def test_two_machines_keep_each_others_notes(tmp_path: Path, monkeypatch) -> None:
    """Two folders and two records against the real sync route."""
    import io

    from fastapi.testclient import TestClient
    from conftest import get_create_app

    app = get_create_app()(
        db_path=tmp_path / "lake.sqlite3", runtime_dir=tmp_path, repo_root=REPO_ROOT, seed_fixtures=False, auth_mode="mock",
    )
    monkeypatch.setenv("ECL_URL", "https://lake.example")
    monkeypatch.setenv("ECL_TOKEN", "unused")
    user = {"X-Mock-User": "user:public-analyst"}
    with TestClient(app) as client:
        def request(url, token, *, data=None, headers=None):
            method = "GET" if data is None else "POST"
            r = client.request(method, url.removeprefix("https://lake.example"), content=data, headers={**(headers or {}), **user})
            assert r.status_code == 200, r.text
            return io.BytesIO(r.content)

        def state() -> dict[str, str]:
            return client.get("/agent/v1/memory/state", params={"origin": "claude-code"}, headers=user).json()

        monkeypatch.setattr(ecl_sync, "_request", request)

        def push(machine: str) -> None:
            ecl_sync.push(tmp_path / machine, record_file=tmp_path / f"{machine}.json")

        sha = ecl_sync.hashlib.sha256
        write_mem(tmp_path / "laptop", "p", "l.md", _note("l", "from the laptop"))
        write_mem(tmp_path / "laptop", "p", "s.md", _note("shared", "old"))
        push("laptop")
        write_mem(tmp_path / "desktop", "p", "d.md", _note("d", "from the desktop"))
        write_mem(tmp_path / "desktop", "p", "s.md", _note("shared", "new"))
        push("desktop")
        assert set(state()) == {"p/l", "p/d", "p/shared"}

        push("laptop")  # its older, unchanged copy must not undo the desktop's edit
        assert state()["p/shared"] == sha(b"new").hexdigest()
        (tmp_path / "laptop" / "p" / "memory" / "s.md").unlink()
        push("laptop")  # nor remove a note the desktop has rewritten
        assert set(state()) == {"p/l", "p/d", "p/shared"}
        (tmp_path / "desktop" / "p" / "memory" / "d.md").unlink()
        push("desktop")
        assert set(state()) == {"p/l", "p/shared"}


def test_dry_run_does_not_call_network(lake, tmp_path: Path, capsys) -> None:
    write_mem(tmp_path, "p", "x.md", "---\nname: a\ntype: user\n---\nhi")
    assert ecl_sync.main(["push", "--root", str(tmp_path), "--dry-run"]) == 0
    assert lake.requests == [] and "1 to sync" in capsys.readouterr().out


def test_failures_exit_zero(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.delenv("ECL_URL", raising=False)
    monkeypatch.delenv("ECL_TOKEN", raising=False)
    assert ecl_sync.main(["pull", "--out", str(tmp_path / "l.md")]) == 0
    assert "ECL_URL" in capsys.readouterr().err

    monkeypatch.setenv("ECL_URL", "http://127.0.0.1:1/ecl")  # nothing listens
    monkeypatch.setenv("ECL_TOKEN", "ecl_x")
    assert ecl_sync.main(["pull", "--out", str(tmp_path / "l.md"), "--quiet"]) == 0
    assert ecl_sync.main(["push", "--root", str(tmp_path), "--quiet"]) == 0
    assert "cannot reach" in capsys.readouterr().err
    assert not (tmp_path / "l.md").exists()


def test_http_error_exits_zero(monkeypatch, tmp_path: Path, capsys) -> None:
    import urllib.error

    def boom(*a, **k):
        raise urllib.error.HTTPError("u", 401, "no", {}, None)  # type: ignore[arg-type]

    monkeypatch.setenv("ECL_URL", "https://lake.example/ecl")
    monkeypatch.setenv("ECL_TOKEN", "ecl_x")
    monkeypatch.setattr(ecl_sync._OPENER, "open", boom)
    assert ecl_sync.main(["pull", "--out", str(tmp_path / "l.md")]) == 0
    assert "HTTP 401" in capsys.readouterr().err


def test_plain_http_to_remote_host_is_refused(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("ECL_URL", "http://lake.example/ecl")
    monkeypatch.setenv("ECL_TOKEN", "ecl_x")
    assert ecl_sync.main(["pull", "--out", str(tmp_path / "l.md")]) == 0
    assert "must use https" in capsys.readouterr().err
    assert not (tmp_path / "l.md").exists()
