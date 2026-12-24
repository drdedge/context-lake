"""One run of one job: ask the lake what there is to look at, judge each thing, file what is worth a person's time.

A run keeps nothing between times. What was already filed or decided is remembered by the lake, so a run can be stopped,
repeated or started twice without harm. That makes it a safe step for cron, Airflow, Prefect or an always-on loop.
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import import_module
from typing import Any

from ecl_agents.judge import Ask, BadAnswer, judge_change, judge_finding
from ecl_agents.lake import Lake, LakeError, Refused

JOBS = ("pages", "consistency", "gaps", "proposals")
_TRACING = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2")


class SetupError(Exception):
    """Something in the settings has to be put right by a person first."""


@dataclass(frozen=True)
class Settings:
    ask: Ask | None = None  # no model: report what the lake's own rules found
    private_model: bool = False  # the firm has said that this model may see private-side text
    limit: int = 10
    tracing: bool = False  # a tracer such as LangSmith is on in this process

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        try:
            limit = int(env.get("ECL_AGENT_LIMIT") or 10)
        except ValueError as exc:
            raise SetupError("ECL_AGENT_LIMIT must be a number") from exc
        return cls(
            ask=load_model(env.get("ECL_AGENT_MODEL") or "none"), private_model=env.get("ECL_AGENT_PRIVATE_MODEL", "").strip().lower() == "allowed",
            limit=limit, tracing=any(env.get(name, "").strip().lower() not in ("", "0", "false", "no", "off") for name in _TRACING),
        )


def load_model(spec: str) -> Ask | None:
    """``none``, ``claude``, or ``package.module:function`` for any other model."""
    if spec == "none":
        return None
    module, _, name = ("ecl_agents.claude:ask" if spec == "claude" else spec).partition(":")
    try:
        found = getattr(import_module(module), name or "ask")
    except (ImportError, AttributeError) as exc:
        raise SetupError(f"Cannot load the model {spec!r}: {exc}") from exc
    if not callable(found):
        raise SetupError(f"The model {spec!r} is not a function")
    return found


def _by_rule(job: str, w: dict[str, Any]) -> dict[str, Any] | None:
    """Without a model: pass on what the lake's rules found. Never "no concerns", because nobody has read it."""
    if job != "proposals":
        return {
            "tool": "report", "kind": w["kind"], "subject": w["subject"]["id"], "related": [r["id"] for r in w["related"]],
            "detail": w["detail"], "summary": w["summary"], "evidence": w["evidence"],
        }
    if not w["signals"]:
        return None
    note = " ".join(dict.fromkeys(s["says"] for s in w["signals"]))[:400]
    return {"tool": "review_change", "change_id": w["change_id"], "verdict": "concerns", "note": note, "evidence": [e for s in w["signals"] for e in s["evidence"]][:5]}


def run_job(lake: Lake, job: str, settings: Settings | None = None) -> dict[str, Any]:
    """Do one job once. The answer holds counts and ids, never the text of a page, so it is safe to log."""
    settings = settings or Settings()
    work = lake.call("list_work", job=job, limit=settings.limit)
    out: dict[str, Any] = {"job": job, "unit": work["unit"], "run_id": work["run_id"], "looked_at": 0, "ok": True}
    if work["outcome"] in ("full", "resting"):
        return out | {"outcome": work["outcome"]}
    if work.get("side") != "public_side":
        if settings.tracing:
            raise SetupError("Tracing is on, and this agent reads private-side text. Turn it off here: private-side text must not reach a tracer")
        if settings.ask is not None and not settings.private_model:
            raise SetupError("This agent reads private-side text. Set ECL_AGENT_PRIVATE_MODEL=allowed once your firm has approved the model for it")
    counts: Counter[str] = Counter()
    problems: list[str] = []
    for w in work["candidates"]:
        try:
            if settings.ask is None:
                call = _by_rule(job, w)
            elif job == "proposals":
                call = judge_change(settings.ask, w)
            else:
                call = judge_finding(settings.ask, job, w, may_fix="fix" in work["may"])
        except BadAnswer as exc:
            counts["unusable_answer"] += 1
            problems.append(f"model: {exc}")
            continue
        except Exception as exc:  # whatever a model library raises. Its message could hold text from the page
            counts["model_failed"] += 1
            problems.append(f"model: {type(exc).__name__}")
            if counts["model_failed"] >= 3:  # it is down, or out of credit: the rest would fail too
                break
            continue
        if call is None:
            counts["left_alone"] += 1
            continue
        try:
            done = lake.call(call.pop("tool"), run_id=work["run_id"], **call)
        except Refused:
            counts["refused_by_the_lake"] += 1  # the reason is in the lake's own log
            continue
        counts[done["outcome"]] += 1
        if done["outcome"] in ("full", "resting"):
            break
    out |= {"outcome": "done", "looked_at": len(work["candidates"]), "counts": dict(counts)}
    if problems:
        out |= {"problems": sorted(set(problems)), "ok": counts["model_failed"] == 0}
    return out


__all__ = ["JOBS", "Lake", "LakeError", "Settings", "SetupError", "load_model", "run_job"]
