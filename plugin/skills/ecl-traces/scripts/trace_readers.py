"""Read traces from LangSmith, Arize Phoenix, Grafana Tempo or a file, without writing anything back.

Every reader yields `Span`s. A source is one entry of the settings file (see SKILL.md). With `file` it reads a saved
answer of the same service, or OTLP JSON as the OpenTelemetry Collector writes it, and makes no connection.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from trace_model import (
    STANDING_TOOLS, Feedback, Span, ToolCall, as_text, conversations, message_text, parsed, read_messages, split_standing,
)
from trace_privacy import UNREADABLE, refusal, side_marks

TIMEOUT_S = 30
BATCH = 50


class SourceError(Exception):
    pass


MISREAD = (AttributeError, IndexError, KeyError, TypeError, ValueError, OverflowError, RecursionError)


def _whole(trace_id: Any, make: Callable[[], Span]) -> Span:
    """The span, or a mark that sets its trace aside: a span that cannot be read may be the one that says private."""
    try:
        return make()
    except MISREAD:
        return Span(str(trace_id), "", None, "", "", {UNREADABLE})


# ---------------------------------------------------------------- HTTP


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: urllib would send the key on to the new address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _fetch(url: str, headers: dict[str, str], body: dict[str, Any] | None = None) -> Any:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1")):
        raise SourceError("the address must use https (plain http is allowed only for this machine)")
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={"Accept": "application/json", **headers})
    if data:
        request.add_header("Content-Type", "application/json")
    where = f"{parts.netloc}{parts.path}"
    for attempt in range(5):
        try:
            with _OPENER.open(request, timeout=TIMEOUT_S) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 4:
                time.sleep(2**attempt)
                continue
            raise SourceError(f"HTTP {exc.code} from {where}") from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise SourceError(f"cannot read {where}: {getattr(exc, 'reason', exc)}") from exc
    raise AssertionError("unreachable")


def _key(source: dict[str, Any], default: str, required: bool = True) -> str:
    name = source.get("key_env", default)
    value = os.environ.get(name, "").strip()
    if required and not value:
        raise SourceError(f"set {name} to a read-only key for this source")
    return value


def _query(params: dict[str, Any]) -> str:
    return urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)


def _batches(items: list[str]) -> Iterator[list[str]]:
    for i in range(0, len(items), BATCH):
        yield items[i : i + BATCH]


# ---------------------------------------------------------------- spans from attributes (OpenTelemetry, OpenInference)

_SESSION = ("gen_ai.conversation.id", "session.id", "langsmith.trace.session_id", "langsmith.metadata.thread_id")
_PERSON = ("user.id", "enduser.id", "user.email", "langsmith.metadata.user_id")
_WORKFLOW = ("gen_ai.workflow.name", "gen_ai.agent.name", "agent.name", "langsmith.trace.name", "service.name")
_TEXTS = ("input.value", "output.value")


def _flat(value: Any, prefix: str = "") -> dict[str, Any]:
    """Nested attributes with dotted names, which some exports use, as flat ones."""
    if not isinstance(value, (dict, list)) or not value:
        return {prefix: value}
    pairs = value.items() if isinstance(value, dict) else enumerate(value)
    out: dict[str, Any] = {}
    for key, inner in pairs:
        out.update(_flat(inner, f"{prefix}.{key}" if prefix else str(key)))
    return out


def _first(attributes: dict[str, Any], names: tuple[str, ...]) -> str | None:
    return next((str(attributes[n]) for n in names if attributes.get(n)), None)


def _numbered_messages(flat: dict[str, Any], prefix: str) -> list[dict[str, Any]]:
    """`llm.input_messages.0.message.role` and `gen_ai.prompt.0.role` style attributes, as messages."""
    found: dict[int, dict[str, Any]] = {}
    pattern = re.compile(re.escape(prefix) + r"\.(\d+)\.(?:message\.)?(.+)")
    for name, value in flat.items():
        m = pattern.fullmatch(name)
        if not m:
            continue
        message, rest = found.setdefault(int(m.group(1)), {"content": []}), m.group(2)
        call = re.fullmatch(r"tool_calls\.(\d+)\.(?:tool_call\.)?(id|(?:function\.)?(?:name|arguments))", rest)
        if rest in ("role", "tool_call_id"):
            message[rest] = value
        elif rest == "content" or re.fullmatch(r"contents\.\d+\.message_content\.text", rest):
            message["content"].append({"type": "text", "text": as_text(value)})
        elif call:
            calls = message.setdefault("tool_calls", {})
            calls.setdefault(int(call.group(1)), {})[call.group(2).split(".")[-1]] = value
    for message in found.values():
        message["tool_calls"] = list(message.get("tool_calls", {}).values())
    return [found[n] for n in sorted(found)]


def _attribute_span(
    *, trace_id: str, span_id: str, parent_id: str | None, start: str, name: str, failed: bool, error: str,
    attributes: dict[str, Any], events: list[tuple[str, dict[str, Any]]],
) -> Span:
    flat = {**_flat(attributes), **attributes}
    kind = str(flat.get("openinference.span.kind") or flat.get("langsmith.span.kind") or "").lower()
    operation = str(flat.get("gen_ai.operation.name") or "").lower()
    span = Span(
        trace_id, span_id, parent_id, start, name, side_marks(attributes), session=_first(flat, _SESSION),
        person=_first(flat, _PERSON), workflow=_first(flat, _WORKFLOW),
    )
    if not start:
        raise ValueError("no start time")
    system = {n.rsplit(".role", 1)[0] for n, v in flat.items() if n.endswith(".role") and v in ("system", "developer")}
    briefing = {
        str(flat.get(n.removesuffix("function.name") + "id")) for n, v in flat.items()
        if n.endswith("tool_call.function.name") and STANDING_TOOLS.search(str(v))
    }
    system |= {n.rsplit(".tool_call_id", 1)[0] for n, v in flat.items() if n.endswith(".tool_call_id") and str(v) in briefing}
    for key, value in [*attributes.items(), ("error", error), *((n, body) for n, body in events)]:
        if key.startswith(tuple(p + "." for p in system)) or key == "gen_ai.system.message":
            span.standing.append(as_text(value))
        else:
            span.texts.append(as_text(split_standing(value, span.standing, key)))

    lists: list[Any] = [flat.get("gen_ai.input.messages"), flat.get("gen_ai.output.messages")]
    lists += [_numbered_messages(flat, p) for p in ("llm.input_messages", "gen_ai.prompt", "llm.output_messages", "gen_ai.completion")]
    for event, body in events:
        body = _flat(body) | body
        if event == "gen_ai.client.inference.operation.details":
            lists += [body.get("gen_ai.input.messages"), body.get("gen_ai.output.messages")]
        elif event in ("gen_ai.user.message", "gen_ai.assistant.message", "gen_ai.system.message"):
            lists.append([{"role": event.split(".")[1], "content": body.get("content")}])
        elif event == "gen_ai.choice":
            lists.append([{"role": "assistant", "content": body.get("message.content") or body.get("content")}])
    for messages in lists:
        said, calls = read_messages(messages)
        span.messages += said
        span.asked += calls

    is_tool = kind == "tool" or operation == "execute_tool" or bool(flat.get("gen_ai.tool.name") or flat.get("tool.name"))
    if is_tool:
        result = next((flat[k] for k in ("gen_ai.tool.call.result", "output.value") if flat.get(k) is not None), None)
        span.calls.append(ToolCall(
            str(flat.get("gen_ai.tool.name") or flat.get("tool.name") or name.removeprefix("execute_tool ")),
            parsed(flat.get("gen_ai.tool.call.arguments") or flat.get("input.value")),
            None if result is None else as_text(result), failed,
        ))
        if STANDING_TOOLS.search(span.calls[0].name):
            span.standing, span.texts = span.standing + span.texts, []
    elif not parent_id and not span.messages:  # an agent that records only what came in and what went out
        for role, key in zip(("user", "assistant"), _TEXTS):
            said, _ = read_messages(flat.get(key))
            text = message_text(flat.get(key)) if isinstance(parsed(flat.get(key)), str) else ""
            span.messages += said or ([(role, text)] if text else [])
    return span


# ---------------------------------------------------------------- OpenTelemetry (OTLP JSON) and Tempo


def _otlp_value(value: dict[str, Any]) -> Any:
    kind, inner = next(iter(value.items()), ("", None))
    kind = kind.lower().replace("_", "")
    if kind == "arrayvalue":
        return [_otlp_value(v) for v in inner.get("values", [])]
    if kind == "kvlistvalue":
        return _otlp_attributes(inner.get("values", []))
    if kind == "intvalue":
        return int(inner)  # 64-bit whole numbers are written as text
    return inner


def _otlp_attributes(pairs: list[dict[str, Any]] | None) -> dict[str, Any]:
    return {p["key"]: _otlp_value(p.get("value") or {}) for p in pairs or []}


def _either(record: dict[str, Any], camel: str, default: Any = None) -> Any:
    """Field names in camelCase (the standard) or snake_case (some exports)."""
    snake = re.sub(r"([A-Z])", lambda m: "_" + m.group(1).lower(), camel)
    return record.get(camel, record.get(snake, default))


def otlp_spans(document: Any) -> Iterator[Span]:
    if isinstance(document, list):
        for part in document:
            yield from otlp_spans(part)
        return
    for wrapper in ("trace", "result"):  # answers of Tempo, and of Jaeger's version 3 API
        if isinstance(document.get(wrapper), dict):
            document = document[wrapper]
    for resource in _either(document, "resourceSpans") or document.get("batches") or []:
        shared = _otlp_attributes((resource.get("resource") or {}).get("attributes"))
        for scope in _either(resource, "scopeSpans") or _either(resource, "instrumentationLibrarySpans") or []:
            for raw in scope.get("spans", []):
                yield _whole(_either(raw, "traceId"), lambda raw=raw: _otlp_span(raw, shared))


def _otlp_span(raw: dict[str, Any], shared: dict[str, Any]) -> Span:
    nanos, status = int(_either(raw, "startTimeUnixNano")), raw.get("status") or {}
    return _attribute_span(
        trace_id=str(_either(raw, "traceId")), span_id=str(_either(raw, "spanId")), parent_id=_either(raw, "parentSpanId") or None,
        start=datetime.fromtimestamp(nanos / 1e9, timezone.utc).isoformat(timespec="microseconds"),
        name=raw.get("name", ""), failed=str(status.get("code")) in ("2", "STATUS_CODE_ERROR"),
        error=status.get("message", ""), attributes=shared | _otlp_attributes(raw.get("attributes")),
        events=[(e.get("name", ""), _otlp_attributes(e.get("attributes"))) for e in raw.get("events") or []],
    )


def _tempo(source: dict[str, Any], since: datetime, limit: int) -> Iterator[Span]:
    base = source["url"].rstrip("/")
    key = _key(source, "TEMPO_API_KEY", required=False)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    if source.get("tenant"):
        headers["X-Scope-OrgID"] = source["tenant"]
    window = {"start": int(since.timestamp()), "end": int(datetime.now(timezone.utc).timestamp()) + 1}
    service = json.dumps(source["project"], ensure_ascii=False)
    query = source.get("query") or f"{{ resource.service.name = {service} }}"
    found = _fetch(f"{base}/api/search?" + _query({"q": query, "limit": limit, **window}), headers)
    for trace in found.get("traces") or []:
        yield from otlp_spans(_fetch(f"{base}/api/v2/traces/{urllib.parse.quote(trace['traceID'])}", headers))


# ---------------------------------------------------------------- Arize Phoenix


def _phoenix_score(result: dict[str, Any]) -> bool | None:
    if result.get("score") is not None:
        return float(result["score"]) > 0
    label = str(result.get("label") or "").strip().lower()
    if label in ("incorrect", "wrong", "bad", "negative", "thumbs-down", "thumbs_down", "fail", "hallucinated", "irrelevant"):
        return False
    return True if label else None


def phoenix_spans(spans: list[dict[str, Any]], annotations: list[dict[str, Any]]) -> Iterator[Span]:
    notes: dict[str, list[Feedback]] = {}
    for note in annotations:
        result = note.get("result") or {}
        notes.setdefault(note["span_id"], []).append(Feedback(
            _phoenix_score(result), result.get("explanation") or "", note.get("annotator_kind") == "HUMAN"
        ))
    for raw in spans:
        yield _whole((raw.get("context") or {}).get("trace_id"), lambda raw=raw: _phoenix_span(raw, notes))


def _phoenix_span(raw: dict[str, Any], notes: dict[str, list[Feedback]]) -> Span:
    context = raw["context"]
    kind = {"openinference.span.kind": raw["span_kind"]} if raw.get("span_kind") else {}
    span = _attribute_span(
        trace_id=context["trace_id"], span_id=context["span_id"], parent_id=raw.get("parent_id"),
        start=raw["start_time"], name=raw.get("name", ""), failed=raw.get("status_code") == "ERROR",
        error=raw.get("status_message") or "", attributes=kind | (raw.get("attributes") or {}),
        events=[(e.get("name", ""), e.get("attributes") or {}) for e in raw.get("events") or []],
    )
    span.feedback = notes.get(span.span_id, [])
    return span


def _phoenix(source: dict[str, Any], since: datetime, limit: int) -> Iterator[Span]:
    project = f"{source['url'].rstrip('/')}/v1/projects/{urllib.parse.quote(source['project'], safe='')}"
    key = _key(source, "PHOENIX_API_KEY", required=False)
    headers = {"Authorization": f"Bearer {key}"} if key else {}

    def pages(path: str, params: dict[str, Any], stop: int | None = None) -> Iterator[dict[str, Any]]:
        cursor, seen = None, 0
        while True:
            page = _fetch(f"{project}/{path}?" + _query({**params, "cursor": cursor}), headers)
            for item in page.get("data") or []:
                yield item
                seen += 1
                if seen == stop:
                    return
            cursor = page.get("next_cursor")
            if not cursor:
                return

    first = {"parent_id": "null", "start_time": since.isoformat(), "limit": min(limit, 1000)}
    traces = list(dict.fromkeys(s["context"]["trace_id"] for s in pages("spans", first, limit)))
    done: set[str] = set()
    while traces := [t for t in dict.fromkeys(traces) if t not in done]:
        done.update(traces)
        sessions: set[str] = set()
        for batch in _batches(traces):  # whole traces, so that a mark on any span is seen
            spans = list(pages("spans", {"trace_id": batch, "limit": 1000}))
            ids = [s["context"]["span_id"] for s in spans]
            notes = [n for part in _batches(ids) for n in pages("span_annotations", {"span_ids": part, "limit": 1000})]
            for span in phoenix_spans(spans, notes):
                sessions |= {span.session} if span.session else set()
                yield span
        # And whole sessions, however long ago they began, for the same reason.
        traces = [s["context"]["trace_id"] for session in sorted(sessions)
                  for s in pages("spans", {"attribute": f"session.id:{json.dumps(session)}", "limit": 1000})]


# ---------------------------------------------------------------- LangSmith

_MARKS_ONLY = ("ID", "TRACE_ID", "THREAD_ID", "START_TIME", "TAGS", "METADATA")
_CONTENT = (*_MARKS_ONLY, "NAME", "RUN_TYPE", "STATUS", "PARENT_RUN_IDS", "INPUTS", "OUTPUTS", "ERROR")
_V1_FIELDS = {"PARENT_RUN_IDS": "parent_run_id", "METADATA": "extra", "THREAD_ID": None}


def _score(value: Any) -> bool | None:
    return None if value is None else float(value) > 0


def _metadata(run: dict[str, Any]) -> dict[str, Any]:
    return {**((run.get("extra") or {}).get("metadata") or {}), **(run.get("metadata") or {})}


def _langsmith_marks(run: dict[str, Any]) -> Span:
    """A run with nothing but what the barrier check needs."""
    if not run.get("start_time"):
        raise ValueError("no start time")
    metadata = _metadata(run)
    parents = run.get("parent_run_ids") or [run.get("parent_run_id")]
    session = run.get("thread_id") or next((metadata[k] for k in ("thread_id", "session_id", "conversation_id") if metadata.get(k)), None)
    return Span(
        str(run["trace_id"]), str(run["id"]), parents[-1], str(run.get("start_time") or ""), run.get("name") or "",
        side_marks(metadata, run.get("tags")), session=session and str(session),
        person=metadata.get("user_id") and str(metadata["user_id"]),
    )


def langsmith_spans(runs: list[dict[str, Any]], feedback: list[dict[str, Any]]) -> Iterator[Span]:
    notes: dict[str, list[Feedback]] = {}
    for item in feedback:
        by_person = (item.get("feedback_source") or {}).get("type") == "app"  # "api" may be an automatic check
        comment = " ".join(as_text(item.get(k)) for k in ("comment", "correction") if item.get(k))
        notes.setdefault(str(item["run_id"]), []).append(Feedback(_score(item.get("score")), comment, by_person))
    for run in runs:
        yield _whole(run.get("trace_id"), lambda run=run: _langsmith_span(run, notes))


def _langsmith_span(run: dict[str, Any], notes: dict[str, list[Feedback]]) -> Span:
    span = _langsmith_marks(run)
    inputs, outputs = run.get("inputs"), run.get("outputs")
    kind, failed = str(run.get("run_type") or "").lower(), str(run.get("status") or "").lower() == "error"
    for value in (inputs, outputs, run.get("error"), _metadata(run)):
        span.texts.append(as_text(split_standing(value, span.standing)))
    span.feedback = notes.get(span.span_id, [])
    if kind == "tool":
        arguments = parsed(inputs.get("input")) if isinstance(inputs, dict) and set(inputs) == {"input"} else inputs
        result = outputs.get("output", outputs) if isinstance(outputs, dict) else outputs
        if isinstance(result, dict) and "content" in result:  # LangChain wraps an answer in a message
            result = message_text(result["content"]) or result["content"]
        span.calls.append(ToolCall(span.name, arguments, as_text(result) if result is not None else None, failed))
        if STANDING_TOOLS.search(span.name):
            span.standing, span.texts = span.standing + span.texts, []
    elif kind == "llm" or not span.parent_id:
        for side, role in ((inputs, "user"), (outputs, "assistant")):
            said, calls = read_messages(side)
            if not said and not span.parent_id and isinstance(side, dict):
                said = [(role, v) for k, v in side.items() if isinstance(v, str) and k in
                        ("input", "question", "query", "output", "answer", "text")]
            span.messages += said
            span.asked += calls
    return span


def _langsmith(source: dict[str, Any], since: datetime, limit: int) -> Iterator[Span]:
    base = re.sub(r"/api(?:/v\d)?$", "", source["url"].rstrip("/"))
    headers = {"X-API-Key": _key(source, "LANGSMITH_API_KEY")}
    if source.get("tenant"):
        headers["X-Tenant-Id"] = source["tenant"]
    found = _fetch(f"{base}/api/v1/sessions?" + _query({"name": source["project"], "limit": 1}), headers)
    if not found:
        raise SourceError(f"no project called {source['project']}")
    project, old = found[0]["id"], source.get("api") == "v1"

    def runs(select: tuple[str, ...], stop: int | None = None, after: datetime = since, **only: Any) -> list[dict[str, Any]]:
        """v2, or v1 for a self-hosted LangSmith before 0.16. LangSmith's own cloud drops v1 on 31 January 2027."""
        out: list[dict[str, Any]] = []
        cursor = None
        while True:
            if old:
                fields = [_V1_FIELDS.get(s, s.lower()) for s in select]
                body = {"session": [project], "start_time": after.isoformat(), "limit": 100, "cursor": cursor,
                        "select": [f for f in fields if f], **{{"trace_id": "trace"}.get(k, k): v for k, v in only.items()}}
                page = _fetch(f"{base}/api/v1/runs/query", headers, body)
                items, cursor = page.get("runs") or [], (page.get("cursors") or {}).get("next")
            else:
                body = {"project_ids": [project], "min_start_time": after.isoformat(), "page_size": 1000,
                        "selects": select, **only, **({"cursor": cursor} if cursor else {})}
                page = _fetch(f"{base}{source.get('api_path', '/api/v2')}/runs/query", headers, body)
                items, cursor = page.get("items") or [], page.get("next_cursor")
            out += items
            if not cursor or (stop and len(out) >= stop):
                return out[:stop]

    # A session is judged and read whole, however long ago it began: its private part may lie outside the window.
    ever = datetime(2020, 1, 1, tzinfo=timezone.utc)
    marked: dict[str, Span] = {}
    asked: set[str] = set()
    for root in runs(_MARKS_ONLY, stop=limit, is_root=True):
        for run in runs(_MARKS_ONLY, after=ever, trace_id=root["trace_id"]):
            marked[str(run["id"])] = span = _whole(run["trace_id"], lambda run=run: _langsmith_marks(run))
            if span.session and span.session not in asked:
                asked.add(span.session)
                same = (f'and(in(metadata_key, ["thread_id", "session_id", "conversation_id"]), '
                        f"eq(metadata_value, {json.dumps(span.session)}))")
                for other in runs(_MARKS_ONLY, after=ever, trace_filter=same):
                    marked[str(other["id"])] = _whole(other["trace_id"], lambda other=other: _langsmith_marks(other))
    # Content is requested only for conversations whose marks allow it. The rest are passed on without any.
    for conversation in conversations(list(marked.values())):
        if refusal(conversation.marks, source.get("side") == "public"):
            yield from conversation.spans
            continue
        full = [r for trace in dict.fromkeys(s.trace_id for s in conversation.spans)
                for r in runs(_CONTENT, after=ever, trace_id=trace)]
        notes: list[dict[str, Any]] = []
        for batch in _batches([str(r["id"]) for r in full]):
            offset = 0
            while True:
                page = _fetch(f"{base}/api/v1/feedback?" + _query({"run": batch, "limit": 100, "offset": offset}), headers)
                notes += page
                offset += 100
                if len(page) < 100:
                    break
        yield from langsmith_spans(full, notes)


# ---------------------------------------------------------------- one entry point

LIVE = {"langsmith": _langsmith, "phoenix": _phoenix, "tempo": _tempo}
FORMATS = ("otlp", *LIVE)


def _documents(path: Path) -> list[Any]:
    """One JSON document, or one on each line as the Collector's file exporter writes them."""
    text = path.read_text(encoding="utf-8")
    try:
        return [json.loads(text)]
    except ValueError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]


def read_source(source: dict[str, Any], days: int, limit: int) -> list[Span]:
    form = source["format"]
    if not source.get("file"):
        if form not in LIVE:
            raise SourceError("OpenTelemetry has no standard way to be asked for traces: use a file, or format tempo")
        return list(LIVE[form](source, datetime.now(timezone.utc) - timedelta(days=days), limit))
    try:
        documents = _documents(Path(source["file"]).expanduser())
    except (OSError, ValueError) as exc:
        raise SourceError(f"cannot read {source['file']}: {exc}") from exc
    if form in ("otlp", "tempo"):
        return [span for document in documents for span in otlp_spans(document)]
    merged: dict[str, list[Any]] = {}
    for document in documents:
        for name, items in document.items():
            if isinstance(items, list):
                merged.setdefault(name, []).extend(items)
    if form == "phoenix":
        return list(phoenix_spans(merged.get("data", []), merged.get("annotations", [])))
    return list(langsmith_spans(merged.get("items", merged.get("runs", [])), merged.get("feedback", [])))
