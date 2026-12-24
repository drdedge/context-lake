#!/usr/bin/env python3
"""Record what the real server says about the invented firm in content.py, for the demo that runs without a server.

It fills an empty lake, lets an assistant file its proposal, then answers the steward's decisions every possible way
and keeps each answer the web app could ask for. server.ts plays them back. Run it after changing content.py or the API:

  .venv/bin/python apps/web/demo/build_data.py
"""

from __future__ import annotations

import asyncio
import itertools
import json
import os
import sqlite3
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), *(str(ROOT / "packages" / p) for p in ("core", "storage", "query", "api", "mcp", "demo", "signin"))]

import content as c  # noqa: E402

LENSES = ("topic", "app", "skill", "project", "issuer", "fund_hierarchy")
VOLATILE = {"receipt_id": "demo", "data_epoch": 1, "policy_epoch": 1, "generated_at": "", "fingerprint": ""}
SIGN_IN = (c.PRIYA, c.OWEN)  # the people a visitor can be
STARTED = "2026-01-05T09:00:00Z"


def eid(key: str) -> str:
    return "ent:" + key.replace(":", "-")


def fixtures(root: Path) -> None:
    """The firm in the shape the demo seeder reads."""
    acl = {"wall_side": "public_side", "read_acl_groups": ["firm-all"], "write_acl_groups": ["fund-stewards"]}

    def entity(kind: str, key: str, name: str, summary: str, _topics: list[str], **attributes: Any) -> dict[str, Any]:
        return {"entity_id": eid(key), "entity_type": kind, "canonical_key": key, "display_name": name, "aliases": attributes.get("record", {}).get("also_called", []),
                "description": summary, "owner_group": "fund-stewards", **acl, "status": "active",
                "attributes": {"home_unit_id": "firm", **attributes}, "created_at": STARTED, "updated_at": STARTED}

    names = {key: name for _, key, name, _, _ in c.PAGES}
    entities = [entity(*row) for row in c.PAGES]
    entities += [entity(kind, key, r["name"], r["summary"], topics, record={"schema": 1, **r}) for kind, key, topics, r in c.RECORDS]

    for kind, key, topics, r in c.TEAM_RECORDS:
        readers = {"read_acl_groups": [f"unit:{c.TEAM}"], "write_acl_groups": [f"unit:{c.TEAM}:stewards"], "owner_group": f"unit:{c.TEAM}:stewards"}
        entities.append(entity(kind, key, r["name"], r["summary"], topics, record={"schema": 1, **r}, home_unit_id=c.TEAM) | readers)

    def claim(cid: str, subject: str, predicate: str, value: str, *, source: str = "Fund agreement", scope: tuple[str, str] = ("firm", "firm"), **more: Any) -> dict[str, Any]:
        linked = value in names
        readers = ["firm-all"] if scope[0] == "firm" else [f"unit:{scope[1]}"]
        return {"claim_id": cid, "subject_id": subject, "predicate": predicate, "object_value": value, "object_entity_id": eid(value) if linked else None, "context_purpose": "general",
                "scope_type": scope[0], "scope_id": scope[1], "channel": "fact", "epistemic_status": "approved_fact", "is_mandatory": False,
                "facets": {"domain_nature": "non_financial", "modality": "qualitative", "epistemic_temporal": "actual", "ingestion_channel": "human_authored"},
                "provenance": {"source_system": source}, "acl": acl | {"read_acl_groups": readers, "evidence_acl_groups": readers},
                "valid_from": STARTED, "valid_to": None, "recorded_at": STARTED, "superseded_at": None, "created_by": c.OWEN, **more}

    claims = [claim(f"fact-{n}", eid(page), predicate, value) for n, (page, predicate, value) in enumerate(c.FACTS)]
    page, predicate, sides = c.DISAGREEMENT
    claims += [claim(f"side-{n}", eid(page), predicate, value, source=source) for n, (value, source) in enumerate(sides)]
    claims += [
        claim(f"rule-{n}", f"ent-unit-{unit}", "rule", text, source="Firm handbook", scope=(kind, unit), channel="directive", is_mandatory=must, epistemic_status="convention")
        for n, (kind, unit, text, must) in enumerate(c.RULES)
    ]
    conflict = {"conflict_set_id": "disagreement", "subject_id": eid(page), "predicate": predicate, "context_purpose": "general", "scope_type": "firm", "scope_id": "firm", "status": "open",
                "claim_ids": [f"side-{n}" for n in range(len(sides))], "created_at": STARTED, "summary": "The fund agreement and the old reporting calendar give different deadlines."}
    notes = [{"memory_id": f"note-{key}", "user_id": c.PRIYA, "scope_type": "user", "key": key, "content": text, "tags": []} for key, text in c.NOTES]
    people = [{"user_id": u, "display_name": name, "email": f"{name.lower().replace(' ', '.')}@tidewell.example", "role_summary": role, "roles": ["reader"],
               "wall_side": "public_side", "groups": ["firm-all"], "revoked": False, "groups_overage": False} for u, name, role in c.PEOPLE]

    out = root / "fixtures"
    (out / "extracts").mkdir(parents=True)
    (out / "knowledge_factory").mkdir()
    (out / "principals.json").write_text(json.dumps({"schema_version": "1.0", "firm": "Tidewell Credit Partners", "principals": people}))
    for name, doc in {"admin": {"entities": entities}, "crm": {}, "oms_pms": {}, "gips_reporting": {"claims": claims, "conflict_sets": [conflict]}}.items():
        (out / "extracts" / f"{name}_extract.json").write_text(json.dumps(doc))
    (out / "extracts" / "operations_and_ontology_seed.json").write_text(json.dumps({"personal_memories": notes}))
    for slug, title, topics, body in c.GUIDES:
        front = {"id": f"kf:{slug}", "knowledge_kind": "domain_knowledge", "display_name": title, "topics": topics}
        (out / "knowledge_factory" / f"{slug}.md").write_text("---\n" + json.dumps(front) + "\n---\n" + body)


@asynccontextmanager
async def lake(root: Path, db: Path):
    from context_api.app import create_app

    app = create_app(db_path=db, runtime_dir=root, repo_root=root, seed_fixtures=not db.exists(), auth_mode="mock", default_user_id=None, org_config=HERE / "org.yaml")
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://demo", timeout=60) as client:
        yield client


async def ask(client: httpx.AsyncClient, who: str, path: str, body: Any = None, method: str | None = None) -> Any:
    r = await client.request(method or ("GET" if body is None else "POST"), path, json=body, headers={"X-Mock-User": who})
    if r.status_code >= 400:
        raise SystemExit(f"{who} {path}: {r.status_code} {r.text}")
    return r.json() if "json" in r.headers.get("content-type", "") else r.text


def steady(value: Any) -> Any:
    """Drop what differs between two runs that say the same thing."""
    if isinstance(value, dict):
        return {k: VOLATILE.get(k, steady(v)) for k, v in value.items()}
    return [steady(v) for v in value] if isinstance(value, list) else value


#: Pages whose history or links a decision can change. The others are recorded once, at the start.
TOUCHED = {"src:attribution-report", "src:fund-returns", "app:prismwork", "app:deedbox", f"unit:{c.TEAM}", c.DISAGREEMENT[0]}


async def everything(client: httpx.AsyncClient, who: str, *, all_history: bool) -> dict[str, Any]:
    """Every answer that depends on what the wiki holds, by path."""
    out: dict[str, Any] = {}

    async def keep(path: str) -> Any:
        try:
            out[path] = steady(await ask(client, who, path))
        except SystemExit as exc:
            if ": 404 " not in str(exc):
                raise
        return out.get(path)

    for path in ("/healthz", "/api/v1/me", "/api/v1/personas", "/api/v1/topics", "/api/v1/hierarchies", "/api/v1/conflicts", "/api/v1/layers/me", "/api/v1/layers/me/claude.md",
                 "/api/v1/new-page", "/api/v1/vocabularies/entity_type/terms", "/api/v1/memory/watchlist", "/api/v1/memory/notes", "/api/v1/inbox", "/api/v1/tools"):
        await keep(path)
    if out["/api/v1/me"]["steward_units"]:
        await keep("/api/v1/usage")
        for part in ("", "/log", "/findings"):
            await keep(f"/api/v1/agents{part}")
    for lens in LENSES:
        await keep(f"/api/v1/graph?lens={lens}")
    for topic in out["/api/v1/topics"]["topics"]:
        for part in ("items", "contents"):
            await keep(f"/api/v1/topics/{topic['slug']}/{part}")
    for slug, *_ in c.GUIDES:
        await keep(f"/api/v1/guides/{quote(f'kf:{slug}', safe='')}")
    for e in (await keep("/api/v1/entities?limit=500"))["items"]:
        key, ident = quote(e["canonical_key"], safe=""), quote(e["entity_id"], safe="")
        await keep(f"/api/v1/entities/{key}")
        if page := await keep(f"/api/v1/wiki/pages/{key}"):
            out[f"/api/v1/wiki/pages/{key}"] = {"page": page["page"]}
        if not all_history and e["entity_id"].startswith("ent:") and e["canonical_key"] not in TOUCHED:
            continue
        await keep(f"/api/v1/map/impact/{ident}")
        records = [("entity", ident)] + [("claim", quote(s["record_id"], safe="")) for s in (await keep(f"/api/v1/history/claim-slots/{ident}"))["slots"]]
        for kind, rid in records:
            history = await keep(f"/api/v1/history/{kind}/{rid}")
            if history and history["versions"]:
                await keep(f"/api/v1/history/{kind}/{rid}/diff")
    out["/api/v1/personas"]["personas"] = [p for p in out["/api/v1/personas"]["personas"] if p["user_id"] in SIGN_IN]
    return out


async def waiting(client: httpx.AsyncClient) -> dict[str, Any]:
    """The queue as each person sees it, with every change set in full."""
    out: dict[str, Any] = {}
    for who in SIGN_IN:
        inboxes = [await ask(client, who, f"/api/v1/curation/inbox?role={role}") for role in ("mine", "steward")]
        assert not any(box[part] for box in inboxes for part in ("suggestions", "recent_auto_merges")), inboxes  # server.ts leaves these empty
        rows = {r["change_set_id"]: r for box in inboxes for r in box["awaiting_approval"]}
        out[who] = {"awaiting": list(rows.values()), "changes": [(await ask(client, who, f"/api/v1/change-sets/{i}"))["change_set"] for i in rows]}
    return out


def copy_lake(old: Path, new: Path) -> None:
    """Pages and history are two files. A plain copy would miss what is still in a write-ahead log."""
    from context_storage.sqlite_store import ledger_path_for

    for a, b in ((old, new), (ledger_path_for(old), ledger_path_for(new))):
        with closing(sqlite3.connect(a)) as source, closing(sqlite3.connect(b)) as copy:
            source.backup(copy)


def after_decisions(outcome: tuple[Path, dict[str, str], tuple[str, ...], int | None]) -> tuple[str, dict[str, Any]]:
    """The whole wiki once the steward has approved these items and settled the disagreement this way."""
    root, change, keys, winner = outcome
    name = ",".join([*keys, *([] if winner is None else [f"side-{winner}"])])

    async def run() -> dict[str, Any]:
        db = root / f"state-{name}.db"
        copy_lake(root / "decided.db", db)
        async with lake(root, db) as client:
            for key in keys:
                done = await ask(client, c.OWEN, f"/api/v1/change-sets/{change[key]}/approve", {})
                assert done["change_set"]["status"] == "merged", done
            if winner is not None:
                await ask(client, c.OWEN, "/api/v1/conflicts/disagreement/resolve", {"winning_claim_id": f"side-{winner}", "rationale": "The fund agreement is the signed document."})
            return {who: await everything(client, who, all_history=not name) for who in SIGN_IN}

    return name, asyncio.run(run())


async def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        fixtures(root)
        first, decided = root / "first.db", root / "decided.db"
        async with lake(root, first) as client:
            for key, topics in [(p[1], p[4]) for p in c.PAGES] + [(r[1], r[2]) for r in (*c.RECORDS, *c.TEAM_RECORDS)]:
                filed = await ask(client, c.OWEN, f"/api/v1/filing/{quote(key, safe='')}", {"topics": topics}, "PUT")
                assert filed["change_set"]["status"] == "merged", filed
            page, words, why = c.COLLEAGUE_EDIT
            await ask(client, c.LENA, "/api/v1/change-sets", {"title": f"Edit {next(p[2] for p in c.PAGES if p[1] == page)}", "reason": why,
                                                                "items": [{"record_type": "entity", "op": "upsert", "record_id": eid(page), "payload": {"description": words}}]})
            filed = await ask(client, c.PRIYA, "/agent/v1/proposals", c.PROPOSAL)
            pid, refused = filed["proposal_id"], [i for i in filed["items"] if i["status"] != "ready"]
            assert [i["key"] for i in refused] == ["aum-figure"], refused
            asked = await ask(client, c.PRIYA, f"/api/v1/proposals/{pid}")
            listed = (await ask(client, c.PRIYA, "/api/v1/proposals"))["proposals"]
            before = await waiting(client)
            answer = {"version": asked["version"], "items": [{"key": i["key"], "include": True} for i in asked["items"] if i["status"] == "ready"]}
            done = await ask(client, c.PRIYA, f"/api/v1/proposals/{pid}/approve", answer)
            after = await waiting(client)
        copy_lake(first, decided)

        change = {i["key"]: i["change_set_id"] for i in done["items"] if i["status"] == "waiting_for_steward"}
        assert set(change) == {"attribution-check", "deadlines", "market-paragraph"}, done
        outcomes = list(itertools.product([k for size in range(4) for k in itertools.combinations(sorted(change), size)], [None, *range(len(c.DISAGREEMENT[2]))]))
        with ProcessPoolExecutor(max_workers=max(1, (os.cpu_count() or 2) - 1)) as pool:
            states = dict(pool.map(after_decisions, [(root, change, keys, winner) for keys, winner in outcomes]))

    bodies: dict[str, int] = {}

    def index(answers: dict[str, Any], against: dict[str, int] | None = None) -> dict[str, int]:
        found = {path: bodies.setdefault(json.dumps(body, ensure_ascii=False, separators=(",", ":")), len(bodies)) for path, body in answers.items()}
        return {p: i for p, i in found.items() if against is None or against.get(p) != i}

    start = {who: index(states[""][who]) for who in SIGN_IN}
    doc = {
        "built": json.dumps(before)[json.dumps(before).index('"created_at": "') + 15:][:10],
        "proposal": {"asked": asked, "listed": listed[0], "done": done, "change": change, "refused": refused[0]["reasons"][0]},
        "queue": {"before": before, "after": after},
        "start": start,
        "states": {name: {who: index(answers[who], start[who]) for who in answers} for name, answers in states.items() if name},
    }
    lines = ",\n".join(bodies)
    (HERE / "public").mkdir(exist_ok=True)
    (HERE / "public" / "data.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":"))[:-1] + ',"bodies":[\n' + lines + "\n]}\n", encoding="utf-8")
    print(f"{len(bodies)} answers, {(HERE / 'public' / 'data.json').stat().st_size // 1024} KB")


if __name__ == "__main__":
    asyncio.run(main())
