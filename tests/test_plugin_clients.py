"""plugin/: the wrappers for Codex, OpenCode, Pi and LangSmith, and the shared marketplace."""

from __future__ import annotations

import json
import os
import runpy
import shutil
import subprocess
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT

PLUGIN = REPO_ROOT / "plugin"
TOKEN = "test-token"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")


def _json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def test_marketplace_and_manifests_agree() -> None:
    (entry,) = _json(REPO_ROOT / ".claude-plugin" / "marketplace.json")["plugins"]
    assert (REPO_ROOT / entry["source"]).resolve() == PLUGIN
    claude, portable = _json(PLUGIN / ".claude-plugin" / "plugin.json"), _json(PLUGIN / "plugin.json")
    assert entry["name"] == claude["name"] == portable["name"]
    assert claude["version"] == portable["version"] == _json(PLUGIN / "package.json")["version"]


def test_codex_hook_pulls_and_never_pushes() -> None:
    """Codex must not run the Claude Code hooks: their session-end push sends Claude Code's memory folder."""
    path = _json(PLUGIN / "plugin.json")["extensions"]["com.openai"]["hooks"]
    hooks = _json(PLUGIN / path)["hooks"]
    assert set(hooks) == {"SessionStart"}
    assert "ecl_sync.py" in json.dumps(hooks) and " push" not in json.dumps(hooks)
    # The portable format has no safe place for a token, so the portable package must not declare a server.
    assert not (PLUGIN / "mcp.json").exists()


def test_package_json_points_at_real_files() -> None:
    package = _json(PLUGIN / "package.json")
    for path in [package["main"], *package["exports"].values(), *package["pi"]["extensions"], *package["pi"]["skills"]]:
        assert (PLUGIN / path).exists(), path


# ---------------------------------------------------------------- OpenCode and Pi, run in Node against a fake lake


@pytest.fixture
def lake():
    requests: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a): ...

        def do_GET(self):
            requests.append({"path": self.path, "auth": self.headers.get("Authorization")})
            if self.path.startswith("/moved/"):
                self.send_response(302)
                self.send_header("Location", "/ecl/agent/v1/layers.md")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"# Briefing\n")

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield types.SimpleNamespace(origin=f"http://127.0.0.1:{server.server_port}", requests=requests)
    server.shutdown()
    server.server_close()


OPENCODE = """
const { EnterpriseContextLake } = await import(process.env.CLIENT);
const hooks = await EnterpriseContextLake({});
const config = { instructions: ["mine.md"], ...JSON.parse(process.env.CONFIG ?? "{}") };
await hooks.config(config);
await hooks.event({ event: { type: "session.created" } });
await hooks.event({ event: { type: "session.idle" } });
console.log(JSON.stringify({ config, hooks: Object.keys(hooks) }));
"""

PI = """
const { default: extension } = await import(process.env.CLIENT);
const servers = {}, handlers = {};
extension({ registerMcpServer: (name, config) => { servers[name] = config; }, on: (name, fn) => { handlers[name] = fn; } });
const event = { systemPromptOptions: { sections: { other: "kept" } } };
await handlers.session_start?.({});
await handlers.before_agent_start?.(event);
console.log(JSON.stringify({ servers, sections: event.systemPromptOptions.sections }));
"""


def _node(script: str, client: str, tmp_path: Path, **env: str) -> tuple[dict[str, Any], str]:
    base = {k: v for k, v in os.environ.items() if k not in ("ECL_URL", "ECL_TOKEN")}
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        env=base | {"CLIENT": (PLUGIN / "clients" / client).as_uri(), "XDG_CACHE_HOME": str(tmp_path), **env},
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout), done.stderr


@needs_node
def test_opencode_adds_server_skills_and_briefing(lake, tmp_path: Path) -> None:
    out, _ = _node(OPENCODE, "opencode.js", tmp_path, ECL_URL=f"{lake.origin}/ecl/", ECL_TOKEN=TOKEN)
    config = out["config"]
    assert config["mcp"]["ecl"] == {
        "type": "remote", "url": f"{lake.origin}/ecl/mcp/", "oauth": False,
        "headers": {"Authorization": f"Bearer {TOKEN}"},
    }
    assert Path(config["skills"]["paths"][0]).resolve() == PLUGIN / "skills"
    mine, briefing = config["instructions"]
    assert mine == "mine.md" and Path(briefing).read_text(encoding="utf-8") == "# Briefing"
    # Fetched at start and again for a new session, with the caller's token.
    assert lake.requests == [{"path": "/ecl/agent/v1/layers.md", "auth": f"Bearer {TOKEN}"}] * 2
    if os.name != "nt":
        assert Path(briefing).stat().st_mode & 0o077 == 0
    # That hook also runs for the small model that names sessions, which must not see the briefing.
    assert "experimental.chat.system.transform" not in out["hooks"]


@needs_node
def test_opencode_keeps_a_server_the_user_configured(lake, tmp_path: Path) -> None:
    own = {"mcp": {"ecl": {"type": "remote", "url": "https://other.example/mcp/"}}}
    out, _ = _node(OPENCODE, "opencode.js", tmp_path, ECL_URL=f"{lake.origin}/ecl", ECL_TOKEN=TOKEN, CONFIG=json.dumps(own))
    assert out["config"]["mcp"] == own["mcp"]


@needs_node
def test_pi_adds_server_and_briefing(lake, tmp_path: Path) -> None:
    out, _ = _node(PI, "pi.js", tmp_path, ECL_URL=f"{lake.origin}/ecl", ECL_TOKEN=TOKEN)
    assert out["servers"]["ecl"]["url"] == f"{lake.origin}/ecl/mcp/"
    assert out["servers"]["ecl"]["headers"] == {"Authorization": f"Bearer {TOKEN}"}
    assert out["sections"] == {"other": "kept", "context_lake": "# Briefing"}


@needs_node
@pytest.mark.parametrize(("script", "client"), [(OPENCODE, "opencode.js"), (PI, "pi.js")])
@pytest.mark.parametrize(
    ("env", "warning"),
    [
        ({}, "must both be set"),
        ({"ECL_URL": "http://lake.example/ecl", "ECL_TOKEN": TOKEN}, "must use https"),
        ({"ECL_URL": "lake.example", "ECL_TOKEN": TOKEN}, "must use https"),
    ],
)
def test_bad_settings_warn_and_register_nothing(tmp_path: Path, script, client, env, warning) -> None:
    out, err = _node(script, client, tmp_path, **env)
    assert warning in err and TOKEN not in err
    assert not out.get("servers") and "mcp" not in out.get("config", {})


@needs_node
@pytest.mark.parametrize(("script", "client"), [(OPENCODE, "opencode.js"), (PI, "pi.js")])
def test_redirects_are_not_followed_with_the_token(lake, tmp_path: Path, script, client) -> None:
    _, err = _node(script, client, tmp_path, ECL_URL=f"{lake.origin}/moved", ECL_TOKEN=TOKEN)
    assert "no briefing this session" in err
    assert {r["path"] for r in lake.requests} == {"/moved/agent/v1/layers.md"}


# ---------------------------------------------------------------- LangSmith


def test_langsmith_push_sends_only_the_skill_files(monkeypatch, capsys) -> None:
    pushed: dict[str, dict[str, str]] = {}

    class Client:
        def push_skill(self, name: str, *, files: dict[str, Any]) -> str:
            pushed[name] = files
            return name

    monkeypatch.setitem(sys.modules, "langsmith", types.SimpleNamespace(Client=Client))
    monkeypatch.setitem(sys.modules, "langsmith.schemas", types.SimpleNamespace(FileEntry=lambda content: content))
    main = runpy.run_path(str(PLUGIN / "langsmith" / "push_skills.py"))["main"]

    assert main(["--dry-run"]) == 0
    assert pushed == {} and "would push ecl-capture: SKILL.md" in capsys.readouterr().out
    assert main([]) == 0
    # Not the skills that read mail, files or the lake, which must not end up in LangSmith traces
    assert pushed == {
        d.name: {
            f.relative_to(d).as_posix(): f.read_text(encoding="utf-8")
            for f in d.rglob("*") if f.is_file() and "__pycache__" not in f.parts
        }
        for d in (PLUGIN / "skills").iterdir() if d.name not in ("ecl-baseline", "ecl-contribute", "ecl-librarian")
    }
