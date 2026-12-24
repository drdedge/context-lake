"""What a set of conversations says the wiki is missing, has wrong, or should point to.

Plain rules, no model. Each finding says how often something happened and names tools and pages. Judging whether it
deserves a change, and writing the change, is left to the person's assistant and then to the person.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from trace_model import Conversation, ToolCall, as_text, parsed
from trace_privacy import excerpt, measures_in, plain_name, plain_names, words_of

#: How many separate conversations must show something before it is reported.
FAILED_SEARCHES = 2
BAD_ANSWERS = 2
LOOKUPS = 3
SAME_STEPS = 3
MIN_STEPS = 3

_LAKE_TOOL = re.compile(r"(?i)(?:^|[^a-z])(?:ecl|context[-_ ]lake)[^a-z]+(search|read|get_context|read_wiki_structure)$")
_LAKE_ANY = re.compile(r"(?i)(?:^|[^a-z])(?:ecl|context[-_ ]lake)(?:[^a-z]|$)")
_FOUND_NOTHING = re.compile(r"No results for '.*' \((?:words|exact|regex)\)\.")
_CORRECTION = re.compile(
    r"(?i)^\W*(?:no|nope)\b\W+(?:that|this|it|the|we|you|they|use|wrong|incorrect|not)\b(?!\s+(?:is|'s) (?:fine|good|ok|great|all))"
    r"|^\W*(?:wrong|incorrect|not quite)\b"
    r"|\b(?:that|this|it|which)(?:'s| is| was) (?:wrong|incorrect|not right|not correct|out of date|outdated|the old|no longer)"
    r"|\byou(?:'re| are) (?:wrong|mistaken|using the (?:wrong|old))|\byou used the (?:wrong|old)"
    r"|\bwe (?:no longer|never|always|stopped|(?:have )?moved|switched|(?:don'?t|do not) use)\b"
    r"|\b(?:moved|changed) to\b"
    r"|\b(?:it|that|this) should(?:n'?t| not)? (?:be|have been|use|say)\b"
    r"|\buse .{1,60}\b(?:instead|not)\b"
    r"|(?<!\bthat )(?<!\bthis )(?<!\bit )\b(?:is|are) (?:now|no longer) (?:in|on|at|called|owned|held|kept|run)\b"
)
_STOP_WORDS = set("a an and are be by do does for from how i in is it me my of on or our please the to we what when where which who with you".split())
_NUMBER = re.compile(r"\d")


@dataclass
class Finding:
    kind: str
    subject: str  # what makes two findings the same one; becomes the key, and is never shown
    conversations: list[Conversation]
    suggests: str  # the kind of item to propose
    detail: dict[str, Any] = field(default_factory=dict)
    ask: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        """The same finding has the same key next week and on a colleague's machine."""
        return f"trace-{self.kind.replace('_', '-')}-{hashlib.sha256(f'{self.kind}|{self.subject}'.encode()).hexdigest()[:12]}"

    def shown(self, source: str) -> dict[str, Any]:
        days = sorted(c.day for c in self.conversations)
        runs, people = len(self.conversations), len({p for c in self.conversations for p in c.people})
        when = days[0] if days[0] == days[-1] else f"{days[0]} to {days[-1]}"
        return {
            "key": self.key,
            "kind": self.kind,
            "suggests": self.suggests,
            "conversations": runs,
            **({"people": people} if people else {}),
            **{k: v for k, v in self.detail.items() if v},
            **({"ask": self.ask} if self.ask else {}),
            "evidence": f"Seen in {runs} conversation{'s' if runs > 1 else ''} in {source}, {when}.",
        }


def find(conversations: Sequence[Conversation]) -> list[Finding]:
    """All findings: corrections first, those of the same page together, then the most frequent of each kind."""
    found = [
        *corrections(conversations), *doubtful_pages(conversations), *failed_searches(conversations),
        *moving_figures(conversations), *repeated_steps(conversations),
    ]
    order = {"correction": 0, "doubtful_page": 1, "failed_search": 2, "moving_figure": 3, "repeated_steps": 4}
    return sorted(found, key=lambda f: (order[f.kind], f.detail.get("pages_read_before", []), -len(f.conversations), f.key))


# ---------------------------------------------------------------- the lake's own tools


def _lake_tool(call: ToolCall) -> str | None:
    m = _LAKE_TOOL.search(call.name)
    if m:
        return m.group(1).lower()
    if call.name in ("search", "read"):  # some clients drop the server's name, but the lake's answers have their own shape
        answer = _answer(call)
        shape = {"query", "match", "results"} if call.name == "search" else {"version", "links", "backlinks"}
        if shape <= answer.keys() or (call.name == "search" and _FOUND_NOTHING.search(as_text(call.result))):
            return call.name
    return None


def _answer(call: ToolCall) -> dict[str, Any]:
    """What a tool answered, when it is a JSON object."""
    answer = parsed(call.result)
    if isinstance(answer, dict):
        inner = parsed(answer.get("structuredContent") or answer.get("structured_content"))
        return inner if isinstance(inner, dict) else answer
    return {}


def _argument(call: ToolCall, name: str) -> str:
    arguments = parsed(call.arguments)
    return as_text(arguments.get(name)) if isinstance(arguments, dict) else ""


def _found_nothing(call: ToolCall) -> bool:
    results = _answer(call).get("results")
    if isinstance(results, list):  # results with less than half the words of the query do not answer it
        half = len(_argument(call, "query").split()) / 2
        return all(isinstance(r, dict) and 0 < len(r.get("matched") or ()) < half for r in results)
    return bool(_FOUND_NOTHING.search(as_text(call.result)))


def _page(call: ToolCall) -> str:
    """The page a `read` opened, without the version and line of a reference."""
    return plain_name(re.split(r"[@#]", _argument(call, "id"))[0]) or ""


def _pages_read(conversation: Conversation) -> list[str]:
    pages = (_page(c) for c in conversation.calls if _lake_tool(c) == "read" and not c.failed)
    # Personal notes and change sets are not wiki pages.
    return list(dict.fromkeys(p for p in pages if p and not re.match(r"(?:mem|cs|sug|prop)[-_]", p)))


def _corrects(text: str) -> bool:
    """Whether a reply puts something right. Questions and requests do not."""
    return any(_CORRECTION.search(s) for s in re.split(r"(?<=[.!?])\s+|\n+", text) if not s.rstrip().endswith("?"))


def _terms(text: str) -> frozenset[str]:
    """The words that carry meaning, singular, so near-identical wordings count as one."""
    return frozenset(
        re.sub(r"(?<=[a-z]{3})s$", "", w) for w in words_of(text).split() if w not in _STOP_WORDS and not _NUMBER.search(w)
    )


def _quotes(texts: Iterable[str], conversations: Iterable[Conversation], most: int = 3) -> dict[str, Any]:
    """Cleaned quotes, and a count of those that may not be shown."""
    people = {p for c in conversations for p in c.people}
    cleaned = [excerpt(t, people) for t in dict.fromkeys(texts)]
    return {"quotes": list(dict.fromkeys(q for q in cleaned if q))[:most], "quotes_withheld": sum(q is None for q in cleaned)}


# ---------------------------------------------------------------- the rules


def failed_searches(conversations: Sequence[Conversation]) -> list[Finding]:
    """The lake was searched and had nothing: a missing page, or a page people look for under another name."""
    groups: dict[frozenset[str], dict[str, Any]] = {}
    for conversation in conversations:
        calls = conversation.calls
        for i, call in enumerate(calls):
            query = _argument(call, "query")
            if _lake_tool(call) != "search" or call.failed or not _found_nothing(call) or not _terms(query):
                continue
            group = groups.setdefault(_terms(query), {"in": [], "queries": [], "then": []})
            group["queries"].append(query)
            if conversation not in group["in"]:
                group["in"].append(conversation)
            group["then"] += [_page(c) for c in calls[i + 1 :] if _lake_tool(c) == "read" and not c.failed]
    return [
        Finding(
            "failed_search", " ".join(sorted(terms)), group["in"], "gap",
            {**_quotes(group["queries"], group["in"]), "pages_opened_next": sorted({p for p in group["then"] if p})[:3]},
            ["Is this written down somewhere already, or does someone need to write it?"],
        )
        for terms, group in groups.items() if len(group["in"]) >= FAILED_SEARCHES
    ]


def corrections(conversations: Sequence[Conversation]) -> list[Finding]:
    """A person put the assistant right, in the conversation or in feedback. One is enough to look at."""
    groups: dict[tuple[str, ...], dict[str, Any]] = {}
    for conversation in conversations:
        said = conversation.messages
        texts = [
            text for i, (role, text) in enumerate(said)
            if role == "user" and i and any(r == "assistant" for r, _ in said[:i]) and _corrects(text)
        ]
        texts += [f.comment for f in conversation.feedback if f.by_person and f.good is False and f.comment.strip()]
        pages = _pages_read(conversation)
        for text in dict.fromkeys(texts):
            # Each correction has its own key, so declining one never hides the next one about the same page.
            same = (*sorted(pages), *sorted(_terms(text)))
            group = groups.setdefault(same, {"in": [], "texts": [], "pages": pages})
            group["texts"].append(text)
            if conversation not in group["in"]:
                group["in"].append(conversation)
    found = []
    for same, group in groups.items():
        detail = {**_quotes(group["texts"], group["in"]), "pages_read_before": group["pages"][:5]}
        if detail["quotes"]:  # with nothing that may be quoted there is nothing to judge
            found.append(Finding("correction", " ".join(same), group["in"], "correct" if group["pages"] else "fact", detail,
                                 ["Is the correction right in general, or only for that one piece of work?"]))
    return found


def doubtful_pages(conversations: Sequence[Conversation]) -> list[Finding]:
    """A page that was read before most of the answers it fed were marked bad."""
    read: dict[str, list[Conversation]] = {}
    for conversation in conversations:
        if any(f.good is not None for f in conversation.feedback):
            for page in _pages_read(conversation):
                read.setdefault(page, []).append(conversation)
    found = []
    for page, rated in read.items():
        bad = [c for c in rated if any(f.good is False for f in c.feedback)]
        if len(bad) >= BAD_ANSWERS and 2 * len(bad) > len(rated):
            # The month is part of the key: a page that is fixed and goes wrong again later is reported again.
            found.append(Finding("doubtful_page", f"{page} {max(c.day for c in bad)[:7]}", bad, "correct", {"pages_read_before": [page], "rated_answers": len(rated)},
                                 ["Is the page out of date, or was it the wrong page for the question?"]))
    return found


def _figure_fields(answer: Any, depth: int = 0) -> set[str]:
    """Names of the fields in a tool's answer that hold numbers."""
    answer = parsed(answer)
    if depth > 6:
        return set()
    if isinstance(answer, list):
        return {f for item in answer[:50] for f in _figure_fields(item, depth + 1)}
    if not isinstance(answer, dict):
        return set()
    out = set()
    for name, value in answer.items():
        if (isinstance(value, (int, float)) and not isinstance(value, bool)) or (
            isinstance(value, str) and re.fullmatch(r"\W*\d[\d,.]*\s?(?:%|bps|bn|m|mm|k|x)?", value.strip())
        ):
            out.add(str(name))
        else:
            out |= _figure_fields(value, depth + 1)
    return out


def _measures(call: ToolCall) -> set[str]:
    """Changing figures this call fetched, by name. Empty when its answer holds no number."""
    if call.failed or call.result is None or not _NUMBER.search(call.result):
        return set()
    arguments = parsed(call.arguments)
    fields = _figure_fields(call.result)
    # What was asked for counts only when a number came back as a value, not somewhere in a page of text.
    asked = " . ".join([call.name, *(as_text(v) for v in arguments.values() if fields)] if isinstance(arguments, dict) else [call.name])
    return measures_in(" . ".join(fields)) or measures_in(asked)


def moving_figures(conversations: Sequence[Conversation]) -> list[Finding]:
    """The same kind of figure fetched again and again: the lake should say where it comes from, not what it is."""
    groups: dict[str, dict[str, Any]] = {}
    for conversation in conversations:
        for call in conversation.calls:
            measures = set() if _LAKE_ANY.search(call.name) else _measures(call)
            if not measures:
                continue
            group = groups.setdefault(call.name, {"in": [], "measures": set(), "arguments": set(), "answers": {}})
            group["measures"] |= measures
            arguments = parsed(call.arguments)
            if isinstance(arguments, dict):
                group["arguments"] |= set(arguments)
            group["answers"].setdefault(json.dumps(arguments, sort_keys=True, default=str), set()).add(call.result)
            if conversation not in group["in"]:
                group["in"].append(conversation)
    return [
        Finding(
            "moving_figure", name, group["in"], "data_source",
            {
                "tool": plain_name(name), "figures": sorted(group["measures"]), "asked_with": plain_names(group["arguments"]),
                "answer_changed_between_runs": any(len(a) > 1 for a in group["answers"].values()),
                "used_in": _workflows(group["in"]),
            },
            ["Who owns this data?", "How often is it refreshed?", "Which procedures rely on it?"],
        )
        for name, group in groups.items() if len(group["in"]) >= LOOKUPS and plain_name(name)
    ]


def _workflows(conversations: Iterable[Conversation]) -> list[str]:
    return plain_names((c.workflow for c in conversations), most=5)


def repeated_steps(conversations: Sequence[Conversation]) -> list[Finding]:
    """The same tools in the same order. It may be a procedure worth writing down, so it is put as a question."""
    groups: dict[tuple[str, ...], list[Conversation]] = {}
    for conversation in conversations:
        steps: list[str] = []
        for call in conversation.calls:
            if not call.failed and not _LAKE_ANY.search(call.name) and call.name not in steps[-1:]:
                steps.append(call.name)
        if len(set(steps)) >= MIN_STEPS and len(steps) <= 12:
            groups.setdefault(tuple(steps), []).append(conversation)
    return [
        Finding(
            "repeated_steps", " > ".join(steps), members, "sop",
            {"steps": [plain_name(s) for s in steps], "used_in": _workflows(members)},
            ["Is this a procedure the team follows on purpose?", "What starts it, and who approves the result?",
             "What do you do when a step fails?"],
        )
        for steps, members in groups.items() if len(members) >= SAME_STEPS and all(plain_name(s) for s in steps)
    ]
