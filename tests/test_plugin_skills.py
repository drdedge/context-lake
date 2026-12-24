"""plugin/: skill frontmatter, manifests, MCP tool names, and the ecl_sync copy."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from conftest import REPO_ROOT

PLUGIN = REPO_ROOT / "plugin"
SKILLS = ["ecl-curate", "ecl-capture", "ecl-baseline", "ecl-traces", "ecl-contribute", "ecl-librarian"]
ALLOWED_FIELDS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}

# The tools an assistant works with; the server adds only `read_wiki_structure` for browsing.
CONTRACT_TOOLS = {
    "get_context",
    "search",
    "read",
    "remember",
    "sync_memories",
    "curation_inbox",
    "promote",
    "propose",
    "propose_correction",
    "flag",
    "decide",
    "find_data",
    "domain_work",
    "contribute_guide",
}


def _split(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), "missing frontmatter"
    end = text.index("\n---\n", 4)
    head, body = text[4:end], text[end + 5 :]
    fields: dict[str, str] = {}
    for line in head.split("\n"):
        m = re.match(r"^([A-Za-z][\w-]*):\s?(.*)$", line)  # top-level keys only (no indent)
        if m:
            fields[m.group(1)] = m.group(2).strip()
    return fields, body


@pytest.mark.parametrize("skill", SKILLS)
def test_frontmatter(skill: str) -> None:
    fields, _ = _split(PLUGIN / "skills" / skill / "SKILL.md")
    assert set(fields) <= ALLOWED_FIELDS, set(fields) - ALLOWED_FIELDS
    assert fields["name"] == skill
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", fields["name"]) and len(fields["name"]) <= 64
    assert 0 < len(fields["description"]) <= 1024


def test_curate_is_short_enough_to_serve_as_instructions() -> None:
    body = (PLUGIN / "skills" / "ecl-curate" / "SKILL.md").read_text(encoding="utf-8")
    assert len(body.split()) <= 2500


@pytest.mark.parametrize("skill", SKILLS)
def test_tool_names_are_in_contract(skill: str) -> None:
    text = (PLUGIN / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    called = set(re.findall(r"`(\w+)\(", text)) | set(re.findall(r"mcp__\w+?__(\w+)", text))
    assert called, "skill should mention tools"
    unknown = called - CONTRACT_TOOLS
    assert not unknown, unknown


def test_curate_covers_core_tools() -> None:
    text = (PLUGIN / "skills" / "ecl-curate" / "SKILL.md").read_text(encoding="utf-8")
    for tool in ("get_context", "curation_inbox", "remember", "promote", "propose_correction", "flag", "decide"):
        assert tool in text
    for cat in ("leaver", "redundancy", "hr_performance", "compensation", "health", "personal_circumstances",
                "legal_personal", "mnpi", "client_confidential"):
        assert cat in text


def test_capture_covers_core_tools() -> None:
    text = (PLUGIN / "skills" / "ecl-capture" / "SKILL.md").read_text(encoding="utf-8")
    assert "remember" in text and "sync_memories" in text and "[[" in text


def test_manifests_parse_and_hold_no_token() -> None:
    plugin_json = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert plugin_json["name"]
    mcp = json.loads((PLUGIN / ".mcp.json").read_text(encoding="utf-8"))
    server = mcp["mcpServers"]["ecl"]
    assert server["type"] == "http"
    assert server["url"] == "${ECL_URL}/mcp/"
    assert server["headers"]["Authorization"] == "Bearer ${ECL_TOKEN}"
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    assert {"SessionStart", "SessionEnd"} <= set(hooks["hooks"])
    for path in [p for p in PLUGIN.rglob("*") if p.is_file()]:
        assert not re.search(r"ecl_[A-Za-z0-9_-]{16,}", path.read_text(encoding="utf-8")), path


def test_bundled_sync_script_is_identical() -> None:
    assert (PLUGIN / "scripts" / "ecl_sync.py").read_bytes() == (REPO_ROOT / "scripts" / "ecl_sync.py").read_bytes()


_CALL = re.compile(r"`(\w+)\(([^`)]*)\)`")


def _documented_calls(text: str) -> list[tuple[str, list[str]]]:
    """`tool(a, b=1, ...)` mentions in a skill, with the argument names they use."""
    out = []
    for name, args in _CALL.findall(text):
        names = []
        for part in args.split(","):
            part = part.strip()
            if not part or part.startswith(("...", '"', "'")) or part == "...":
                continue
            names.append(part.split("=", 1)[0].strip())
        out.append((name, names))
    return out


@pytest.mark.asyncio
async def test_documented_arguments_and_values_match_the_server(tmp_path: Path) -> None:
    """Every argument the skills name exists on the built tool, and the enum values they cite are real."""
    from test_mcp_curation import RILEY, Mcp, pat, running

    async with running(tmp_path) as (app, c):
        client = Mcp(c, await pat(c, RILEY))
        tools = {t["name"]: t["inputSchema"] for t in (await client.rpc("tools/list"))["tools"]}
    for skill in SKILLS:
        text = (PLUGIN / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
        for name, args in _documented_calls(text):
            assert name in tools, name
            props = tools[name].get("properties", {})
            unknown = [a for a in args if a not in props]
            assert not unknown, f"{skill}: {name}({', '.join(unknown)}) not in {sorted(props)}"

    def enum(tool: str, arg: str) -> set[str]:
        prop = tools[tool]["properties"][arg]
        options = prop.get("anyOf") or [prop]
        return {v for o in options for v in o.get("enum", [])}

    curate = (PLUGIN / "skills" / "ecl-curate" / "SKILL.md").read_text(encoding="utf-8")
    assert enum("propose_correction", "action") == {"correct", "retire", "demote", "personalise"}
    assert enum("flag", "kind") == {"gap", "stale", "wrong", "contradiction"}
    assert enum("decide", "decision") == {"approve", "reject", "dismiss", "snooze"}
    assert enum("promote", "channel") == {"fact", "directive"}
    for value in ("auto_merged", "awaiting", "rejected", "related_change_set_ids", "unit_id", "sug-", "cs-", "web_url"):
        assert value in curate, value
    capture = (PLUGIN / "skills" / "ecl-capture" / "SKILL.md").read_text(encoding="utf-8")
    assert enum("remember", "memory_type") <= set(re.findall(r"\| `(\w+)` \|", capture))
    assert enum("sync_memories", "origin") == {"claude-code", "codex"}
