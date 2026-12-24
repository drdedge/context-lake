"""The command line: ``check`` the set-up, ``run`` once (cron, a DAG), or ``watch`` (always on)."""

from __future__ import annotations

import argparse
import json
import os
import random
import signal
import sys
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ecl_agents.judge import for_harness
from ecl_agents.lake import Lake, LakeError
from ecl_agents.run import JOBS, Settings, SetupError, run_job

#: What the four agents in the example organisation file do. An agent with another name needs its jobs in the key file.
JOB_OF = {"page-keeper": "pages", "consistency-checker": "consistency", "gap-finder": "gaps", "proposal-checker": "proposals"}


@dataclass(frozen=True)
class Key:
    agent: str
    unit: str
    key: str
    jobs: tuple[str, ...]


def _jobs(named: str | None, agent: str) -> tuple[str, ...]:
    jobs = tuple(j for j in (named or JOB_OF.get(agent, "")).split(",") if j)
    if not jobs or any(j not in JOBS for j in jobs):
        raise SetupError(f"{agent}: say which jobs it does ({', '.join(JOBS)}), separated by commas")
    return jobs


def load_keys(env: Mapping[str, str]) -> list[Key]:
    """One key from ECL_AGENT_KEY with ECL_AGENT_JOBS, or many from the file in ECL_AGENT_KEYS."""
    if one := env.get("ECL_AGENT_KEY", "").strip():
        return [Key("agent", "", one, _jobs(env.get("ECL_AGENT_JOBS"), "ECL_AGENT_JOBS"))]
    path = env.get("ECL_AGENT_KEYS", "").strip()
    if not path:
        raise SetupError("Set ECL_AGENT_KEYS to the file of keys from the Agents screen, or ECL_AGENT_KEY and ECL_AGENT_JOBS for one agent")
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise SetupError(f"Cannot read the key file {path}: {exc.strerror}") from exc
    keys = []
    for n, line in enumerate(lines, 1):
        words = line.split("#")[0].split()
        if not words:
            continue
        if len(words) not in (3, 4):
            raise SetupError(f"Line {n} of the key file should be: agent, unit, key, and jobs for an agent you named yourself")
        keys.append(Key(words[0], words[1], words[2], _jobs(words[3] if len(words) == 4 else None, words[0])))
    if not keys:
        raise SetupError(f"There are no keys in {path}")
    return keys


def _say(**line: object) -> None:
    print(json.dumps(line, ensure_ascii=False), flush=True)


def _check(url: str, keys: list[Key]) -> int:
    failed = 0
    for k in keys:
        try:
            Lake(url, k.key).tools()
            _say(agent=k.agent, unit=k.unit, jobs=k.jobs, ok=True)
        except LakeError as exc:
            failed += 1
            _say(agent=k.agent, unit=k.unit, ok=False, problem=str(exc))
    return 1 if failed else 0


def _once(url: str, keys: list[Key], jobs: list[str], settings: Settings, stop: threading.Event) -> int:
    failed = 0
    for k in keys:
        for job in k.jobs:
            if (jobs and job not in jobs) or stop.is_set():
                continue
            try:
                out = run_job(Lake(url, k.key), job, settings)
            except (LakeError, SetupError) as exc:  # one agent's trouble does not stop the others
                out = {"job": job, "unit": k.unit, "ok": False, "problem": str(exc)}
            except Exception as exc:  # an always-on runner has to outlive a surprise. Its message could hold page text
                out = {"job": job, "unit": k.unit, "ok": False, "problem": f"unexpected {type(exc).__name__}"}
            failed += not out["ok"]
            _say(agent=k.agent, **out)
    return 1 if failed else 0


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    env = os.environ if env is None else env
    p = argparse.ArgumentParser(prog="ecl-agents", description="Hosted agents for an Enterprise Context Lake. They report and propose; a person decides.")
    sub = p.add_subparsers(dest="do", required=True)
    sub.add_parser("check", help="see whether the lake lets every key in; does no work")
    for name, text in (("run", "do the jobs once and stop"), ("watch", "do the jobs again and again")):
        s = sub.add_parser(name, help=text)
        s.add_argument("jobs", nargs="*", metavar="job", help=f"only these jobs ({', '.join(JOBS)})")
        s.add_argument("--unit", action="append", help="only this unit; can be given more than once")
        if name == "watch":
            s.add_argument("--every", type=int, default=3600, metavar="SECONDS", help="time between rounds (default 3600, at least 60)")
    s = sub.add_parser("instructions", help="print the instructions for one job, to use in another agent framework")
    s.add_argument("job", choices=JOBS)
    a = p.parse_args(argv)
    if a.do == "instructions":
        print(for_harness(a.job))
        return 0
    try:
        if unknown := [j for j in getattr(a, "jobs", []) if j not in JOBS]:
            raise SetupError(f"There is no job '{unknown[0]}'. The jobs are {', '.join(JOBS)}")
        url, keys = env.get("ECL_URL", ""), load_keys(env)
        for k in keys:
            Lake(url, k.key)  # refuses a wrong address or key before any work starts
        if a.do == "check":
            return _check(url, keys)
        settings = Settings.from_env(env)
        wanted = [k for k in keys if (not a.unit or k.unit in a.unit) and (not a.jobs or set(k.jobs) & set(a.jobs))]
        if not wanted:
            raise SetupError("No key in the key file is for that unit and job")
    except (SetupError, LakeError) as exc:
        print(f"ecl-agents: {exc}", file=sys.stderr)
        return 2
    stop = threading.Event()
    if a.do == "run":
        return _once(url, wanted, a.jobs, settings, stop)
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        _once(url, wanted, a.jobs, settings, stop)
        stop.wait(max(60, a.every) * random.uniform(0.9, 1.1))  # so that many runners do not all call at once
    return 0


if __name__ == "__main__":
    sys.exit(main())
