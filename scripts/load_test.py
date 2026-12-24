#!/usr/bin/env python3
"""Load a lake the size of a real firm: 400 people, 30,000 pages, reading and writing at the same time.

Four steps. All but ``fill`` need only the standard library. ``fill`` runs where the packages are installed, so
in the image, on an empty volume. Everything is invented.
The lake needs ``ECL_PORTAL_HEADER_PREFIX=X-Portal-``.

  python scripts/load_test.py people > org.yaml
  python scripts/load_test.py fill [pages]                             (with the settings of the container)
  python scripts/load_test.py run http://127.0.0.1:8000/ecl example/ecl [seconds] [requests per second]
  python scripts/load_test.py agents http://127.0.0.1:8000/ecl example/ecl [seconds] [how many at once]

``run`` is people and assistants together, arriving on time however long the earlier ones take. ``agents`` is only
assistants on the MCP tools: each does one task after another and stops to think for about 3 seconds between calls.
"""

from __future__ import annotations

import asyncio
import collections
import concurrent.futures
import json
import os
import random
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

TEAMS, PER_TEAM, UNITS = 40, 10, 5
STARTS, ENDS = "al be cor dun el fin gar har jas kel lor mer".split(), "ton line field gate ward brook mark".split()
WORDS = [a + b + c for a in STARTS for b in STARTS for c in ENDS]  # 1,008 of them, so that a word finds some pages, not most


def person(n: int) -> str:
    return f"p{n:03d}@loadtest.example"


def people() -> None:
    out: dict[str, Any] = {
        "firm": {"id": "firm", "name": "Load Test Partners", "stewards": [person(0)]},
        "units": [{"id": f"bu-{u}", "kind": "bu", "parent": "firm", "name": f"Unit {u}", "stewards": [person(u * 80)]} for u in range(UNITS)],
        "identities": [{"email": person(n), "display_name": f"Person {n:03d}", "wall_side": "public_side"} for n in range(TEAMS * PER_TEAM)],
    }
    out["identities"][0] |= {"wall_side": "above_the_wall", "groups": ["compliance-oversight"]}
    for t in range(TEAMS):
        members = [person(t * PER_TEAM + i) for i in range(PER_TEAM)]
        out["units"].append({"id": f"team-{t}", "kind": "team", "parent": f"bu-{t % UNITS}", "name": f"Team {t}", "stewards": members[:1], "members": members})
    print(json.dumps(out, indent=1))  # JSON is YAML too


async def fill(pages: int) -> None:
    from context_api.bootstrap import create_runtime_context
    from context_core.org import OrgDirectory

    start = time.perf_counter()
    ctx = await create_runtime_context(
        db_path=os.environ["CONTEXT_LAKE_DB"], runtime_dir=os.environ["CONTEXT_LAKE_RUNTIME_DIR"], seed_fixtures=True,
        org=OrgDirectory.load(os.environ["ECL_ORG_CONFIG"]),
    )
    rnd, store = random.Random(3), ctx.registry.store
    state = await store.export_state()
    page = next(e for e in state["entities"] if e.entity_type == "issuer" and e.wall_side.value == "public_side")
    claim = next(
        c for c in state["claims"]
        if c.scope_type == "firm" and c.channel == "fact" and c.acl.wall_side.value == "public_side" and "firm-all" in c.acl.read_acl_groups
        and not c.object_entity_id and c.valid_to is None and c.superseded_at is None and c.epistemic_status == "approved_fact"
    )
    for p in range(pages):
        groups = ["firm-all"] if p % 3 == 0 else [f"unit:team-{p % TEAMS}"]  # a third for everyone, the rest for one team
        state["entities"].append(page.model_copy(update={
            "entity_id": f"ent:load-{p}", "canonical_key": f"issuer:load-{p:05d}", "display_name": f"{rnd.choice(WORDS).title()} {p}",
            "aliases": [], "description": "Invented issuer", "read_acl_groups": groups,
        }))
        for s in range(2):
            state["claims"].append(claim.model_copy(update={
                "claim_id": f"clm-load-{p}-{s}", "subject_id": f"ent:load-{p}", "predicate": f"note_{s}",
                "object_value": " ".join(rnd.choices(WORDS, k=15)) + f" ref{p:06d}",
                "acl": claim.acl.model_copy(update={"read_acl_groups": groups}),
            }))
    await store.import_state(state)
    await ctx.close()
    print(f"{pages} pages and {pages * 2} statements in {time.perf_counter() - start:.0f} s")


class Load:
    def __init__(self, base: str, slug: str) -> None:
        self.base, self.slug = base.rstrip("/"), slug
        self.times: dict[str, list[float]] = collections.defaultdict(list)
        self.wrong: collections.Counter[str] = collections.Counter()
        self.lock = threading.Lock()
        self.tokens: dict[int, str] = {}

    def call(self, name: str, who: int, method: str, path: str, body: Any = None, *, token: bool = False) -> Any:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        headers |= {"Authorization": f"Bearer {self.tokens[who]}"} if token else {"X-Portal-Email": person(who), "X-Portal-App": self.slug}
        request = urllib.request.Request(self.base + path, method=method, headers=headers, data=None if body is None else json.dumps(body).encode())
        start, status = time.perf_counter(), "no answer"
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return json.loads(answer.read() or b"null")
        except urllib.error.HTTPError as exc:
            status = str(exc.code)
        except (OSError, ValueError) as exc:
            status = type(exc).__name__
        finally:
            took = time.perf_counter() - start
            with self.lock:
                self.times[name].append(took)
        with self.lock:
            self.wrong[f"{name}: {status}"] += 1
        return None

    def one(self, n: int) -> None:
        """What one person or assistant does next. One in ten writes."""
        rnd = random.Random(n)
        who, kind, words = rnd.randrange(TEAMS * PER_TEAM), rnd.random(), rnd.sample(WORDS, 2)
        helper = rnd.choice(list(self.tokens))
        page = rnd.randrange(0, 9000, 3)
        if kind < 0.25:
            self.call("person opens a page", who, "GET", f"/api/v1/wiki/pages/issuer:load-{page:05d}")
        elif kind < 0.40:
            self.call("person searches", who, "GET", "/api/v1/search?" + urllib.parse.urlencode({"q": words[0]}))
        elif kind < 0.44:  # what the web app fetches when someone opens it
            self.call("home: list of pages", who, "GET", "/api/v1/entities?limit=500")
            self.call("home: topics", who, "GET", "/api/v1/topics")
            self.call("home: hierarchies", who, "GET", "/api/v1/hierarchies")
            self.call("home: inbox", who, "GET", "/api/v1/curation/inbox?role=mine")
        elif kind < 0.60:
            self.call("assistant starts a session", helper, "GET", "/agent/v1/context", token=True)
        elif kind < 0.80:
            args = {"name": "search", "arguments": {"query": " ".join(words)}}
            self.call("assistant searches over MCP", helper, "POST", "/mcp/", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": args}, token=True)
        elif kind < 0.90:
            self.call("assistant reads a page", helper, "GET", f"/agent/v1/read?id=issuer:load-{page:05d}", token=True)
        elif kind < 0.99:
            self.call("assistant saves a note", helper, "POST", "/agent/v1/notes", {"key": f"load-{n}", "content": f"Check the {words[0]} file before the {words[1]} report"}, token=True)
        else:
            item = {"key": f"k{n}", "kind": "fact", "to": f"team-{helper // PER_TEAM}", "text": f"The {words[0]} report number {n} is filed by {words[1]}"}
            asked = self.call("assistant proposes", helper, "POST", "/agent/v1/proposals", {"title": f"Load {n}", "skill": f"load-{n}", "items": [item]}, token=True)
            shown = asked and self.call("person opens the proposal", helper, "GET", f"/api/v1/proposals/{asked['proposal_id']}")
            if shown:
                self.call("person approves", helper, "POST", f"/api/v1/proposals/{asked['proposal_id']}/approve", {"version": shown["version"], "items": [{"key": item["key"], "include": True}]})

    def tool(self, who: int, name: str, arguments: dict[str, Any], label: str = "") -> Any:
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
        answer = self.call(label or name, who, "POST", "/mcp/", body, token=True) or {}
        result = answer.get("result") or {}
        if answer and (result.get("isError") or not result):
            with self.lock:
                self.wrong[f"{label or name}: refused"] += 1
        return result.get("structuredContent") or {}

    def agent(self, who: int, until: float) -> None:
        """One assistant at work until the time is up: the calls real agents make in evals/navigation."""
        rnd = random.Random(who)

        def think() -> bool:
            time.sleep(rnd.uniform(2, 4))
            return time.perf_counter() < until

        time.sleep(rnd.uniform(0, 3))
        while time.perf_counter() < until:
            self.tool(who, "get_context", {"task": "answer a question"})
            for _ in range(2):
                if not think():
                    return
                found = self.tool(who, "search", {"query": " ".join(rnd.sample(WORDS, 2))}).get("results") or [{"ref": "unit:firm"}]
                if not think():
                    return
                self.tool(who, "read", {"id": rnd.choice(found)["ref"]}, "read a search result")
            if not think():
                return
            self.tool(who, "read", {"id": f"issuer:load-{rnd.randrange(0, 9000, 3):05d}"}, "read a page")
            if not think():
                return
            self.tool(who, "find_data", {"what": "fund AUM"})
            if not think():
                return

    def make_tokens(self, every: int) -> None:
        for who in range(0, TEAMS * PER_TEAM, every):
            self.tokens[who] = self.call("make a token", who, "POST", "/api/v1/tokens", {"name": "load"})["token"]
        self.times.clear()

    def agents(self, seconds: int, many: int) -> int:
        self.make_tokens(every=1)
        start = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(many) as pool:
            for n in range(many):
                pool.submit(self.agent, n % (TEAMS * PER_TEAM), start + seconds)
        return self.report(time.perf_counter() - start)

    def run(self, seconds: int, rate: float) -> int:
        self.make_tokens(every=5)
        start = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(200) as pool:
            for n in range(int(seconds * rate)):  # requests arrive on time, however long the earlier ones take
                time.sleep(max(0.0, start + n / rate - time.perf_counter()))
                pool.submit(self.one, n + int(start) * 1000)
        return self.report(time.perf_counter() - start)

    def report(self, took: float) -> int:
        done = sum(map(len, self.times.values()))
        print(f"{done} requests in {took:.0f} s ({done / took:.1f} a second)\n{'':32}{'count':>7}{'median':>9}{'95%':>9}{'slowest':>9}  ms")
        for name, times in sorted(self.times.items()):
            ms = sorted(t * 1000 for t in times)
            print(f"{name:32}{len(ms):7}{statistics.median(ms):9.0f}{ms[int(len(ms) * 0.95)]:9.0f}{ms[-1]:9.0f}")
        print("errors:", dict(self.wrong) or "none")
        return int(bool(self.wrong))


if __name__ == "__main__":
    step, rest = sys.argv[1], sys.argv[2:]
    if step == "people":
        people()
    elif step == "fill":
        asyncio.run(fill(int(rest[0]) if rest else 30000))
    elif step == "agents":
        sys.exit(Load(rest[0], rest[1]).agents(int(rest[2]) if len(rest) > 2 else 60, int(rest[3]) if len(rest) > 3 else 50))
    else:
        sys.exit(Load(rest[0], rest[1]).run(int(rest[2]) if len(rest) > 2 else 60, float(rest[3]) if len(rest) > 3 else 20))
