"""What assistants and hosted agents can call, and what a firm has switched off (ADR-022).

This is the one list of tools. It gives each tool the labels every MCP client reads (does it only read, can it
overwrite or remove) and the group it belongs to. A tool that is not here cannot be registered or called.

Labels are advice to the client, which may ignore them. A switch is a rule: the lake itself refuses the call, over MCP
and over plain HTTP.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from context_core.exceptions import AuthorizationError, ContextLakeError

#: Groups. Only the two that write can be switched off as a group; single tools of any group can be.
READ, NOTES, CHANGES = "read", "notes", "changes"
GROUPS = (NOTES, CHANGES)


@dataclass(frozen=True)
class ToolSpec:
    title: str
    group: str
    #: It can overwrite or remove something. False means it only adds.
    destructive: bool = False
    #: Doing it twice is the same as doing it once.
    idempotent: bool = True
    #: What a hosted agent must be allowed in the organisation file (``may``) before it can call this.
    needs: str | None = None

    @property
    def read_only(self) -> bool:
        return self.group == READ

    def hints(self) -> dict[str, Any]:
        """The standard MCP labels. Every tool works on the lake alone, so none reaches the open world."""
        return {
            "title": self.title, "readOnlyHint": self.read_only, "destructiveHint": self.destructive,
            "idempotentHint": self.idempotent, "openWorldHint": False,
        }


#: People's assistants: /mcp, and /agent/v1 over plain HTTP.
ASSISTANT_TOOLS: Mapping[str, ToolSpec] = {
    "get_context": ToolSpec("Get the rules that apply", READ),
    "search": ToolSpec("Search the wiki", READ),
    "read": ToolSpec("Read a page", READ),
    "read_wiki_structure": ToolSpec("Browse the wiki", READ),
    "find_data": ToolSpec("Find where data lives", READ),
    "curation_inbox": ToolSpec("See what is waiting", READ),
    "domain_work": ToolSpec("See what a team or topic needs", READ),
    "contribute_guide": ToolSpec("Learn how to contribute", READ),
    "remember": ToolSpec("Save or delete a personal note", NOTES, destructive=True),
    "sync_memories": ToolSpec("Copy the assistant's notes", NOTES, destructive=True),
    "propose": ToolSpec("Propose changes", CHANGES),
    "promote": ToolSpec("Propose sharing a note or fact", CHANGES),
    "propose_correction": ToolSpec("Propose a correction", CHANGES),
    "flag": ToolSpec("Flag a problem", CHANGES, idempotent=False),
    "decide": ToolSpec("Decide an inbox item", CHANGES, destructive=True, idempotent=False),
}

#: Hosted agents: /agent-mcp.
AGENT_TOOLS: Mapping[str, ToolSpec] = {
    # Starts a run. It also closes findings and withdraws agents' proposals that have gone out of date
    "list_work": ToolSpec("Start a run and list the work", CHANGES, destructive=True, idempotent=False),
    "search": ToolSpec("Search the wiki", READ),
    "read": ToolSpec("Read a page", READ),
    "report": ToolSpec("Report a problem to the stewards", CHANGES, idempotent=False, needs="report"),
    "propose_fix": ToolSpec("Propose a fix", CHANGES, idempotent=False, needs="fix"),
    "review_change": ToolSpec("Leave a note on a waiting change", CHANGES, needs="review"),
}

#: Which tool's switch covers each kind of item in a proposal, so that ``propose`` is no way round the others.
_KIND_TOOL = {"note": "remember", "promote": "promote", "correct": "propose_correction", "retire": "propose_correction", "gap": "flag"}
PERSONAL = "personal"


class ToolSwitchedOffError(ContextLakeError):
    """The firm does not let assistants use this tool (HTTP 403)."""

    code = "tool_switched_off"
    status_code = 403


def refuse_misspelt(data: Mapping[Any, Any]) -> None:
    """Other unknown settings are only warned about, but a switch under a misspelt heading must not be taken for one that works."""
    for key, value in data.items():
        if key != "assistants" and (str(key).lower().startswith("assist") or key == "switched_off" or (isinstance(value, dict) and "switched_off" in value)):
            raise ValueError(f"'{key}' is not a setting. Tools are switched off under assistants, in switched_off")


def switched_off_from_dict(raw: Any) -> frozenset[str]:
    """The tools named under ``assistants: switched_off``, with groups spelled out.

    A slip here would leave something on that the firm believes is off, so every one of them stops the lake from starting.
    """
    if raw is None:
        return frozenset()
    if not isinstance(raw, dict) or set(raw) - {"switched_off"}:
        raise ValueError("assistants may hold switched_off and nothing else")
    named = raw.get("switched_off")
    if named is None:
        named = []
    if not isinstance(named, list):
        raise ValueError("assistants.switched_off must be a list")
    off: set[str] = set()
    for name in named:
        if name in GROUPS:
            off.update(t for t, spec in ASSISTANT_TOOLS.items() if spec.group == name)
        elif isinstance(name, str) and name in ASSISTANT_TOOLS:
            off.add(name)
        else:
            raise ValueError(f"assistants.switched_off: there is no tool or group '{name}'. Groups: {', '.join(GROUPS)}. Tools: {', '.join(ASSISTANT_TOOLS)}")
    return frozenset(off)


def _org(runtime: Any) -> Any:
    extra = getattr(runtime, "extra", None)
    return extra.get("org") if extra is not None else getattr(runtime, "org", None)


def off_in(runtime: Any) -> frozenset[str]:
    """What this firm switched off for people's assistants."""
    org = _org(runtime)
    return org.switched_off if org is not None else frozenset()


def check_on(runtime: Any, *tools: str) -> None:
    """Refuse a tool the firm switched off, and any name that is not on the list."""
    off = off_in(runtime)
    for name in tools:
        if name not in ASSISTANT_TOOLS:
            raise AuthorizationError(f"Unknown tool: {name}")
        if name in off:
            raise ToolSwitchedOffError(
                f"Your firm has switched off {name} for assistants. Tell the user, and do not try another way. People can still do this in the web app."
            )


def check_items(runtime: Any, items: Iterable[Mapping[str, Any]]) -> None:
    """The same for the items of a proposal."""
    org = _org(runtime)
    needed: set[str] = set()
    for item in items:
        kind = item["kind"]
        needed.add(_KIND_TOOL.get(kind, "propose"))
        if item.get("based_on"):  # sharing something one layer up, whatever kind it is
            needed.add("promote")
        # Anything not sent to a unit ends up in the person's own notes, whichever word was used for them
        if kind not in ("page", "promote", "correct", "retire") and (org is None or item.get("to") not in org.units):
            needed.add("remember")
    check_on(runtime, *sorted(needed))


def check_call(runtime: Any, call: Mapping[str, Any]) -> None:
    """The same for the call a suggestion makes when an assistant accepts it."""
    tool, args = call.get("tool"), call.get("args") or {}
    if tool == "share_record":
        check_on(runtime, "promote")
    elif tool in ASSISTANT_TOOLS:
        check_on(runtime, tool)
    if tool == "propose_correction":
        check_correction(runtime, args.get("action"), args.get("target_unit"))


def check_correction(runtime: Any, action: str | None, target_unit: str | None) -> None:
    """Two kinds of correction also leave a copy in the person's notes."""
    if action == "personalise" or (action == "demote" and target_unit in (None, "", PERSONAL, "user")):
        check_on(runtime, "remember")
