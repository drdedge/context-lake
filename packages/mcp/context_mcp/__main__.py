"""Stdio entrypoint for Enterprise Context Lake FastMCP server (`python -m context_mcp`)."""

from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path

from context_mcp.server import create_primitive_mcp_server


async def _run_stdio(user_id: str, channel_mode: str, actor_mode: str) -> None:
    from context_api.bootstrap import create_runtime_context

    db_path = os.environ.get("CONTEXT_LAKE_DB")
    if os.environ.get("ENVIRONMENT", "").lower() == "production" and (not db_path or db_path == ":memory:"):
        raise SystemExit("Refusing to run with an in-memory database when ENVIRONMENT=production; set CONTEXT_LAKE_DB")
    ctx = await create_runtime_context(
        db_path=db_path,
        fixtures_dir=Path(os.environ.get("CONTEXT_LAKE_FIXTURES", "fixtures")),
        default_user_id=user_id,
        default_channel_mode=channel_mode,
        default_actor_mode=actor_mode,
    )
    try:
        server = create_primitive_mcp_server(ctx.mcp_runtime)
        await server.run_stdio_async()
    finally:
        await ctx.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Enterprise Context Lake FastMCP stdio server")
    parser.add_argument(
        "--user",
        default=os.environ.get("CONTEXT_LAKE_MOCK_USER", "user:public-analyst"),
    )
    parser.add_argument(
        "--channel-mode",
        choices=("direct", "shared"),
        default=os.environ.get("CONTEXT_LAKE_CHANNEL_MODE", "direct"),
    )
    parser.add_argument(
        "--actor-mode",
        choices=("obo", "service"),
        default=os.environ.get("CONTEXT_LAKE_ACTOR_MODE", "obo"),
    )
    args = parser.parse_args()
    asyncio.run(_run_stdio(args.user, args.channel_mode, args.actor_mode))


if __name__ == "__main__":
    main()
