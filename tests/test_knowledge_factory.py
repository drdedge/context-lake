"""Zero-LLM SHA-256 staleness detection when an evidence file / artifact hash changes
(including CRLF->LF equivalence producing 0 false positives, while actual edits flag stale).
"""

from __future__ import annotations

import inspect
import shutil
from pathlib import Path
from typing import Any

import pytest

from context_storage.sqlite_store import SqliteBitemporalStore
from conftest import (
    FIXTURES_DIR,
)


@pytest.mark.asyncio
async def test_zero_llm_sha256_staleness_detection_and_lf_determinism(tmp_path: Path) -> None:
    """Zero-LLM SHA-256 staleness diff detects mutated evidence while ignoring pure CRLF/LF changes."""
    from context_core.policy import PolicyEngine
    from context_demo import seed_store_from_fixtures

    # Copy fixtures into temp workspace so we can safely mutate a copy without touching repo fixtures!
    temp_repo = tmp_path / "workspace"
    temp_fixtures = temp_repo / "fixtures"
    shutil.copytree(FIXTURES_DIR, temp_fixtures)

    policy = PolicyEngine()
    store = SqliteBitemporalStore(tmp_path / "lake.sqlite3", policy=policy, repo_root=temp_repo)
    try:
        await store.initialize()
        await seed_store_from_fixtures(store)
        diff_fn = store.diff_staleness

        async def _run_diff(root: Path) -> Any:
            dsig = inspect.signature(diff_fn)
            dkw = {k: root for k in ("evidence_root", "repo_root", "base_dir") if k in dsig.parameters}
            res = diff_fn(**dkw)
            return await res if inspect.isawaitable(res) else res

        # 1. Clean baseline -> 0 stale items
        report0 = await _run_diff(temp_repo)
        stale0 = report0.stale_items if hasattr(report0, "stale_items") else report0.get("stale_items", [])
        assert len(stale0) == 0, f"Fresh store should have 0 stale items, got {stale0}"

        # 2. Pure LF -> CRLF line-ending change on a text evidence file MUST NOT trigger false staleness!
        target_ev = temp_fixtures / "uploads" / "analyst_forecast_memo_cinder_logistics.md"
        orig_bytes = target_ev.read_bytes()
        target_ev.write_bytes(orig_bytes.replace(b"\n", b"\r\n"))
        report_crlf = await _run_diff(temp_repo)
        stale_crlf = report_crlf.stale_items if hasattr(report_crlf, "stale_items") else report_crlf.get("stale_items", [])
        assert len(stale_crlf) == 0, f"Pure CRLF line-ending flip falsely triggered staleness: {stale_crlf}"

        # 3. Actual semantic content mutation MUST deterministically flag staleness (zero LLM calls!)
        target_ev.write_bytes(orig_bytes + b"\n## Addendum\nRevised FY2026E leverage to 7.1x.\n")
        report_mut = await _run_diff(temp_repo)
        stale_mut = report_mut.stale_items if hasattr(report_mut, "stale_items") else report_mut.get("stale_items", [])
        assert len(stale_mut) >= 1, "Mutating evidence file content MUST trigger SHA-256 staleness!"
        assert any("cinder" in str(item).lower() for item in stale_mut)
    finally:
        await store.close()
