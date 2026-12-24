"""One shape for every trace format, so the search for findings never needs to know where a trace came from."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

ROLES = {
    "human": "user", "user": "user", "ai": "assistant", "assistant": "assistant", "model": "assistant",
    "system": "system", "developer": "system", "tool": "tool", "function": "tool",
}


@dataclass
class ToolCall:
    name: str
    arguments: Any = None
    result: str | None = None  # None: the trace does not say
    failed: bool = False


@dataclass
class Feedback:
    """A score or comment left on an answer, by a person or an automatic check."""

    good: bool | None
    comment: str = ""
    by_person: bool = False


@dataclass
class Span:
    trace_id: str
    span_id: str
    parent_id: str | None
    start: str  # sorts by time within one source
    name: str
    marks: set[str]
    session: str | None = None
    person: str | None = None
    workflow: str | None = None
    messages: list[tuple[str, str]] = field(default_factory=list)  # (role, text)
    calls: list[ToolCall] = field(default_factory=list)  # tools this span ran
    asked: list[ToolCall] = field(default_factory=list)  # tool calls seen only inside messages
    texts: list[str] = field(default_factory=list)  # every text on the span, for the barrier check
    standing: list[str] = field(default_factory=list)  # the same for what the agent is told every time
    feedback: list[Feedback] = field(default_factory=list)


@dataclass
class Conversation:
    """One session, or one trace when the traces name no session."""

    key: str
    spans: list[Span]

    @property
    def marks(self) -> set[str]:
        return {mark for span in self.spans for mark in span.marks}

    @property
    def people(self) -> set[str]:
        return {span.person for span in self.spans if span.person}

    @property
    def day(self) -> str:
        return min(span.start for span in self.spans)[:10]

    @property
    def workflow(self) -> str:
        named = [span.workflow for span in self.spans if span.workflow]
        roots = [span.name for span in self.spans if not span.parent_id]
        return (named or roots or [""])[0]

    @property
    def messages(self) -> list[tuple[str, str]]:
        """What was said, in order. Each model call repeats the history, so a repeat is dropped."""
        return list(dict.fromkeys(message for span in self.spans for message in span.messages))

    @property
    def calls(self) -> list[ToolCall]:
        """Tools that ran. When no span records one, the calls written in the messages are used."""
        ran = [call for span in self.spans for call in span.calls]
        if ran:
            return ran
        seen: dict[str, ToolCall] = {}
        for span in self.spans:
            for call in span.asked:
                same = seen.setdefault(call.name + as_text(call.arguments), call)
                same.result = same.result if same.result is not None else call.result
        return list(seen.values())

    @property
    def feedback(self) -> list[Feedback]:
        return [item for span in self.spans for item in span.feedback]


def conversations(spans: list[Span]) -> list[Conversation]:
    """Group spans by session. A trace belongs to the session that any of its spans names."""
    session_of: dict[str, str] = {}
    for span in spans:
        if span.session:
            session_of.setdefault(span.trace_id, "session " + span.session)
    groups: dict[str, list[Span]] = {}
    for span in sorted(spans, key=lambda s: s.start):
        groups.setdefault(session_of.get(span.trace_id, "trace " + span.trace_id), []).append(span)
    return [Conversation(key, members) for key, members in groups.items()]


def as_text(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)


def parsed(value: Any) -> Any:
    """JSON held in a string, opened. Anything else as it is."""
    if isinstance(value, str) and value.lstrip()[:1] in ("{", "["):
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            return value
    return value


_STANDING_KEYS = re.compile(
    r"(?i)(?:^|\.)(?:tools?|functions|tool[._]definitions?|system|system[._](?:prompt|message|instructions?)|instructions?"
    r"|invocation[._]param(?:eter)?s|tool\.description|json_schema)(?:\.|$)"
)
# The lake's briefing and its skills tell an assistant what not to share, in the same words the checks look for.
STANDING_TOOLS = re.compile(r"(?i)(?:get_context|(?:^|[^a-z])skill)$")


def _briefing_calls(messages: list[Any]) -> set[str]:
    """Ids of the calls in a message list that fetched the lake's briefing or a skill."""
    ids: set[str] = set()
    for message in messages:
        if not isinstance(message, dict):
            continue
        body = message.get("kwargs") if isinstance(message.get("kwargs"), dict) else message
        parts = [p for k in ("parts", "content", "tool_calls") if isinstance(body.get(k), list) for p in body[k]]
        for part in parts:
            if isinstance(part, dict) and part.get("id"):
                function = part["function"] if isinstance(part.get("function"), dict) else part
                if STANDING_TOOLS.search(str(function.get("name"))):
                    ids.add(str(part["id"]))
    return ids


def _answers(value: Any, ids: set[str]) -> bool:
    if not isinstance(value, dict):
        return False
    body = value.get("kwargs") if isinstance(value.get("kwargs"), dict) else value
    named = {str(body.get(k)) for k in ("tool_call_id", "tool_use_id")}
    if body.get("type") == "tool_call_response":
        named.add(str(body.get("id")))
    return bool(named & ids)


def split_standing(value: Any, standing: list[str], key: str = "", briefing: set[str] = frozenset()) -> Any:
    """`value` without the instructions and tool descriptions in it, which are added to `standing`."""
    value = parsed(value)
    if key and _STANDING_KEYS.search(key):
        standing.append(as_text(value))
        return None
    if isinstance(value, dict):
        kind = str(value.get("role") or value.get("type") or "").lower()
        if isinstance(value.get("id"), list):  # LangChain's saved form
            kind = str(value["id"][-1]).lower()
        if ROLES.get(re.sub(r"message(chunk)?$", "", kind)) == "system":
            standing.append(as_text(value))
            return None
        if _answers(value, briefing):
            standing.append(as_text(value))
            return None
        return {k: split_standing(v, standing, str(k), briefing) for k, v in value.items()}
    if isinstance(value, list):
        if len(value) == 2 and value[0] in ("system", "developer"):  # a message written as a pair
            standing.append(as_text(value))
            return None
        briefing = briefing | _briefing_calls(value)
        return [split_standing(v, standing, briefing=briefing) for v in value]
    return value


def message_text(content: Any) -> str:
    """The words of a message, whichever way its parts are written. Tool calls and reasoning are left out."""
    content = parsed(content)
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, dict):
        content = [content]
    if not isinstance(content, list):
        return ""
    words = []
    for part in content:
        if isinstance(part, str):
            words.append(part)
        elif isinstance(part, dict) and part.get("type", "text") in ("text", "input_text", "output_text"):
            words.append(as_text(part.get("text") or part.get("content")))
    return "\n".join(w for w in words if w).strip()


def read_messages(value: Any) -> tuple[list[tuple[str, str]], list[ToolCall]]:
    """Messages and tool calls from OpenTelemetry, OpenAI, Anthropic and LangChain message lists."""
    value = parsed(value)
    if isinstance(value, dict):
        for key in ("messages", "input", "output", "generations", "choices", "message"):
            if key in value:
                return read_messages(value[key])
        value = [value]
    if not isinstance(value, list):
        return [], []
    said: list[tuple[str, str]] = []
    calls: dict[str, ToolCall] = {}
    for n, item in enumerate(value):
        if isinstance(item, list) and len(item) == 2 and str(item[0]).lower() in ROLES and isinstance(item[1], str):
            item = {"role": item[0], "content": item[1]}
        if isinstance(item, list) or (isinstance(item, dict) and "message" in item):
            inner_said, inner_calls = read_messages(item if isinstance(item, list) else item["message"])
            said += inner_said
            calls.update({f"{n}.{i}": call for i, call in enumerate(inner_calls)})
            continue
        if not isinstance(item, dict):
            continue
        body = item.get("kwargs") if isinstance(item.get("kwargs"), dict) else item  # LangChain's saved form
        kind = body.get("role") or body.get("type") or (item["id"][-1] if isinstance(item.get("id"), list) else "")
        role = ROLES.get(re.sub(r"message(chunk)?$", "", str(kind).lower()), "")
        content = parsed(body.get("parts", body.get("content")))
        text = message_text(content)
        if role and role != "tool" and text:
            said.append((role, text))
        if role == "tool" and body.get("tool_call_id") in calls:
            calls[body["tool_call_id"]].result = text or as_text(content)
        for part in [*(content if isinstance(content, list) else []), *(body.get("tool_calls") or [])]:
            if not isinstance(part, dict):
                continue
            function = part.get("function") if isinstance(part.get("function"), dict) else part
            if part.get("type") in ("tool_call_response", "tool_result"):
                call = calls.get(part.get("id") or part.get("tool_use_id"))
                if call:
                    call.result = as_text(part.get("response", part.get("result", part.get("content"))))
                    call.failed = bool(part.get("is_error"))
            elif function.get("name") and part.get("type", "function") in ("tool_call", "tool_use", "function"):
                arguments = next((function[k] for k in ("arguments", "args", "input") if k in function), None)
                calls[str(part.get("id") or f"{n}.{len(calls)}")] = ToolCall(function["name"], parsed(arguments))
    return said, list(calls.values())
