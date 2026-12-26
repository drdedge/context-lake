"""Saving, sharing and finding records (systems, data sources, procedures and profiles).

A personal record is a private note. A shared one is a page of a team, business unit or the firm, filed as an
ordinary change, so the approval rules, history and undo are the ones every other page has.

Procedures move up one step at a time: a person's own to their team, a team's to its business unit by one of
the team's stewards, and so on. A person's profile never moves; a team writes its own.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from context_core import records
from context_core.content_checks import find_secrets
from context_core.contents import current
from context_core.exceptions import AuthorizationError, NotFoundError, ValidationError
from context_core.layer_service import _store_of, decorated, org_of, versions_of
from context_core.models import Entity, Principal
from context_core.moving_numbers import find_moving_numbers, maybe_moving_numbers
from context_core.new_pages import page_homes
from context_core.org import FIRM_ALL_GROUP, FIRM_UNIT_ID, OrgDirectory, scope_label
from context_core.policy import most_restrictive_wall, wall_allows
from context_core.records import KIND_LABEL, KINDS, PAGE_TYPE, Directory, Ref, SopRecord
from context_core.versioning import ChangeItemInput

ME = "me"
UNSURE_FIGURE = (
    "This may hold a figure that keeps changing. A limit, contract term or fact fixed at a date is fine; "
    "for a passing reading, say where it comes from instead"
)
#: Anyone may propose these to any unit they belong to. Procedures and profiles climb the layers instead.
_REGISTRY = frozenset({"system", "data_source"})


@dataclass
class RecordPlan:
    """What saving a record would do. Nothing is written until the items are proposed."""

    kind: str
    title: str
    layer: str
    record: dict[str, Any]
    items: list[ChangeItemInput]
    notes: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60].strip("-") or "record"


def _people(org: OrgDirectory) -> Iterable[str]:
    """Names and addresses that point at one person."""
    listed = {login for u in org.units.values() for login in (*u.members, *u.stewards)}
    for ident in org.identities.values():
        listed.update((ident.email, *ident.aliases))
        if " " in ident.display_name.strip():
            yield ident.display_name
    yield from listed
    # "claire.bennett@…" is Claire Bennett, also when the file gives no display name. Members who
    # are not in the list of people may be shared logins, such as fund.operations@
    yield from (" ".join(parts) for a in org.identities if len(parts := a.partition("@")[0].split(".")) == 2 and all(p.isalpha() and len(p) > 1 for p in parts))


def names_a_person(org: OrgDirectory | None, texts: Iterable[str]) -> bool:
    if org is None:
        return False
    whole = "\n".join(texts).casefold()
    return any(re.search(rf"(?<![\w.-]){re.escape(p.casefold())}(?![\w-])", whole) for p in _people(org))


async def readable_pages(store: Any, principal: Principal, types: Iterable[str] | None = None) -> list[Entity]:
    return await store.list_entities(principal=principal, entity_types=list(types) if types else None, limit=None)


async def record_pages(store: Any, principal: Principal) -> list[Entity]:
    """Every page the caller may read that holds a record."""
    pages = await readable_pages(store, principal, PAGE_TYPE.values())
    return [e for e in pages if e.status != "archived" and records.record_of(e) is not None]


def _link_up(record: Any, directory: Directory, org: OrgDirectory | None) -> list[str]:
    """Point each link at the page or team it names, and say which ones could not be."""
    missing: list[str] = []
    notes: list[str] = []
    units = {}
    if org is not None:
        for u in org.units.values():
            for key in (u.id, f"unit:{u.id}", u.name):
                units.setdefault(key.casefold(), u)
    for where, link in records.refs(record):
        unit = units.get((link.ref or link.name).casefold()) if where in ("from_team", "to_team", "team", "followed_by") else None
        if unit is not None:
            link.ref, link.name = f"unit:{unit.id}", unit.name
            continue
        page = directory.find(where, link)
        if page is not None:
            named_by_key = link.name.casefold() == page.canonical_key.casefold()
            link.ref, link.name = page.canonical_key, page.display_name if named_by_key else link.name
        else:
            several, wrong = directory.named(where, link), directory.wrong_kind(where, link)
            link.ref = None
            if several:
                notes.append(f"{link.name} could be any of {', '.join(e.canonical_key for e in several[:5])}, so it is not linked. Send the key of the right one")
            elif wrong is not None:
                notes.append(f"{wrong.canonical_key} is not the kind of page that belongs there, so it is not linked")
            elif link.name not in missing:
                missing.append(link.name)
    if missing:
        notes.append("Not on file yet, so kept as a plain name: " + ", ".join(missing[:10]))
    return list(dict.fromkeys(notes))


def _nearest(org: OrgDirectory | None, principal: Principal, layer: str) -> list[str]:
    """The unit a record is for and those above it, or for a personal record the person's own units."""
    if layer == ME or org is None:
        return list(principal.unit_ids)
    out, unit = [], org.units.get(layer.removeprefix("unit:"))
    while unit is not None:
        out.append(unit.id)
        unit = org.units.get(unit.parent) if unit.parent else None
    return out


def alike_note(alike: Iterable[Entity]) -> list[str]:
    """What to tell someone who is about to add a page that may be on file under another name. Nothing is merged for them."""
    found = [f"{e.display_name} ({e.canonical_key})" for e in alike]
    return [f"This may already be on file as {' or '.join(found[:3])}. If it is, change that page instead"] if found else []


def _keep_open_links(record: Any, directory: Directory, layer: str, wall: Any) -> list[str]:
    """Drop the key of any page that some readers of the new one could not open: a key can say what a page is about."""
    readers = {FIRM_ALL_GROUP} if layer == FIRM_UNIT_ID else {FIRM_ALL_GROUP, f"unit:{layer}"}
    hidden: list[str] = []
    for where, link in records.refs(record):
        page = directory.find(where, link) if link.ref and not link.ref.startswith("unit:") else None
        if page is not None and not (readers.intersection(page.read_acl_groups) and wall_allows(wall, page.wall_side)):
            link.ref = None
            if link.name not in hidden:
                hidden.append(link.name)
    return hidden


async def _personal_records(store: Any, principal: Principal) -> list[tuple[Any, str, Any]]:
    out = []
    for note in await store.list_memories(principal=principal):
        held = records.from_note(note.content) if records.NOTE_TAG in note.tags else None
        if held is not None:
            out.append((note, *held))
    return out


async def _source(store: Any, principal: Principal, based_on: str, kind: str) -> tuple[Any, Entity | None]:
    """The record being shared, and its page when it already belongs to a unit."""
    for note, held, record in await _personal_records(store, principal):
        if note.memory_id == based_on:
            if held == "profile":
                raise ValidationError("A personal profile stays private. Write the parts that describe the team into the team's profile")
            if held != kind:
                raise ValidationError(f"'{based_on}' is a {KIND_LABEL[held]}, not a {KIND_LABEL[kind]}")
            return record, None
    page = await store.get_entity(based_on, principal=principal)
    held_page = records.record_of(page) if page is not None and page.status != "archived" else None
    if page is None or held_page is None or held_page[0] != kind:
        raise NotFoundError(f"No {KIND_LABEL[kind]} found for based_on")
    return held_page[1], page


def _check_step(org: OrgDirectory, principal: Principal, kind: str, layer: str, source: Entity | None, personal: bool) -> None:
    """One step up at a time, and only by someone who answers for the step below."""
    unit = org.units[layer]
    if source is not None:
        home = str(source.attributes.get("home_unit_id") or "")
        if home not in org.units or org.units[home].parent != layer:
            raise ValidationError(f"A {KIND_LABEL[kind]} moves up one step at a time")
        if home not in principal.steward_unit_ids:
            raise AuthorizationError(f"Only a steward of {org.units[home].name} can propose its {KIND_LABEL[kind]} more widely")
    elif personal and kind == "sop" and unit.kind != "team":
        raise ValidationError("Your own procedure goes to your team first")
    elif kind not in _REGISTRY and unit.kind != "team" and layer not in principal.steward_unit_ids:
        raise ValidationError(
            f"A {scope_label(unit.kind)} {KIND_LABEL[kind]} is written by its stewards, or shared from a team with based_on"
        )


async def plan_record(
    runtime: Any,
    principal: Principal,
    *,
    kind: str,
    fields: dict[str, Any] | None = None,
    layer: str = ME,
    id: str | None = None,
    based_on: str | None = None,
    add: bool = False,
) -> RecordPlan:
    """Check a record and work out the change that saves it. Writes nothing; raises ValidationError when it is wrong.

    ``layer`` is "me" or a unit id. ``id`` rewrites that note or page; without it, a
    profile, system or data source the unit already has is added to. ``based_on`` shares one of the caller's own
    procedures, or a record from the layer below; ``fields`` may then be left out to share it as it is.
    With ``add``, a record of the same name is only ever added to, the person's own ones too. A procedure is then refused:
    its steps are in order, so somebody has to say where new ones go.
    """
    if kind not in KINDS:
        raise ValidationError(f"kind must be one of {', '.join(KINDS)}")
    principal = decorated(runtime, principal)
    if principal.viewer_only or principal.revoked:
        raise AuthorizationError("Viewers have read-only access")
    store, org = _store_of(runtime), org_of(runtime)

    source_page: Entity | None = None
    if based_on:
        source, source_page = await _source(store, principal, based_on, kind)
        if not fields:
            fields = source.model_dump(mode="json")
    record = records.parse(kind, fields)
    notes: list[str] = []
    if layer != ME and record.questions:
        record.questions = []
        notes.append("Open questions stay in your own notes and were left out")

    words = list(records.texts(record))
    secrets = [r for w in words for r in find_secrets(w)]
    if secrets:
        raise ValidationError("Content check failed: " + "; ".join(dict.fromkeys(secrets)))
    pages = await readable_pages(store, principal, records.LINKED_TYPES)
    directory = Directory(pages, near=_nearest(org, principal, layer))
    await refuse_moving_numbers(store, principal, words, pages=pages)
    if any(maybe_moving_numbers(w) for w in words):
        notes.append(UNSURE_FIGURE)

    asks = records.gaps(kind, record)  # before links change a name to its page's
    notes += _link_up(record, directory, org)
    if layer == ME:
        return await _personal_plan(store, principal, kind, record, id, notes, asks, add)

    if org is None:
        raise ValidationError("Sharing needs an organisation file (ECL_ORG_CONFIG)")
    layer = layer.removeprefix("unit:")
    if layer not in {h["unit_id"] for h in page_homes(principal, org)}:
        raise AuthorizationError("You can only add pages to your own teams, where a steward can approve them")
    if names_a_person(org, words):
        raise ValidationError("Shared pages name teams and roles, not people. Use the team or role and a shared mailbox")

    page = next((e for e in pages if id in (e.canonical_key, e.entity_id)), None) if id else None
    if id and (page is None or records.KIND_OF_TYPE.get(page.entity_type) != kind):
        raise NotFoundError(f"No {KIND_LABEL[kind]} with that id")
    if page is not None and page.attributes.get("home_unit_id", layer) != layer:
        raise ValidationError("That page belongs to another team")
    _check_step(org, principal, kind, layer, source_page, bool(based_on) and source_page is None)

    at_home = [e for e in pages if e.entity_type == PAGE_TYPE[kind] and e.attributes.get("home_unit_id") == layer and e.status != "archived"]
    new_wall = most_restrictive_wall(principal.wall_side, *([source_page.wall_side] if source_page else []))
    if page is None:
        # a page on the other side of the barrier is a different page, never one to add to
        beside = [e for e in at_home if e.wall_side == new_wall]
        same = next((e for e in beside if kind == "profile" or e.display_name.casefold() == record.name.casefold()), None)
        held = records.record_of(same) if same is not None else None
        if same is not None and (kind == "sop" or held is None):
            raise ValidationError(f"There is already a {KIND_LABEL[kind]} called {same.display_name}. Update it with id={same.canonical_key}")
        if same is not None and held is not None:
            # a colleague's entry adds to the one on file, so nobody wipes out what others wrote
            record = records.add_to(kind, held[1], record)
            if records.dump(kind, record) == records.dump(kind, held[1]):
                raise ValidationError(f"{same.display_name} ({same.canonical_key}) already says all of this")
            page, asks = same, records.gaps(kind, record)
            notes.append(f"Added to {same.display_name} ({same.canonical_key}), which is already on file. Nothing there was replaced")
        elif kind in ("system", "data_source"):
            alike = directory.like(PAGE_TYPE[kind], (record.name, *record.also_called))
            notes += alike_note(e for e in alike if source_page is None or e.entity_id != source_page.entity_id)
        if isinstance(record, SopRecord):
            for e in at_home:
                held = records.record_of(e)
                if held is not None and isinstance(held[1], SopRecord) and records.same_procedure(record, held[1]):
                    notes.append(f"Close to {e.display_name} ({e.canonical_key}). Consider updating that one instead")

    wall = page.wall_side if page is not None else new_wall
    hidden = _keep_open_links(record, directory, layer, wall)
    if hidden:
        notes.append("Not everyone who reads this page can open: " + ", ".join(hidden) + ". Their names stay in the text")
    stored = records.dump(kind, record)
    shared = {
        "display_name": record.name,
        "description": record.summary or f"{KIND_LABEL[kind].capitalize()} of {org.units[layer].name}",
        "aliases": list(getattr(record, "also_called", [])),
    }
    filed, unknown = await topics_called(store, principal, record.topics)
    if unknown:
        notes.append("Not a topic here, so the page is not filed under: " + ", ".join(unknown))
    if page is not None:  # where it is filed already stays
        here = {t.slug for t in await store.list_topics(principal=principal, include_archived=True)}
        filed = sorted({*filed, *here.intersection(page.attributes.get("topics") or [])})
    topics = {"topics": filed} if filed else {}
    if page is not None:
        payload = {**shared, "attributes": {**page.attributes, **topics, "record": stored}}
        item = ChangeItemInput(record_type="entity", op="upsert", record_id=page.entity_id, payload=payload)
        title = f"Update {KIND_LABEL[kind]}: {record.name}"
    else:
        slug, stewards = _slug(record.name), f"unit:{layer}:stewards"
        new = Entity(
            entity_id=f"ent-{kind.replace('_', '-')}-{slug}",
            entity_type=PAGE_TYPE[kind],
            canonical_key=f"{kind}:{slug}",
            wall_side=wall,
            read_acl_groups=[FIRM_ALL_GROUP if layer == FIRM_UNIT_ID else f"unit:{layer}"],
            write_acl_groups=[stewards],
            owner_group=stewards,
            attributes={"home_unit_id": layer, **topics, "record": stored},
            **shared,
        )
        item = ChangeItemInput(record_type="entity", op="upsert", record_id=new.entity_id, payload=new.model_dump(mode="json"))
        title = f"New {KIND_LABEL[kind]}: {record.name}"
    return RecordPlan(kind, title, layer, stored, [item], notes, asks)


async def topics_called(store: Any, principal: Principal, names: list[str]) -> tuple[list[str], list[str]]:
    """The ids of the topics with these names, ids or synonyms, and the names that match none."""

    def key(name: str) -> str:
        return " ".join(re.findall(r"[^\W_]+", name.casefold()))

    topics = await store.list_topics(principal=principal, include_archived=True) if names else []
    by_name: dict[str, str] = {}
    for words in (lambda t: t.alt_labels, lambda t: [t.pref_label], lambda t: [t.slug]):  # an id wins over a label, a label over a synonym
        for t in topics:
            now = current(topics, t)
            if now.status == "active":
                by_name.update({key(w): now.slug for w in words(t)})
    found = {n: by_name.get(key(n.strip().removeprefix("topic:"))) for n in names}
    return sorted({s for s in found.values() if s}), [n for n, s in found.items() if not s]


async def already_added(store: Any, new: Entity, principal: Principal) -> Entity | None:
    """A page approved since ``new`` was proposed, which ``new`` should now be added to instead."""
    kind = records.KIND_OF_TYPE.get(new.entity_type)
    if kind in (None, "sop") or records.record_of(new) is None:
        return None
    for page in await readable_pages(store, principal, [new.entity_type]):
        same_name = kind == "profile" or page.display_name.casefold() == new.display_name.casefold()
        same_place = page.attributes.get("home_unit_id") == new.attributes.get("home_unit_id") and page.wall_side == new.wall_side
        if same_name and same_place and page.status != "archived" and page.entity_id != new.entity_id and records.record_of(page) is not None:
            return page
    return None


async def _personal_plan(
    store: Any, principal: Principal, kind: str, record: Any, id: str | None, notes: list[str], asks: list[str], add: bool = False
) -> RecordPlan:
    mine = await store.list_memories(principal=principal)
    key = f"{kind}/{'me' if kind == 'profile' else _slug(record.name)}"
    note = next((m for m in mine if (m.memory_id == id if id else m.key == key and m.scope_type == "user")), None)
    if id and (note is None or records.NOTE_TAG not in note.tags or not note.key.startswith(f"{kind}/")):
        raise NotFoundError(f"No {KIND_LABEL[kind]} of yours with that id")
    if add and note is not None and (held := records.from_note(note.content)) is not None:
        if kind == "sop":
            raise ValidationError(f"You already have a procedure called {held[1].name}. Change it with page={note.memory_id} and every field")
        record = records.add_to(kind, held[1], record)
        if records.dump(kind, record) == records.dump(kind, held[1]):
            raise ValidationError(f"Your notes on {held[1].name} already say all of this")
        asks = records.gaps(kind, record)
        notes.append("Added to what you already have. Nothing there was replaced")
    payload = {
        "scope_type": "user",
        "key": note.key if note is not None else key,
        "content": records.to_note(kind, record),
        # "user" notes are never promoted, compared or suggested as text; records are shared only by plan_record
        "memory_type": "user",
        "description": record.summary[:200],
        "tags": [records.NOTE_TAG, kind],
        "origin": note.origin if note is not None else "mcp",
    }
    item = ChangeItemInput(record_type="memory", op="upsert", record_id=note.memory_id if note is not None else None, payload=payload)
    verb = "Update" if note is not None else "Save"
    return RecordPlan(kind, f"{verb} my {KIND_LABEL[kind]}: {record.name}", ME, records.dump(kind, record), [item], notes, asks)


async def save_record(
    runtime: Any, principal: Principal, *, reason: str = "", source: str | None = None, **what: Any
) -> dict[str, Any]:
    """Plan a record and file it. Personal records are saved at once; shared ones wait for a steward."""
    principal = decorated(runtime, principal)
    plan = await plan_record(runtime, principal, **what)
    versions = versions_of(runtime)
    if versions is None:
        raise ValidationError("Version control is not enabled for this runtime")
    cs = await versions.propose(title=plan.title, items=plan.items, principal=principal, reason=reason.strip(), source=source)
    outcome = "awaiting" if cs.status == "proposed" else "saved"
    item = cs.items[0]
    saved_as = (item.after or {}).get("canonical_key") or item.record_id
    return {
        "outcome": outcome, "change_set_id": cs.change_id, "id": saved_as, "layer": plan.layer, "kind": plan.kind,
        "record": plan.record, "notes": plan.notes, "gaps": plan.gaps,
        **({"approvers": cs.approvers} if outcome == "awaiting" else {}),
    }


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _shown(directory: Directory, org: OrgDirectory | None, where: str, link: Ref) -> dict[str, Any]:
    page = directory.find(where, link)
    if page is not None:
        return {"id": page.canonical_key, "name": page.display_name}
    return {"id": None, "name": link.name}


def used_by(directory: Directory, page: Entity) -> list[dict[str, str]]:
    """The procedures and other records that use a page, among those the caller may read."""
    out: dict[str, dict[str, str]] = {}
    for source, means, target in directory.record_links():
        if target.entity_id == page.entity_id:
            out.setdefault(source.canonical_key, {"id": source.canonical_key, "name": source.display_name, "how": means})
    return sorted(out.values(), key=lambda u: u["name"].casefold())


async def list_records(
    runtime: Any, principal: Principal, *, kind: str | None = None, layer: str | None = None, query: str | None = None
) -> list[dict[str, Any]]:
    """The caller's own records and the shared ones they may read."""
    if kind is not None and kind not in KINDS:
        raise ValidationError(f"kind must be one of {', '.join(KINDS)}")
    principal = decorated(runtime, principal)
    store = _store_of(runtime)
    out: list[dict[str, Any]] = []
    if layer in (None, ME) and runtime_allows_notes(runtime, principal):
        for note, held, record in await _personal_records(store, principal):
            out.append(_row(note.memory_id, held, ME, record))
    if layer != ME:
        for page in await record_pages(store, principal):
            held, record = records.record_of(page)  # type: ignore[misc]
            home = str(page.attributes.get("home_unit_id") or "")
            if layer is None or home == layer.removeprefix("unit:"):
                out.append(_row(page.canonical_key, held, home, record))
    words = (query or "").casefold().split()
    return [
        r for r in out
        if (kind is None or r["kind"] == kind) and all(w in " ".join(records.texts(r["record"])).casefold() for w in words)
    ]


def _row(ident: str, kind: str, layer: str, record: Any) -> dict[str, Any]:
    return {"id": ident, "kind": kind, "layer": layer, "record": records.dump(kind, record), "gaps": records.gaps(kind, record)}


def runtime_allows_notes(runtime: Any, principal: Principal) -> bool:
    policy = getattr(runtime, "policy", None) or getattr(getattr(runtime, "registry", None), "policy", None)
    return policy is None or policy.is_memory_allowed(principal)


async def get_record(runtime: Any, principal: Principal, id: str) -> dict[str, Any]:
    """One record, what its links point at, and what uses it."""
    principal = decorated(runtime, principal)
    store = _store_of(runtime)
    directory = Directory(await readable_pages(store, principal, records.LINKED_TYPES))
    page = next((e for e in directory.pages if id in (e.canonical_key, e.entity_id)), None)
    if page is not None and (held := records.record_of(page)) is not None:
        row = _row(page.canonical_key, held[0], str(page.attributes.get("home_unit_id") or ""), held[1])
        return row | {"links": _links(directory, held[1]), "used_by": used_by(directory, page)}
    if runtime_allows_notes(runtime, principal):
        for note, kind, record in await _personal_records(store, principal):
            if note.memory_id == id:
                return _row(note.memory_id, kind, ME, record) | {"links": _links(directory, record), "used_by": []}
    raise NotFoundError("Resource not found")


def _links(directory: Directory, record: Any) -> list[dict[str, Any]]:
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for where, link in records.refs(record):
        seen.setdefault((where, link.name), {"field": where, **_shown(directory, None, where, link)})
    return list(seen.values())


#: Other words people use for the same measure, so "assets under management" finds "Fund AUM".
_SAME = {"aum": "assets under management", "nav": "net asset value", "pnl": "p&l", "irr": "internal rate of return"}
_NOISE = frozenset("the a an of for our what is where are get find current latest do i we how to".split())


def _terms(text: str) -> set[str]:
    low = f" {text.casefold()} "
    for short, full in _SAME.items():
        low = low.replace(full, short)
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9&]+", low)} - _NOISE


async def find_data(runtime: Any, principal: Principal, what: str, *, limit: int = 5) -> dict[str, Any]:
    """Where a figure or kind of data lives, who owns it, how to get it and which procedures use it."""
    principal = decorated(runtime, principal)
    if not (what or "").strip():
        raise ValidationError("Say which figure or data you are looking for")
    directory = Directory(await readable_pages(_store_of(runtime), principal, records.LINKED_TYPES))
    return {"what": what, "sources": _find(directory, what)[:limit]}


def _find(directory: Directory, what: str) -> list[dict[str, Any]]:
    want = _terms(what)
    found: list[tuple[float, str, dict[str, Any]]] = []
    for page in directory.pages:
        held = records.record_of(page)
        if held is None or held[0] != "data_source" or not want:
            continue
        source = held[1]
        assert isinstance(source, records.DataSourceRecord)
        best, figure = 0.0, None
        for f in source.figures:
            score = len(want & _terms(f"{f.name} {f.definition}")) / len(want) + (0.2 if f.main else 0) + (0.3 if _terms(f.name) == want else 0)
            if score > best:
                best, figure = score, f
        whole = len(want & _terms(" ".join((source.name, source.summary, *source.also_called)))) / len(want)
        if max(best, whole) < 0.5:
            continue
        uses = used_by(directory, page)
        found.append((max(best, whole), source.name, {
            "id": page.canonical_key, "name": source.name,
            **({"figure": records._compact(figure.model_dump())} if figure is not None and best >= 0.5 else {}),
            "where": source.location or (source.system.name if source.system else ""),
            "how_to_get": (figure.how_to_get if figure is not None and best >= whole else "") or source.how_to_get,
            "as_of_rule": source.as_of_rule, "refresh": source.refresh, "owner": source.owner, "contact": source.contact,
            "access": source.access, "used_by": uses, "gaps": records.gaps("data_source", source),
        }))
    return [entry for _, _, entry in sorted(found, key=lambda f: (-f[0], f[1]))]


async def refuse_moving_numbers(
    store: Any, principal: Principal, texts: Iterable[str], *, pages: list[Entity] | None = None
) -> None:
    """Refuse a figure that will be out of date tomorrow, and say where the lake thinks it lives."""
    measures = list(dict.fromkeys(m for t in texts for m in find_moving_numbers(t)))
    if not measures:
        return
    if pages is None:
        pages = await readable_pages(store, principal, records.LINKED_TYPES)
    directory = Directory(pages)
    places = {s["id"]: s["name"] for m in measures for s in _find(directory, m)[:2]}
    say = ", ".join(measures)
    if places:
        hint = "Point to the source instead: " + ", ".join(f"{name} ({key})" for key, name in places.items())
    else:
        hint = "Save where it comes from instead, as a data_source: the system, the owner and how to get it"
    raise ValidationError(f"This holds a figure that keeps changing ({say}), and the wiki does not keep those. {hint}")
