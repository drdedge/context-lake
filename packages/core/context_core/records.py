"""Structured pages: systems, data sources, procedures (SOPs) and profiles.

They record where a figure lives, who owns it, how to get it and which procedures use it, and never the
figure (see ``moving_numbers``). The same shape is used in every layer: a shared record sits in a page's
``attributes["record"]``, a personal one is the front matter of a private note. This module is pure; saving
and sharing are in ``record_service``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints
from pydantic import ValidationError as PydanticValidationError

from context_core.exceptions import ValidationError
from context_core.models import Entity

RecordKind = Literal["system", "data_source", "sop", "profile"]
KINDS: tuple[RecordKind, ...] = ("system", "data_source", "sop", "profile")
SCHEMA = 1
#: Which page type holds each kind. A system keeps the type "app", which the wiki already had.
PAGE_TYPE: dict[str, str] = {"system": "app", "data_source": "data_source", "sop": "sop", "profile": "profile"}
KIND_OF_TYPE = {v: k for k, v in PAGE_TYPE.items()}
KIND_LABEL = {"system": "system", "data_source": "data source", "sop": "procedure", "profile": "profile"}
#: Tag on the personal notes that hold a record.
NOTE_TAG = "record"


def _one_line(value: Any) -> Any:
    return " ".join(value.split()) if isinstance(value, str) else value


Line = Annotated[str, BeforeValidator(_one_line), StringConstraints(max_length=300)]
Text = Annotated[str, BeforeValidator(_one_line), StringConstraints(max_length=1500)]
Name = Annotated[str, BeforeValidator(_one_line), StringConstraints(min_length=1, max_length=120)]


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Ref(_Part):
    """A link to another page or team. ``ref`` is its key once known; ``name`` is what the writer called it."""

    ref: str | None = Field(default=None, max_length=200)
    name: Name


def _as_ref(value: Any) -> Any:
    return {"name": value} if isinstance(value, str) else value


Link = Annotated[Ref, BeforeValidator(_as_ref)]
Links = Annotated[list[Link], Field(max_length=60)]
Lines = Annotated[list[Text], Field(max_length=60)]


class Figure(_Part):
    """A figure people take from a source, by name. Its value is never kept."""

    name: Name
    definition: Text = ""
    how_to_get: Text = ""
    unit: Line = ""
    main: bool = False  # the place to take this figure from when several sources hold it


class SopInput(_Part):
    what: Line
    source: Link | None = None
    from_team: Link | None = None
    how: Text = ""


class SopStep(_Part):
    do: Text
    system: Link | None = None
    check: Text = ""


class SopOutput(_Part):
    what: Line
    to_team: Link | None = None


class Ask(_Part):
    ask: Text
    from_team: Link | None = None
    frequency: Line = ""
    sop: Link | None = None


class WorksWith(_Part):
    team: Link
    about: Text = ""


class _Record(_Part):
    name: Name
    summary: Text = ""
    questions: Lines = Field(default_factory=list)  # still to be answered; personal layer only
    topics: list[Line] = Field(default_factory=list, max_length=20)


class SystemRecord(_Record):
    url: Line = ""
    owner: Line = ""
    access: Text = ""
    also_called: list[Name] = Field(default_factory=list, max_length=20)


class DataSourceRecord(_Record):
    system: Link | None = None
    owner: Line = ""
    contact: Line = ""
    location: Text = ""
    how_to_get: Text = ""
    access: Text = ""
    refresh: Line = ""
    as_of_rule: Text = ""
    last_checked: Annotated[str, Field(pattern=r"^(\d{4}-\d{2}-\d{2})?$")] = ""
    figures: list[Figure] = Field(default_factory=list, max_length=60)
    also_called: list[Name] = Field(default_factory=list, max_length=20)


class SopRecord(_Record):
    trigger: Text = ""
    frequency: Line = ""
    owner: Line = ""
    approver: Line = ""
    inputs: list[SopInput] = Field(default_factory=list, max_length=60)
    steps: list[SopStep] = Field(default_factory=list, max_length=60)
    outputs: list[SopOutput] = Field(default_factory=list, max_length=30)
    exceptions: Lines = Field(default_factory=list)
    followed_by: Links = Field(default_factory=list)
    also_called: list[Name] = Field(default_factory=list, max_length=20)


class ProfileRecord(_Record):
    role: Line = ""
    responsibilities: Lines = Field(default_factory=list)
    systems: Links = Field(default_factory=list)
    data_sources: Links = Field(default_factory=list)
    requests: list[Ask] = Field(default_factory=list, max_length=60)
    works_with: list[WorksWith] = Field(default_factory=list, max_length=60)


MODELS: dict[str, type[_Record]] = {
    "system": SystemRecord, "data_source": DataSourceRecord, "sop": SopRecord, "profile": ProfileRecord,
}


def parse(kind: str, fields: Any) -> _Record:
    """A checked record, or a ValidationError that names the fields to fix."""
    if kind not in MODELS:
        raise ValidationError(f"kind must be one of {', '.join(KINDS)}")
    if not isinstance(fields, dict):
        raise ValidationError(f"A {KIND_LABEL[kind]} is a set of fields; at least 'name'")
    fields = {k: v for k, v in fields.items() if k not in ("schema", "kind") and v is not None}
    try:
        return MODELS[kind].model_validate(fields)
    except PydanticValidationError as exc:
        why = [f"{'.'.join(str(p) for p in e['loc']) or 'record'}: {e['msg'].lower()}" for e in exc.errors()[:5]]
        raise ValidationError(f"This {KIND_LABEL[kind]} cannot be saved. " + "; ".join(why)) from None


def _compact(value: Any) -> Any:
    """Drops empty fields, so a record shows only what somebody filled in."""
    if isinstance(value, dict):
        out = {k: _compact(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v not in (None, "", [], {}, False)}
    return [_compact(v) for v in value] if isinstance(value, list) else value


def dump(kind: str, record: _Record) -> dict[str, Any]:
    return {"kind": kind, "schema": SCHEMA, **_compact(record.model_dump(mode="json"))}


def record_of(entity: Entity) -> tuple[str, _Record] | None:
    """The kind and record a page holds, or None for an ordinary page."""
    raw = entity.attributes.get("record")
    if not isinstance(raw, dict) or raw.get("kind") != KIND_OF_TYPE.get(entity.entity_type):
        return None
    try:
        return raw["kind"], parse(raw["kind"], raw)
    except ValidationError:
        return None  # written by a newer lake; the page still opens


def check_page(entity_type: str, attributes: dict[str, Any]) -> dict[str, Any]:
    """The attributes to store for a page, with any record on it checked."""
    raw = attributes.get("record")
    if raw is None:
        return attributes
    kind = raw.get("kind") if isinstance(raw, dict) else None
    if kind not in KINDS or PAGE_TYPE[kind] != entity_type:
        raise ValidationError("The record on this page does not match the kind of page")
    record = parse(kind, raw)
    if record.questions:
        raise ValidationError("Open questions stay in your own notes; leave them out of a shared page")
    return {**attributes, "record": dump(kind, record)}


def _identity(item: Any) -> Any:
    """What makes two list entries the same one: a link's name, a figure's name, otherwise the words."""
    if isinstance(item, str):
        return item.casefold()
    return item["name"].casefold() if "name" in item else repr(_compact(item)).casefold()


def _add(old: Any, new: Any) -> Any:
    if isinstance(old, dict) and isinstance(new, dict):
        return {**old, **{k: _add(old.get(k), v) for k, v in new.items()}}
    if isinstance(old, list) and isinstance(new, list):
        out = {_identity(i): i for i in old}
        for item in new:
            out[_identity(item)] = _add(out.get(_identity(item)), item)
        return list(out.values())
    return new if old in (None, "") else old


def add_to(kind: str, old: _Record, new: _Record) -> _Record:
    """The old record with the new one's list entries and any fields the old one left empty. Nothing is replaced."""
    return parse(kind, _add(old.model_dump(mode="json"), new.model_dump(mode="json")))


def refs(record: BaseModel) -> Iterator[tuple[str, Ref]]:
    """Every link in a record, with the field it sits in."""
    for name in type(record).model_fields:
        value = getattr(record, name)
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, Ref):
                yield name, item
            elif isinstance(item, BaseModel):
                yield from refs(item)


def texts(value: Any) -> Iterator[str]:
    """Every piece of text in a record."""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    if isinstance(value, dict):
        for v in value.values():
            yield from texts(v)
    elif isinstance(value, list):
        for v in value:
            yield from texts(v)
    elif isinstance(value, str) and value:
        yield value


# ---------------------------------------------------------------------------
# Links between pages
# ---------------------------------------------------------------------------

#: What a link means, read from the page that holds it.
_MEANS = {
    "system": "uses system", "systems": "uses system", "source": "uses data from", "data_sources": "uses data from",
    "from_team": "receives from", "to_team": "sends to", "team": "works with", "followed_by": "is followed by", "sop": "answers with",
}


class Directory:
    """Finds pages by key or name among the pages one reader may see. It is given nothing else."""

    def __init__(self, pages: Iterable[Entity], near: Sequence[str] = ()) -> None:
        """``near`` lists the units to prefer, nearest first, when pages of several units share a name."""
        self._near = near
        self.pages = [e for e in pages if e.status != "archived"]
        self._by_key: dict[str, Entity] = {}
        self._titled: dict[tuple[str, str], list[Entity]] = {}
        self._also_called: dict[tuple[str, str], list[Entity]] = {}
        for e in sorted(self.pages, key=lambda e: (e.created_at, e.entity_id)):
            self._by_key[e.canonical_key] = e
            kind = _group(e.entity_type)
            self._titled.setdefault((kind, e.display_name.casefold().strip()), []).append(e)
            for name in {a.casefold().strip() for a in e.aliases}:
                self._also_called.setdefault((kind, name), []).append(e)

    def find(self, where: str, link: Ref, near: Sequence[str] = ()) -> Entity | None:
        """The one page a link means, or None if there is none of the right kind or more than one of that name."""
        named = self.named(where, link, near)
        return named[0] if len(named) == 1 else None

    def named(self, where: str, link: Ref, near: Sequence[str] = ()) -> list[Entity]:
        """Every page the link could mean. A page's own title counts before another page's other names, and a page of a
        unit in ``near`` before the same name elsewhere: a record shared one layer up leaves a copy of that name in each."""
        kind = _WANTS.get(where)  # None for a link the lake itself makes, which can go to any page
        for key in (link.ref, link.name):
            if key and (page := self._by_key.get(key.lower())) is not None:
                return [page] if kind in (None, _group(page.entity_type)) else []
        if link.ref:
            return []  # it named one page, which this reader cannot see; another of the same name is not it
        name = (kind or "page", link.name.casefold().strip())
        found = self._titled.get(name) or self._also_called.get(name) or []
        if len(found) > 1:
            for unit in near or self._near:
                if here := [e for e in found if e.attributes.get("home_unit_id") == unit]:
                    return here
        return found

    def wrong_kind(self, where: str, link: Ref) -> Entity | None:
        """The page a link names by its key, when a link here cannot go to a page of that kind."""
        page = next((p for key in (link.ref, link.name) if key and (p := self._by_key.get(key.lower())) is not None), None)
        return page if page is not None and _WANTS.get(where) not in (None, _group(page.entity_type)) else None

    def like(self, entity_type: str, names: Iterable[str]) -> list[Entity]:
        """Pages of this kind that already go by one of these names, whatever the case or punctuation."""
        wanted = {_letters(n) for n in names} - {""}
        return [e for e in self.pages if e.entity_type == entity_type and not wanted.isdisjoint(map(_letters, (e.display_name, *e.aliases)))]

    def record_links(self) -> list[tuple[Entity, str, Entity]]:
        """(page, what the link means, page it points at) for every record."""
        out: dict[tuple[str, str, str], tuple[Entity, str, Entity]] = {}
        for page in self.pages:
            held = record_of(page)
            if held is None:
                continue
            for where, link in refs(held[1]):
                other = self.find(where, link, (str(page.attributes.get("home_unit_id")),))
                if other is not None and other.entity_id != page.entity_id:
                    means = "is held in" if held[0] == "data_source" else _MEANS[where]
                    out.setdefault((page.entity_id, means, other.entity_id), (page, means, other))
        return list(out.values())


def _letters(name: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", name.casefold()))


_TEAM_TYPES = frozenset({"team", "business_unit", "firm"})
_WANTS = {
    "system": "app", "systems": "app", "source": "data_source", "data_sources": "data_source", "sop": "sop",
    "from_team": "team", "to_team": "team", "team": "team", "followed_by": "team",
}


#: The only kinds of page a record links from or to, so nothing else needs reading to follow links.
LINKED_TYPES = frozenset({*PAGE_TYPE.values(), *_TEAM_TYPES})


def _group(entity_type: str) -> str:
    return "team" if entity_type in _TEAM_TYPES else entity_type


# ---------------------------------------------------------------------------
# Showing a record
# ---------------------------------------------------------------------------

Show = Callable[[str, Ref], str]


def plain(_where: str, link: Ref) -> str:
    return link.name


def sections(kind: str, record: _Record, show: Show = plain) -> list[tuple[str, list[str]]]:
    """A record as titled lists of lines. ``show`` turns a link into text, so each reader sees their own links."""
    out: list[tuple[str, list[str]]] = []

    def add(title: str, lines: Iterable[str]) -> None:
        kept = [line for line in lines if line]
        if kept:
            out.append((title, kept))

    def line(label: str, value: str) -> str:
        return f"{label}: {value}" if value else ""

    def link(where: str, ref: Ref | None) -> str:
        return show(where, ref) if ref is not None else ""

    def also(value: str, joiner: str = ". ") -> str:
        return f"{joiner}{value}" if value else ""

    if isinstance(record, SystemRecord):
        add("At a glance", [line("Owner", record.owner), line("Address", record.url), line("How to get access", record.access)])
    elif isinstance(record, DataSourceRecord):
        add("Where to get it", [
            line("Location", record.location), line("System", link("system", record.system)), line("How to get it", record.how_to_get),
            line("Which date to ask for", record.as_of_rule), line("Refreshed", record.refresh), line("Owner", record.owner),
            line("Contact", record.contact), line("How to get access", record.access), line("Last checked", record.last_checked),
        ])
        add("Figures it holds", [
            f.name + (f" ({f.unit})" if f.unit else "") + (", main source" if f.main else "") + also(f.definition, ": ") + also(f.how_to_get)
            for f in record.figures
        ])
    elif isinstance(record, SopRecord):
        add("At a glance", [
            line("Starts when", record.trigger), line("How often", record.frequency), line("Owner", record.owner),
            line("Approved by", record.approver),
        ])
        add("What you need", [
            i.what + also(link("source", i.source), " from ") + also(link("from_team", i.from_team), ", sent by ") + also(i.how, ": ")
            for i in record.inputs
        ])
        add("Steps", [
            f"{n}. {s.do}" + also(link("system", s.system), " in ") + also(s.check, ". Check: ") for n, s in enumerate(record.steps, 1)
        ])
        add("What it produces", [o.what + also(link("to_team", o.to_team), ", for ") for o in record.outputs])
        add("Exceptions", record.exceptions)
        add("Teams that follow it", [link("followed_by", t) for t in record.followed_by])
    elif isinstance(record, ProfileRecord):
        add("Role", [record.role])
        add("Responsibilities", record.responsibilities)
        add("Requests that come in", [
            r.ask + also(link("from_team", r.from_team), ", from ") + also(r.frequency, ", ") + also(link("sop", r.sop), ". Procedure: ")
            for r in record.requests
        ])
        add("Works with", [link("team", w.team) + also(w.about, ": ") for w in record.works_with])
        add("Systems", [link("systems", s) for s in record.systems])
        add("Data sources", [link("data_sources", s) for s in record.data_sources])
    add("Questions to answer", record.questions)
    return out


def figures_named(entity: Entity, query: str) -> list[str]:
    """The figures a data source holds whose name or meaning has every word of the query."""
    held = record_of(entity) if entity.entity_type == PAGE_TYPE["data_source"] else None
    words = query.casefold().split()
    if held is None or not words or not isinstance(held[1], DataSourceRecord):
        return []
    return [f.name for f in held[1].figures if all(w in f"{f.name} {f.definition}".casefold() for w in words)]


def search_text(attributes: dict[str, Any]) -> str:
    """The words of the record on a page, for search."""
    raw = attributes.get("record")
    return " · ".join(texts({k: v for k, v in raw.items() if k not in ("kind", "schema")})) if isinstance(raw, dict) else ""


# ---------------------------------------------------------------------------
# Personal notes
# ---------------------------------------------------------------------------


def to_note(kind: str, record: _Record) -> str:
    """A record as a private note: the fields as front matter, then the same thing to read."""
    head = yaml.safe_dump(dump(kind, record), sort_keys=False, allow_unicode=True, width=1000)
    body = [f"# {record.name}", ""] + ([record.summary, ""] if record.summary else [])
    for title, lines in sections(kind, record):
        body += [f"## {title}", *(ln if title == "Steps" else f"- {ln}" for ln in lines), ""]
    return f"---\n{head}---\n" + "\n".join(body).rstrip() + "\n"


def from_note(content: str) -> tuple[str, _Record] | None:
    """The kind and record in a note, or None when it does not hold a readable one."""
    if not content.startswith("---\n"):
        return None
    head, end, _ = content[4:].partition("\n---\n")
    if not end:
        return None
    try:
        raw = yaml.safe_load(head)
        return (raw["kind"], parse(raw["kind"], raw)) if isinstance(raw, dict) and raw.get("kind") in KINDS else None
    except (yaml.YAMLError, ValidationError):
        return None


# ---------------------------------------------------------------------------
# What is missing, and whether two procedures are the same
# ---------------------------------------------------------------------------


def gaps(kind: str, record: _Record) -> list[str]:
    """Questions whose answers would complete the record, most useful first."""
    n = record.name
    asks: list[tuple[bool, str]] = []
    if isinstance(record, SystemRecord):
        asks = [
            (not record.summary, f"What do people use {n} for?"), (not record.owner, f"Which team or role looks after {n}?"),
            (not record.access, f"How does someone get access to {n}?"),
        ]
    elif isinstance(record, DataSourceRecord):
        asks = [
            (not record.owner, f"Which team or role owns {n}?"),
            (not record.location and record.system is None, f"Where is {n} kept?"),
            (not record.figures and not record.summary, f"What do people take from {n}?"),
            (not record.how_to_get, f"How do you get what you need out of {n}?"),
            (not record.refresh, f"How often is {n} updated?"),
            (bool(record.figures) and not record.as_of_rule, f"Which date or cut-off should people ask for in {n}?"),
        ]
    elif isinstance(record, SopRecord):
        asks = [
            (not record.steps, f"What are the steps of {n}, in order?"), (not record.trigger, f"What starts {n}?"),
            (not record.inputs, f"What data or documents does {n} need?"),
            *((i.source is None, f"Where does '{i.what}' come from?") for i in record.inputs),
            (not record.outputs, f"What does {n} produce, and which team gets it?"),
            (not record.owner, f"Which team or role owns {n}?"), (not record.exceptions, f"What goes wrong in {n}, and what do you do then?"),
        ]
    elif isinstance(record, ProfileRecord):
        asks = [
            (not record.role, "What is the role, in one line?"), (not record.responsibilities, "What are the main responsibilities?"),
            (not record.requests, "What do other teams ask for most often?"), (not record.systems, "Which systems are used most?"),
            (not record.works_with, "Which other teams are worked with, and about what?"),
        ]
    return list(dict.fromkeys(question for missing, question in asks if missing))


#: How alike two procedures must be to count as the same one.
SAME_PROCEDURE = 0.6
_STEP_ALIKE = 0.5
_WORD = re.compile(r"[a-z0-9]+")
_SKIP = frozenset("a an the and or of to in on for with at by from into is are it its this that then".split())


def _words(text: str) -> frozenset[str]:
    return frozenset(w[:-1] if len(w) > 4 and w.endswith("s") else w for w in _WORD.findall(text.lower()) if w not in _SKIP)


def _overlap(a: frozenset[str] | set[str], b: frozenset[str] | set[str]) -> float:
    return len(a & b) / len(a | b) if a or b else 0.0


def _uses(sop: SopRecord) -> set[str]:
    return {(link.ref or link.name).casefold() for where, link in refs(sop) if where in ("system", "source")}


def likeness(a: SopRecord, b: SopRecord) -> float:
    """0 to 1: steps that match in the same order, averaged with the systems and sources both use."""
    first, second = [_words(s.do) for s in a.steps], [_words(s.do) for s in b.steps]
    if not first or not second:
        return 0.0
    best = [0] * (len(second) + 1)  # longest common run of alike steps, in order
    for x in first:
        above = 0
        for j, y in enumerate(second, 1):
            here = best[j]
            best[j] = above + 1 if _overlap(x, y) >= _STEP_ALIKE else max(best[j], best[j - 1])
            above = here
    steps = best[-1] / max(len(first), len(second))
    used_a, used_b = _uses(a), _uses(b)
    return steps if not used_a and not used_b else (steps + _overlap(used_a, used_b)) / 2


def same_procedure(a: SopRecord, b: SopRecord) -> bool:
    return likeness(a, b) >= SAME_PROCEDURE


@dataclass
class Derived:
    """What a team's procedures say it uses, so nobody types it twice."""

    systems: list[str] = field(default_factory=list)
    data_sources: list[str] = field(default_factory=list)
    teams: list[str] = field(default_factory=list)

    @classmethod
    def of(cls, sops: Iterable[SopRecord], show: Show) -> Derived:
        found: dict[str, dict[str, None]] = {"app": {}, "data_source": {}, "team": {}}
        for sop in sops:
            for where, link in refs(sop):
                if where != "followed_by":
                    found[_WANTS[where]].setdefault(show(where, link))
        return cls(sorted(found["app"]), sorted(found["data_source"]), sorted(found["team"]))
