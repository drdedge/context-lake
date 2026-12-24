"""The tools page: every tool of a server, read from the server itself so that it cannot go out of date (ADR-022)."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from context_core.assistant_tools import ToolSpec
from fastmcp import FastMCP
from fastmcp.utilities.json_schema import dereference_refs


async def describe(mcp: FastMCP, specs: Mapping[str, ToolSpec], *, off: Collection[str] = ()) -> list[dict[str, Any]]:
    """Each tool as a client is given it, switched off or not, with its group and state."""
    out = []
    for tool in await mcp.list_tools(run_middleware=False):
        sent, spec = tool.to_mcp_tool().model_dump(mode="json", by_alias=True, exclude_none=True), specs[tool.name]
        out.append({
            "name": sent["name"], "title": sent["title"], "description": sent["description"], "annotations": sent["annotations"],
            "group": spec.group, "on": tool.name not in off, "needs": spec.needs,
            "input_schema": dereference_refs(sent["inputSchema"]), "examples": sent.get("_meta", {}).get("input_examples", []),
        })
    order = {name: i for i, name in enumerate(specs)}
    return sorted(out, key=lambda t: order[t["name"]])
