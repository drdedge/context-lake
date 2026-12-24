"""Shared pytest fixtures, offline environment hygiene, and contract helpers.

Guarantees:
  - 100% offline execution (strips cloud LLM keys, forces deterministic LLM mode)
  - Strict Windows SQLite file-lock cleanup (always closes stores/engines/SDKs in finally)
  - Real implementations only (no mocking away core/adapter/API/MCP/Agent logic)
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = REPO_ROOT / "fixtures"

# Ensure all workspace packages are importable even if invoked outside pytest pythonpath
for _pkg in ("core", "adapters", "api", "mcp", "demo", "signin"):
    _p = str(REPO_ROOT / "packages" / _pkg)
    if _p not in sys.path:
        sys.path.insert(0, _p)


@pytest.fixture(scope="session", autouse=True)
def enforce_offline_env() -> None:
    """Guarantee all tests run 100% offline with zero external LLM API keys."""
    os.environ["AUTH_MODE"] = "mock"
    os.environ["CONTEXT_LAKE_OFFLINE"] = "1"
    os.environ["LANGSMITH_TRACING"] = "false"
    # Curation regenerates on every read in tests (the throttle has its own test).
    os.environ["ECL_CURATION_MIN_INTERVAL_S"] = "0"
    for secret_key in (
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "LANGSMITH_API_KEY",
        "CONTEXT_TRACING_LANGSMITH",
        "CONTEXT_TRACING_INTERNAL_OTLP_ENDPOINT",
        "CONTEXT_TRACE_CONTENT",
    ):
        os.environ.pop(secret_key, None)


@pytest.fixture
def direct_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Send an assistant's changes straight to the approval rules, to test the rules themselves.

    By default the user approves first (ADR-017); tests/test_proposals.py covers that, and the rules after it.
    """
    monkeypatch.setenv("ECL_ASSISTANT_CHANGES", "direct")


def load_json_fixture(rel_path: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / rel_path).read_text(encoding="utf-8"))


def lf_sha256(path: Path) -> str:
    raw = path.read_bytes()
    text_exts = {".json", ".md", ".csv", ".yml", ".yaml", ".txt", ".py"}
    if path.suffix.lower() in text_exts:
        raw = raw.replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


def parse_utc(ts: str) -> datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def mock_headers(
    user_id: str,
    *,
    actor_mode: str = "obo",
    channel_mode: str = "direct",
    groups_overage: bool = False,
    if_match: str | None = None,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    headers = {
        "X-Mock-User": user_id,
        "X-Mock-Actor-Mode": actor_mode,
        "X-Mock-Channel-Mode": channel_mode,
    }
    if groups_overage:
        headers["X-Mock-Groups-Overage"] = "true"
    if if_match is not None:
        headers["If-Match"] = if_match
    if extra:
        headers.update(extra)
    return headers


def get_create_app() -> Any:
    from context_api.app import create_app

    return create_app


def build_principal_from_fixture(
    user_id: str,
    *,
    actor_mode: str = "obo",
    channel_mode: str = "direct",
    resolve_overage: bool = True,
) -> Any:
    """Build a canonical context_core Principal model from fixtures/principals.json."""
    from context_core.models import Principal

    principals_doc = load_json_fixture("principals.json")
    rec = next(p for p in principals_doc["principals"] if p["user_id"] == user_id)
    groups: list[str] = list(rec.get("groups", []))
    overage_resolved = False
    if rec.get("groups_overage") and resolve_overage:
        core_groups = list(rec["directory_core_groups"])
        prefix = rec["directory_extra_group_prefix"]
        extra = [f"{prefix}{i:03d}" for i in range(1, int(rec["directory_extra_group_count"]) + 1)]
        groups = core_groups + extra
        overage_resolved = True

    return Principal(
        user_id=rec["user_id"],
        display_name=rec["display_name"],
        email=rec["email"],
        roles=frozenset(rec.get("roles", [])),
        groups=frozenset(groups),
        wall_side=rec["wall_side"],
        auth_mode="local_mock",
        actor_mode=actor_mode,
        channel_mode=channel_mode,
        revoked=bool(rec.get("revoked", False)),
        groups_overage_resolved=overage_resolved,
    )


@pytest.fixture
def principals_fixture() -> dict[str, Any]:
    return load_json_fixture("principals.json")


@pytest.fixture
def postgres_url() -> Any:
    """Makes the URL of a new, empty PostgreSQL schema. The same name gives the same schema within a test."""
    url = os.environ.get("ECL_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("ECL_TEST_POSTGRES_URL is not set")
    from sqlalchemy import create_engine, make_url, text

    base = make_url(url).set(drivername="postgresql+psycopg")
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    schemas: dict[str, str] = {}

    def make(name: Any = None) -> Any:
        key = str(name or uuid.uuid4())
        if key not in schemas:
            schemas[key] = f"test_{uuid.uuid4().hex}"
            with admin.connect() as conn:
                conn.execute(text(f"CREATE SCHEMA {schemas[key]}"))
        return base.update_query_dict({"options": f"-csearch_path={schemas[key]}"})

    yield make
    with admin.connect() as conn:
        for schema in schemas.values():
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
    admin.dispose()


@pytest.fixture(autouse=True)
def _postgres_instead_of_sqlite(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """With ECL_TEST_POSTGRES_URL set, every test that starts the app runs on PostgreSQL (CI does this too)."""
    if not os.environ.get("ECL_TEST_POSTGRES_URL"):
        return
    from context_api import bootstrap
    from context_storage.postgres_store import open_postgres

    url = request.getfixturevalue("postgres_url")
    monkeypatch.setattr(bootstrap, "open_sqlite", lambda path=None, **kw: open_postgres(url(path), wait=2.0, **kw))


@pytest.fixture
async def api_app(tmp_path: Path):
    """Create an isolated seeded FastAPI app instance with guaranteed teardown."""
    create_app = get_create_app()
    db_path = tmp_path / "context_lake_test.sqlite3"
    snap_dir = tmp_path / "snapshots"
    upload_dir = tmp_path / "uploads"

    # Pass isolated directories via supported kwargs or env fallback
    import inspect

    sig = inspect.signature(create_app)
    kwargs: dict[str, Any] = {}
    param_map = {
        "db_path": db_path,
        "runtime_dir": tmp_path,
        "repo_root": REPO_ROOT,
        "auth_mode": "mock",
        "seed_fixtures": True,
    }
    for key, val in param_map.items():
        if key in sig.parameters:
            kwargs[key] = val

    prev_env = {
        k: os.environ.get(k)
        for k in (
            "CONTEXT_LAKE_DB_PATH",
            "CONTEXT_LAKE_DATA_DIR",
            "CONTEXT_LAKE_SNAPSHOT_DIR",
            "CONTEXT_LAKE_UPLOAD_DIR",
        )
    }
    os.environ["CONTEXT_LAKE_DB_PATH"] = str(db_path)
    os.environ["CONTEXT_LAKE_DATA_DIR"] = str(tmp_path)
    os.environ["CONTEXT_LAKE_SNAPSHOT_DIR"] = str(snap_dir)
    os.environ["CONTEXT_LAKE_UPLOAD_DIR"] = str(upload_dir)

    app = create_app(**kwargs)
    ready = asyncio.Event()
    stop = asyncio.Event()
    startup_err: list[BaseException] = []

    async def _run_lifespan() -> None:
        try:
            async with app.router.lifespan_context(app):
                ready.set()
                await stop.wait()
        except BaseException as exc:
            startup_err.append(exc)
            ready.set()

    lifespan_task = asyncio.create_task(_run_lifespan())
    await ready.wait()
    if startup_err:
        await lifespan_task
        raise startup_err[0]
    try:
        yield app
    finally:
        stop.set()
        await lifespan_task
        for k, v in prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@pytest.fixture
async def api_client(api_app):
    """Async HTTPX client bound directly to the live FastAPI ASGI app."""
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
