#!/usr/bin/env python3
"""Use a running lake the way a new firm would on its first day. Needs only the standard library.

It signs in as invented people from fixtures/new_firm/org.yaml, gives an assistant a token, lets it propose changes
over MCP, approves them as the person and then as the steward, and checks who can and cannot see the result.
``--after-restart`` checks that it is all still there. ``--baseline`` runs the baseline interview on invented data
instead, for a lake that uses config/org.example.yaml. scripts/check_image.sh calls all three.
The lake needs ``ECL_PORTAL_HEADER_PREFIX=X-Portal-``.

  python scripts/check_new_firm.py http://127.0.0.1:8000/ecl example/ecl [--after-restart | --baseline]
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

STEWARD, MEMBER, OTHER_TEAM = (f"{n}@northgate.example" for n in ("tomas.lind", "mei.tanaka", "omar.reyes"))
TEAM = "grid-assets"
FACT = "Transformer inspection reports are filed in the Substation Register"
PAGE = "Transformer inspection guide"


def check(ok: Any, what: str, detail: Any = "") -> None:
    if not ok:
        raise SystemExit(f"FAIL: {what}\n{json.dumps(detail, indent=2, default=str)[:3000]}")
    print(f"ok: {what}")


class Lake:
    def __init__(self, base: str, slug: str) -> None:
        self.base, self.slug = base.rstrip("/"), slug

    def call(self, method: str, path: str, headers: dict[str, str], body: Any = None) -> tuple[int, Any, Any]:
        request = urllib.request.Request(
            self.base + path, method=method, data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"} | headers,
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                status, text, got = answer.status, answer.read().decode(), answer.headers
        except urllib.error.HTTPError as exc:
            status, text, got = exc.code, exc.read().decode(), exc.headers
        if text.startswith(("event:", "data:", "id:", ":")):  # MCP may answer as an event stream
            text = [line[5:] for line in text.splitlines() if line.startswith("data:") and line[5:].strip()][-1]
        try:
            return status, json.loads(text) if text else None, got
        except ValueError:
            return status, text, got

    def person(self, email: str, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        """A signed-in person: the headers that the firm's sign-on proxy adds."""
        return self.call(method, path, {"X-Portal-Email": email, "X-Portal-App": self.slug}, body)[:2]

    def token(self, email: str) -> str:
        status, made = self.person(email, "POST", "/api/v1/tokens", {"name": "first day check"})
        check(status == 201, f"{email.split('@')[0]} makes a token for their assistant", made)
        return made["token"]

    def approve(self, email: str, proposal_id: str) -> dict[str, Any]:
        """Open a proposal as the person would and approve everything in it."""
        path = f"/api/v1/proposals/{proposal_id}"
        status, shown = self.person(email, "GET", path)
        check(status == 200 and shown["status"] == "waiting_for_you", "the person sees the proposal", shown)
        decision = {"version": shown["version"], "items": [{"key": i["key"], "include": True} for i in shown["items"]]}
        status, done = self.person(email, "POST", path + "/approve", decision)
        check(status == 200, "the person approves", done)
        return done

    def steward_approves(self, email: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Approve what waits for a steward. Returns the records as they were saved."""
        saved = []
        for item in items:
            status, merged = self.person(email, "POST", f"/api/v1/change-sets/{item['change_set_id']}/approve", {})
            check(status == 200 and merged["change_set"]["status"] == "merged", f"the steward approves {item['key']}", merged)
            saved += [i["after"] for i in merged["change_set"]["items"]]
        return saved

    def finds(self, email: str, text: str, **narrowed: str) -> bool:
        query = urllib.parse.urlencode({"q": text, "match": "exact"} | narrowed)
        status, found = self.person(email, "GET", "/api/v1/search?" + query)
        check(status == 200, f"{email.split('@')[0]} can search", found)
        return text in json.dumps(found.get("results", found.get("hits", [])))


class Assistant:
    """An MCP client holding one person's token."""

    def __init__(self, lake: Lake, token: str) -> None:
        self.lake, self.headers = lake, {"Authorization": f"Bearer {token}"}
        status, hello, got = self.send("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "new-firm-check", "version": "1"},
        })
        check(status == 200 and "result" in hello, "an assistant connects over MCP", hello)
        if session := got.get("mcp-session-id"):
            self.headers["Mcp-Session-Id"] = session

    def send(self, method: str, params: dict[str, Any]) -> tuple[int, Any, Any]:
        return self.lake.call("POST", "/mcp/", self.headers, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    def tool(self, name: str, **arguments: Any) -> dict[str, Any]:
        _, answer, _ = self.send("tools/call", {"name": name, "arguments": arguments})
        result = answer.get("result", {})
        check(result and not result.get("isError"), f"the assistant uses {name}", answer)
        return result["structuredContent"]


def first_day(lake: Lake) -> None:
    status, me = lake.person(MEMBER, "GET", "/api/v1/me")
    check(status == 200 and "Grid Assets" in json.dumps(me) and "Meridian" not in json.dumps(me), "the firm's own units are in use", me)

    token = lake.token(MEMBER)
    bearer = {"Authorization": f"Bearer {token}"}
    assistant = Assistant(lake, token)
    tools = {t["name"] for t in assistant.send("tools/list", {})[1]["result"]["tools"]}
    check({"search", "read", "find_data", "propose"} <= tools, "the assistant sees the tools for finding and proposing", sorted(tools))

    page = f"unit:{TEAM}"
    asked = assistant.tool("propose", title="What I learned on the first day", reason="First day check", skill="new-firm-check", items=[
        {"key": "style", "kind": "note", "to": "personal", "title": "style", "text": "Keep summaries to one page"},
        {"key": "register", "kind": "fact", "to": TEAM, "page": page, "text": FACT},
        {"key": "asset-register", "kind": "data_source", "to": TEAM, "title": "Substation Register", "fields": {
            "summary": "Every substation and its inspection dates", "system": "Asset Manager", "owner": "Grid Assets",
            "location": "Asset Manager, Registers", "how_to_get": "Run the Substation Register report", "refresh": "Daily",
            "figures": [{"name": "Installed capacity", "definition": "Rated capacity of all substations", "how_to_get": "Capacity column of the report"}],
        }},
    ])
    check([i["status"] for i in asked["items"]] == ["ready"] * 3, "all three items are ready for the person", asked)
    review = f"/api/v1/proposals/{asked['proposal_id']}"
    check(not lake.finds(MEMBER, FACT), "nothing is saved before the person approves")
    check(lake.person(OTHER_TEAM, "GET", review)[0] == 404, "nobody else can open the proposal")

    guess = {"version": "any", "items": [{"key": "style", "include": True}]}
    check(lake.call("POST", review + "/approve", bearer, guess)[0] in (401, 403), "the assistant cannot approve its own proposal")
    done = lake.approve(MEMBER, asked["proposal_id"])
    became = {i["key"]: i for i in done["items"]}
    check(became["style"]["status"] == "saved", "their own note is saved at once", done)
    waiting = [i for i in done["items"] if i["status"] == "waiting_for_steward"]
    check({i["key"] for i in waiting} == {"register", "asset-register"}, "what the team will read waits for its steward", done)
    check(not lake.finds(MEMBER, FACT), "and is not visible yet")

    change = f"/api/v1/change-sets/{became['register']['change_set_id']}/approve"
    check(lake.person(MEMBER, "POST", change, {})[0] == 403, "a member cannot approve for the steward")
    lake.steward_approves(STEWARD, waiting)
    check(lake.finds(MEMBER, FACT), "the team finds the fact")
    check(FACT in json.dumps(assistant.tool("search", query="transformer inspection")), "so does the assistant")
    found = json.dumps(assistant.tool("find_data", what="installed capacity"))
    check("Substation Register" in found, "the assistant learns where a figure comes from", found)
    check(not lake.finds(OTHER_TEAM, FACT), "another team does not")
    topics(lake, assistant)


def topics(lake: Lake, assistant: Assistant) -> None:
    """File a team page under one of the firm's own topics, and find it by topic."""
    status, trees = lake.person(MEMBER, "GET", "/api/v1/hierarchies")
    named = {h["label"]: json.dumps(h["topics"]) for h in trees["hierarchies"]}
    check(status == 200 and set(named) == {"Asset types", "Life stages"} and "Substations" in named["Asset types"], "the firm's own topics are listed", trees)
    status, asked = lake.person(MEMBER, "POST", "/api/v1/new-page", {
        "title": PAGE, "summary": "How to inspect a transformer.", "kind": "concept", "unit_id": TEAM, "topics": ["substations", "operation"],
    })
    check(status == 202, "a member writes a team page and files it", asked)
    lake.steward_approves(STEWARD, [{"key": "the page", "change_set_id": asked["change_set"]["change_id"]}])
    for wanted, expected in (("electricity,operation", True), ("water", False), ("electricity,construction", False)):
        check(lake.finds(MEMBER, PAGE, topics=wanted) is expected, f"search in {wanted} {'finds' if expected else 'leaves out'} the page")
    check(PAGE in json.dumps(assistant.tool("search", query=PAGE, topics=["substations"])["results"]), "the assistant finds it by topic")
    check(not lake.finds(OTHER_TEAM, PAGE, topics="electricity"), "another team does not find it")


def after_restart(lake: Lake) -> None:
    check(lake.finds(MEMBER, FACT), "the fact is still there after a restart")
    check(lake.finds(MEMBER, PAGE), "so is the page filed under a topic")


def baseline(lake: Lake) -> None:
    person, steward = "riley.patel@meridian.example", "jordan.lee@meridian.example"
    run = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("try_baseline.py")), "--send"], capture_output=True, text=True, encoding="utf-8",
        env=os.environ | {"ECL_URL": lake.base, "ECL_TOKEN": lake.token(person)}, timeout=120,
    )
    asked = re.findall(r"^proposal_id=(\S+)", run.stdout, re.MULTILINE)
    check(run.returncode == 0 and len(asked) == 2, "the baseline makes two proposals, for the person and for their team", [run.stdout[-1500:], run.stderr])
    mine = lake.approve(person, asked[0])
    check({i["status"] for i in mine["items"]} == {"saved"}, "the person's own records are saved at once", mine)
    offered = lake.approve(person, asked[1])
    check({i["status"] for i in offered["items"]} == {"waiting_for_steward"}, "the offer to the team waits for its steward", offered)
    for page in lake.steward_approves(steward, offered["items"]):
        status, seen = lake.person("casey.nguyen@meridian.example", "GET", f"/api/v1/wiki/pages/{page['canonical_key']}")
        check(status == 200 and page["display_name"] in json.dumps(seen, ensure_ascii=False), f"a teammate reads {page['display_name']}", seen)
        check(lake.person("taylor.brooks@meridian.example", "GET", f"/api/v1/wiki/pages/{page['canonical_key']}")[0] == 404, "and another team does not")


if __name__ == "__main__":
    mode = after_restart if "--after-restart" in sys.argv else baseline if "--baseline" in sys.argv else first_day
    mode(Lake(sys.argv[1], sys.argv[2]))
