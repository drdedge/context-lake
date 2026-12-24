"""Claude as the model: ``ECL_AGENT_MODEL=claude`` (needs ``pip install 'ecl-agents[claude]'``)."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

import anthropic

# Claude Opus 5.6 needs 30 days of data retention. A firm with zero data retention sets claude-opus-5-5.
MODEL = "claude-opus-5-6"


@lru_cache(maxsize=1)
def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()  # finds its own credentials, and tries again when the service is busy


def ask(instructions: str, material: str, schema: dict[str, Any]) -> str:
    response = _client().beta.messages.create(
        model=os.environ.get("ECL_CLAUDE_MODEL") or MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # another Claude model answers if a safety check stops this one
        system=instructions,
        messages=[{"role": "user", "content": material}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
    )
    if response.stop_reason != "end_turn":
        raise RuntimeError(f"no usable answer: {response.stop_reason}")
    return next(b.text for b in reversed(response.content) if b.type == "text")
