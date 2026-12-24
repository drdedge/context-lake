"""Time what an assistant does most: search, read a page, read exact lines.

    python scripts/bench_navigation.py [pages] [statements per page]     (default 5000 and 10)

Loads the demo data plus invented pages into a temporary database and prints median milliseconds.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import statistics
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for package in ("core", "adapters", "api", "mcp", "demo"):
    sys.path.insert(0, str(ROOT / "packages" / package))
os.environ.setdefault("AUTH_MODE", "mock")

from context_api.bootstrap import create_runtime_context  # noqa: E402
from context_core.models import Principal, TopicAttachment  # noqa: E402
from context_mcp.curation_tools import tool_read_lake, tool_search_lake  # noqa: E402
from context_mcp.wiki_tools import tool_wiki_structure  # noqa: E402

READER = Principal(
    user_id="user:bench", display_name="Bench", email="bench@meridian.example", groups=frozenset({"firm-all"}), auth_mode="local_mock"
)
WORDS = [a + b for a in "al be cor dun el fin gar har jas kel lor mer".split() for b in "ton line field gate ward brook mark".split()]


async def median_ms(call: Callable[[], Awaitable[Any]], repeats: int = 7) -> tuple[float, Any]:
    result = await call()
    times = []
    for _ in range(repeats):
        start = time.perf_counter()
        result = await call()
        times.append((time.perf_counter() - start) * 1000)
    return round(statistics.median(times), 1), result


async def load(store: Any, pages: int, per_page: int) -> None:
    rnd = random.Random(3)
    state = await store.export_state()
    page = next(e for e in state["entities"] if e.entity_type == "issuer" and e.wall_side.value == "public_side")
    claim = next(
        c for c in state["claims"]
        if c.scope_type == "firm" and c.channel == "fact" and c.acl.wall_side.value == "public_side" and "firm-all" in c.acl.read_acl_groups
        and not c.object_entity_id and c.valid_to is None and c.superseded_at is None and c.epistemic_status == "approved_fact"
    )
    for p in range(pages):
        eid = f"ent:bench-{p}"
        state["entities"].append(page.model_copy(update={
            "entity_id": eid, "canonical_key": f"issuer:bench-{p:05d}", "display_name": f"{rnd.choice(WORDS).title()} {p}",
            "aliases": [], "description": "Invented issuer", "read_acl_groups": ["firm-all"],
        }))
        for s in range(per_page):
            state["claims"].append(claim.model_copy(update={
                "claim_id": f"clm-bench-{p}-{s}", "subject_id": eid, "predicate": f"note_{s}",
                "object_value": " ".join(rnd.choices(WORDS, k=15)) + f" ref{p * per_page + s:06d}",
            }))
        if p % 5 == 0:
            state["topic_attachments"].append(TopicAttachment(
                attachment_id=f"att-bench-{p}", topic_id="topic:fees-terms", target_type="issuer", target_id=eid))
    await store.import_state(state)


async def main(pages: int, per_page: int) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        ctx = await create_runtime_context(
            db_path=Path(tmp) / "bench.sqlite3", runtime_dir=tmp, seed_fixtures=True, storage_module=os.environ.get("ECL_STORAGE"),
        )
        try:
            await load(ctx.registry.store, pages, per_page)
            rt = ctx.mcp_runtime
            key, code = f"issuer:bench-{pages // 2:05d}", f"ref{pages * per_page // 2:06d}"
            out: dict[str, Any] = {"pages": pages, "statements": pages * per_page}

            start = time.perf_counter()
            await tool_search_lake(rt, READER, query=code)
            out["first search after a change"] = round((time.perf_counter() - start) * 1000, 1)
            out["search, one match"], hit = await median_ms(lambda: tool_search_lake(rt, READER, query=code))
            assert hit["results"], "the benchmark's own text was not found"
            out["search, common words"], _ = await median_ms(lambda: tool_search_lake(rt, READER, query="harfield garline cormark"))
            out["web search box"], _ = await median_ms(lambda: rt.retrieval.search("harfi", principal=READER, limit=20), 3)
            out["read a page"], _ = await median_ms(lambda: tool_read_lake(rt, READER, id=key))
            out["top of the wiki"], _ = await median_ms(lambda: tool_wiki_structure(rt, READER), 3)
            out["read a topic's contents"], _ = await median_ms(lambda: tool_read_lake(rt, READER, id="topic:fees-terms"), 3)
            if "ref" in hit["results"][0]:
                pattern = r"harfield \w+ton cor\w+"
                out["search, regex"], _ = await median_ms(lambda: tool_search_lake(rt, READER, query=pattern, match="regex"))
                ref = hit["results"][0]["ref"]
                out["read exact lines"], part = await median_ms(lambda: tool_read_lake(rt, READER, id=ref))
                whole = await tool_read_lake(rt, READER, id=key)
                out["characters returned"] = {"whole page": len(whole["markdown"]), "exact lines": len(part["markdown"])}
            print(json.dumps(out, indent=2))
        finally:
            await ctx.close()


if __name__ == "__main__":
    args = [int(a) for a in sys.argv[1:3]]
    asyncio.run(main(*(args + [5000, 10][len(args) :])))
