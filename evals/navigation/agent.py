"""Let a real agent answer questions with the lake's own assistant tools, and mark how it found its way.

Any agent that can run a command can take part. It gets the same instructions, tool list and answers a
connected assistant gets, and every call is written down:

    python evals/navigation/agent.py brief                                  what the assistant is told
    python evals/navigation/agent.py ask d1 c2 w3                           the questions, without the answers
    python evals/navigation/agent.py call RUN d1 search '{"query": "..."}'  call one tool
    python evals/navigation/agent.py answer RUN d1 'text' 'page id or ref'  hand in an answer ("not found" counts)
    python evals/navigation/agent.py mark RUN [RUN ...]                     the marks

ECL_URL is the lake (http://127.0.0.1:8000/ecl), ECL_TOKEN_FILE holds a personal token, ECL_NAV_RUNS is where
runs are kept, and ECL_NAV_TEXT=1 shows the plain text of each answer in place of its data.

Marks: right (every expected part is there), right page, calls, characters of tool output read, and calls made
after the answer had already been shown. "Not found" for something the lake holds means it stopped too early.
"""

import json
import os
import re
import statistics
import sys
import urllib.request
from pathlib import Path
from typing import Any

QUESTIONS = {q["id"]: q for q in json.loads(Path(__file__).with_name("questions.json").read_text())}
RUNS = Path(os.environ.get("ECL_NAV_RUNS", "/tmp/nav/runs"))
NOT_FOUND = re.compile(r"\bnot found\b", re.I)


def rpc(method: str, params: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        os.environ.get("ECL_URL", "http://127.0.0.1:8000/ecl") + "/mcp/",
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
        headers={"Authorization": f"Bearer {Path(os.environ['ECL_TOKEN_FILE']).read_text().strip()}",
                 "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(request, timeout=120) as response:
        body = json.load(response)
    return body.get("result") or {"content": [{"text": json.dumps(body.get("error"))}]}


def brief() -> None:
    hello = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "navigation-check", "version": "1"}})
    print(hello.get("instructions", ""), "\n\nTools:")
    for tool in rpc("tools/list", {})["tools"]:
        print(f"\n## {tool['name']}\n{tool['description']}\nArguments: {json.dumps(tool['inputSchema'].get('properties', {}))}")


def write(run: str, line: dict[str, Any]) -> None:
    RUNS.mkdir(parents=True, exist_ok=True)
    with (RUNS / f"{run}.jsonl").open("a") as file:
        file.write(json.dumps(line, ensure_ascii=False) + "\n")


def call(run: str, question: str, tool: str, arguments: str) -> None:
    result = rpc("tools/call", {"name": tool, "arguments": json.loads(arguments or "{}")})
    text = result["content"][0]["text"] if result.get("content") else ""
    if result.get("structuredContent") and not os.environ.get("ECL_NAV_TEXT"):
        text = json.dumps(result["structuredContent"], ensure_ascii=False, separators=(",", ":"))
    write(run, {"question": question, "tool": tool, "arguments": json.loads(arguments or "{}"), "output": text})
    print(text)


def holds(text: str, expect: list[list[str]]) -> bool:
    text = text.lower().replace("\u2011", "-")
    return bool(expect) and all(any(re.search(rf"(?<!\w){re.escape(word.lower())}", text) for word in words) for words in expect)


def marks(run: str) -> list[dict[str, Any]]:
    lines = [json.loads(line) for line in (RUNS / f"{run}.jsonl").read_text().splitlines()]
    rows = []
    for name in dict.fromkeys(line["question"] for line in lines):
        question, mine = QUESTIONS[name], [line for line in lines if line["question"] == name]
        calls = [line for line in mine if "tool" in line]
        final = next((line for line in reversed(mine) if "answer" in line), {"answer": "", "source": ""})
        missing = bool(NOT_FOUND.search(final["answer"]))
        # The answer has been shown once the expected words and the page they belong to have both been in the output.
        seen, shown = "", None
        for number, line in enumerate(calls, 1):
            seen += line["output"] + json.dumps(line["arguments"])
            if question["expect"] and shown is None and holds(seen, question["expect"]) and any(page in seen for page in question["pages"]):
                shown = number
        rows.append({"run": run, "question": name, "kind": question["kind"], "calls": len(calls), "characters": sum(len(line["output"]) for line in calls),
                     "right": holds(final["answer"], question["expect"]) if question["expect"] else missing,
                     "right_page": any(page in final["source"] for page in question["pages"]) if question["pages"] else missing,
                     "too_early": missing and bool(question["expect"]), "after": len(calls) - shown if shown else None,
                     "tools": [line["tool"] for line in calls]})
    return rows


def mark(runs: list[str]) -> None:
    rows = [row for run in runs for row in marks(run)]
    for row in rows:
        note = "right" if row["right"] else "TOO EARLY" if row["too_early"] else "WRONG"
        print(f"{row['run']:<14}{row['question']:<4}{note:<10}{'' if row['right_page'] else 'other page':<11}{row['calls']:>3} calls {row['characters']:>7,} characters, {row['after']} after  {' '.join(row['tools'])}")
    print()
    for kind in [*dict.fromkeys(row["kind"] for row in rows), "all"]:
        some = [row for row in rows if kind in ("all", row["kind"])]
        after = [row["after"] for row in some if row["after"] is not None]
        print(f"{kind:<22}{sum(row['right'] for row in some):>3} of {len(some):<3} right, {sum(row['right_page'] for row in some):>3} right page, {sum(row['too_early'] for row in some)} stopped too early, "
              f"{statistics.mean(row['calls'] for row in some):.1f} calls, {statistics.mean(row['characters'] for row in some):,.0f} characters, {statistics.mean(after) if after else 0:.1f} calls after the answer was shown")


def main(arguments: list[str]) -> None:
    what, rest = arguments[0], arguments[1:]
    if what == "brief":
        brief()
    elif what == "ask":
        for name in rest:
            print(f"{name}: {QUESTIONS[name]['ask']}")
    elif what == "call":
        call(rest[0], rest[1], rest[2], rest[3] if len(rest) > 3 else "{}")
    elif what == "answer":
        write(rest[0], {"question": rest[1], "answer": rest[2], "source": rest[3] if len(rest) > 3 else ""})
        print("Noted.")
    elif what == "mark":
        mark(rest)


if __name__ == "__main__":
    main(sys.argv[1:] or ["brief"])
