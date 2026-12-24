#!/usr/bin/env python3
"""Look through agent traces for things the Enterprise Context Lake should know. Standard library only.

  python find_updates.py --sources ~/.config/ecl/traces.json            findings as JSON
  python find_updates.py --sources ~/.config/ecl/traces.json --check    what would be read and set aside, no findings

It runs on this computer, only reads, and keeps nothing. It never contacts the lake: the assistant proposes changes
through the lake's `propose` tool, and the person approves them. The settings file is described in SKILL.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True  # the skill folder is copied as it is
sys.path.insert(0, str(Path(__file__).resolve().parent))

from trace_findings import find  # noqa: E402
from trace_model import Conversation, conversations  # noqa: E402
from trace_privacy import refusal  # noqa: E402
from trace_readers import FORMATS, MISREAD, SourceError, read_source  # noqa: E402

MAX_EVIDENCE = 300  # the most the lake accepts for one item
NAMES = {"otlp": "OpenTelemetry", "langsmith": "LangSmith", "phoenix": "Phoenix", "tempo": "Tempo"}


def load_sources(path: Path) -> list[dict[str, Any]]:
    """The settings file, checked. A relative `file` is looked up beside it."""
    try:
        sources = json.loads(path.expanduser().read_text(encoding="utf-8"))["sources"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SourceError(f"cannot read the settings file {path}: {exc}") from exc
    for source in sources:
        name = source.get("name") or "a source"
        if source.get("format") not in FORMATS:
            raise SourceError(f"{name}: format must be one of {', '.join(FORMATS)}")
        if not source.get("file") and not (source.get("url") and source.get("project")):
            raise SourceError(f"{name}: give a file, or a url and a project")
        if source.get("side") not in (None, "public"):
            raise SourceError(f"{name}: side can only be public. Leave private-side projects out of this file")
        if not source.get("file") and source["format"] in ("phoenix", "tempo") and source.get("side") != "public":
            raise SourceError(f"{name}: {NAMES[source['format']]} sends whole traces to this computer, so its project must be "
                              'one that holds public-side work only, stated with "side": "public"')
        if source.get("file"):
            source["file"] = str(path.expanduser().parent / Path(source["file"]).expanduser())
    return sources


def usable(found: list[Conversation], source: dict[str, Any]) -> tuple[list[Conversation], Counter[str]]:
    """Conversations that may be looked at, and how many were set aside for each reason."""
    kept, aside = [], Counter()
    for conversation in found:
        content = (text for span in conversation.spans for text in [*span.texts, *(f.comment for f in span.feedback)])
        standing = (text for span in conversation.spans for text in span.standing)
        why = refusal(conversation.marks, source.get("side") == "public", content, standing)
        if why:
            aside[why] += 1
        else:
            kept.append(conversation)
    return kept, aside


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Look through agent traces for things the lake should know.")
    parser.add_argument("--sources", type=Path, required=True, help="settings file naming the projects to read")
    parser.add_argument("--only", help="read only the source with this name")
    parser.add_argument("--days", type=int, default=7, help="how far back to look, for a live source (default 7)")
    parser.add_argument("--limit", type=int, default=200, help="most traces to start from, for a live source (default 200)")
    parser.add_argument("--check", action="store_true", help="only report what would be read and set aside")
    args = parser.parse_args(argv)

    report: dict[str, Any] = {"read": [], "warnings": [], "findings": []}
    try:
        sources = [s for s in load_sources(args.sources) if args.only in (None, s.get("name"))]
        if not sources:
            raise SourceError("no such source in the settings file")
    except SourceError as exc:
        print(f"find_updates: {exc}", file=sys.stderr)
        return 2
    findings: dict[str, dict[str, Any]] = {}
    failed = 0
    for source in sources:
        name = " ".join(str(source.get("name") or source.get("project") or "traces").split())
        where = f"{name} ({NAMES[source['format']]})"
        try:
            every = conversations(read_source(source, args.days, args.limit))
            kept, aside = usable(every, source)
            found = [] if args.check else [finding.shown(where) for finding in find(kept)]
        except SourceError as exc:
            report["warnings"].append(f"{where} was not read: {exc}")
            failed += 1
            continue
        except MISREAD as exc:
            # The message could quote the trace, so only the type is shown.
            report["warnings"].append(f"{where} was not read: its traces are not in the expected form ({type(exc).__name__})")
            failed += 1
            continue
        report["read"].append({"source": where, "conversations": len(every), "used": len(kept), "set_aside": dict(aside)})
        if not every:
            report["warnings"].append(f"{where} held no traces that could be read. Check the project name, the dates and the format.")
        if aside["unreadable"]:
            report["warnings"].append(f"{where}: {aside['unreadable']} conversation(s) were not used, because part of them could not be read.")
        if aside["private"] and source["format"] == "langsmith":
            report["warnings"].append(
                f"{where} holds {aside['private']} conversation(s) marked or shown as private-side. Private-side material must "
                "never go into LangSmith. They were not used. Tell compliance."
            )
        if aside["unmarked"]:
            report["warnings"].append(
                f"{where}: {aside['unmarked']} conversation(s) carry no wall side, so they were not used. If the whole project "
                'is public-side work, whoever owns it can state "side": "public" in the settings file.'
            )
        for finding in found:
            same = findings.setdefault(finding["key"], finding)
            if same is not finding:
                same["evidence"] = f"{same['evidence']} {finding['evidence']}"[:MAX_EVIDENCE]
    report["findings"] = list(findings.values())
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if failed == len(sources) else 0


if __name__ == "__main__":
    raise SystemExit(main())
