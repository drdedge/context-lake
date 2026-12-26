"""Caller-bound primitives behind the compact curation MCP surface (Wave 2 contract).

get_context, search, read, remember, sync_memories, curation_inbox, promote, propose_correction,
flag and decide. MCP writes carry source "harness"; the approval rules decide what auto-merges.
A change to a shared layer first waits for the user's own approval on a signed-in page (ADR-017).
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from itertools import chain, islice
from typing import Any

from context_core import curation, promotions, proposals, record_service
from context_core import links as web_links
from context_core.assistant_tools import check_call, check_correction, check_items
from context_core.content_checks import content_reasons
from context_core.domain_work import domain_work
from context_core.exceptions import NotFoundError, PendingApprovalError, ValidationError
from context_core.filing import pages_under, split_topics
from context_core.glossary import other_names
from context_core.layers import INTERNAL_ONLY
from context_core.layer_service import decorated, versions_of
from context_core.memory_sync import sync_memories
from context_core.models import Principal
from context_core.moving_numbers import find_moving_numbers
from context_core.org import FIRM_UNIT_ID, scope_label
from context_core.page_refs import CONTEXT_LINES, PageText, excerpt, format_ref, markdown_text, parse_range, parse_ref, plain_text
from context_core.versioning import claim_slot_id
from context_core.wiki import SOURCES, predicate_label
from context_query.text_search import page_lines
from pydantic import ValidationError as PydanticValidationError

from context_mcp.primitives import (
    tool_flag_knowledge_gap,
    tool_get_layer_context,
    tool_memory_upsert,
)
from context_mcp.runtime import LakeRuntime
from context_mcp.security import sanitize_uri_secrets
from context_mcp.wiki_tools import open_glossary, open_guide, open_page, open_topic, page_links, topics_named

SOURCE = "harness"
#: What `read` takes for the firm's terms.
GLOSSARY = "glossary"
LAYERS = ("user", "team", "bu", "firm")


def _url(kind: str, ident: str) -> str:
    """Web app link for a result: pages by canonical key, memories on My Context, inbox items by id.

    Claims link to their subject's page (pass the subject's canonical key)."""
    if kind in ("page", "claim"):
        return web_links.page_url(ident)
    if kind == "topic":
        return web_links.topic_url(ident)
    if kind == "memory":
        return web_links.my_context_url()
    return web_links.inbox_url(ident)


def _snippet(text: str, n: int = 200, hits: Sequence[str] = ()) -> str:
    """The start of a text or, for a search, the part of it that holds the most of the words that matched."""
    t = " ".join(str(text or "").split())
    if len(t) <= n:
        return t
    at = _best_start(t, hits, n) if hits else 0
    part = t[at : at + n - 1 - bool(at)]
    return ("…" if at else "") + part.strip() + ("…" if at + len(part) < len(t) else "")


_PLACES = 40  # of each word, so a long text of the same few words stays quick
_LEAD = 50  # what is shown before the first word that matched, so it can be read in its sentence


def _best_start(text: str, hits: Sequence[str], n: int) -> int:
    low = text.lower()
    places = sorted((m.start(), m.end(), h.lower()) for h in hits for m in islice(re.finditer(rf"(?<!\w){re.escape(h.lower())}", low), _PLACES))
    places = places or sorted((at, at + len(h), h.lower()) for h in hits if (at := low.find(h.lower())) >= 0)
    if not places or len(low) != len(text):  # a few letters change length in lower case
        return 0
    room = n - _LEAD - 2
    best = max(places, key=lambda p: (len({w for s, e, w in places if s >= p[0] and e <= p[0] + room}), -p[0]))
    if best[1] < n - 1 and len({w for _, e, w in places if e < n}) >= len({w for s, e, w in places if s >= best[0] and e <= best[0] + room}):
        return 0  # the start already shows as much
    start = max(0, min(best[0] - _LEAD, len(text) - n + 2))
    return start if start == 0 else text.find(" ", start, best[0]) + 1 or start


def _passage(entity: Any, hits: Sequence[str]) -> str:
    """The line of a page's record that matched, when its summary holds none of the words."""
    if not hits or any(h.lower() in entity.description.lower() for h in hits):
        return ""
    held = [(len({h for h in hits if h.lower() in line.lower()}), line) for line in page_lines(entity)[1:]]
    most, line = max(held, key=lambda x: x[0], default=(0, ""))
    return _snippet(line, hits=hits) if most else ""


# ---------------------------------------------------------------------------
# get_context
# ---------------------------------------------------------------------------


async def tool_get_context(runtime: LakeRuntime, principal: Principal, *, task: str | None = None) -> dict[str, Any]:
    """Layered directives as markdown plus counts of what is waiting for the caller."""
    principal = decorated(runtime, principal)
    ctx = await tool_get_layer_context(runtime, principal, task=task)
    try:
        ctx["pending"] = await curation.pending_counts(runtime, principal)
    except ValidationError:
        ctx["pending"] = {"suggestions": 0, "awaiting_my_approval": 0, "conflicts": 0}
    return ctx


# ---------------------------------------------------------------------------
# search / read
# ---------------------------------------------------------------------------


async def tool_search_lake(
    runtime: LakeRuntime,
    principal: Principal,
    *,
    query: str,
    layer: str | None = None,
    kind: str | None = None,
    limit: int | None = None,
    match: str = "words",
    ignore_case: bool = True,
    topics: list[str] | None = None,
) -> dict[str, Any]:
    """Search claims (by layer), the caller's own memories and entity pages.

    Every result has a ``ref`` that `read` opens at the right lines. ``matched`` is there only on a partial match.
    Without a ``limit`` there are up to 20 results, and fewer of the partial ones: they are rarely the answer.
    """
    principal = decorated(runtime, principal)
    if layer is not None and layer not in LAYERS:
        raise ValidationError(f"layer must be one of {', '.join(LAYERS)}")
    if kind is not None and kind not in ("claim", "memory", "page"):
        raise ValidationError("kind must be claim, memory or page")
    if match not in ("words", "exact", "regex"):
        raise ValidationError("match must be words, exact or regex")
    usual = limit is None
    limit = 20 if limit is None else max(1, min(int(limit), 100))
    listed = await runtime.store.list_topics(principal=principal, include_archived=True) if match == "words" else []
    found, more = await runtime.retrieval.text.find(
        query, principal=principal, match=match, ignore_case=ignore_case, layer=layer, limit=limit,
        kinds=(kind,) if kind else ("page", "claim", "memory"),
        within=await pages_under(runtime.store, principal, wanted) if (wanted := split_topics(topics)) else None,
        topics=listed,
    )
    if usual:
        whole = [f for f in found if not f.matched]
        kept = whole + [f for f in found if f.matched][: _PARTIAL_AFTER_WHOLE if whole else _PARTIAL_ALONE]
        found, more = kept, more or len(kept) < len(found)
    results = [_result(f) for f in found]
    named = await topics_named(runtime, principal, query, listed) if match == "words" and not (wanted or layer or kind) else []
    if (usage := runtime.extra.get("usage")) is not None and kind != "memory" and layer != "user":
        shared = ((f.entity.canonical_key, not f.matched) for f in found if f.kind != "memory")
        usage.searched(principal, query, chain(shared, ((t["id"], True) for t in named)), "assistants")
    out = {"query": query, "match": match, "topics": named, "results": results, "more": more}
    if match == "words" and not (wanted or layer or kind) and results and "matched" not in results[0] and ("matched" in results[-1] or not more):
        out["complete"] = True  # so nobody goes on to check whether another page fits too
    return out


#: Partial matches shown when the caller sets no limit: after pages that have every word, and when nothing does.
_PARTIAL_AFTER_WHOLE, _PARTIAL_ALONE = 4, 10


def _result(f: Any) -> dict[str, Any]:
    """A match as a search result. Fields with nothing to say are left out, because an assistant reads every one.

    A claim is referred to by its id on its page. `read` finds the lines, so a search does not build every page.
    """
    extra = {k: v for k, v in (("matched", list(f.matched)), ("topics", list(f.topics))) if v}
    if f.kind == "memory":
        text = plain_text(_memory_markdown(f.memory))
        at = f.line + _NOTE_HEADING_LINES if f.line else 1
        return {
            "id": f.memory.memory_id, "kind": "memory", "title": f.memory.key, "snippet": _snippet(text.lines[at - 1] if f.line else f.memory.content, hits=f.hits),
            "layer": "user", "url": _url("memory", f.memory.memory_id),
            "ref": format_ref(f.memory.memory_id, text.version, at, at), "of_lines": len(text.lines), **extra,
        }
    key = f.entity.canonical_key
    if f.kind == "page":
        about: dict[str, Any] = {"snippet": _snippet(f.entity.description, hits=f.hits)} if f.entity.description else {}
        if passage := _passage(f.entity, f.hits):
            about["passage"] = passage
        if names := other_names(f.entity.aliases):
            about["also_called"] = names
        return {"id": key, "kind": "page", "title": f.entity.display_name, **about, "url": _url("page", key), "ref": key, **extra}
    c = f.claim
    return {
        "id": c.claim_id, "kind": "claim", "title": f"{f.entity.display_name} · {predicate_label(c.predicate)}",
        "snippet": _snippet(c.object_value, hits=f.hits), "layer": c.scope_type, "url": _url("claim", key), "page": key, "ref": f"{key}#{c.claim_id}", **extra,
    }


_NOTE_HEADING_LINES = 2  # the title and a blank line come before a note's content


def _memory_markdown(mem: Any) -> str:
    about = f" · {mem.description}" if mem.description else ""
    return f"# {mem.key}\n\n{mem.content}\n\n_{mem.memory_type} note · origin {mem.origin}{about}_\n"


async def tool_read_lake(runtime: LakeRuntime, principal: Principal, *, id: str, lines: str | None = None) -> dict[str, Any]:
    """Read a claim, memory, change set, suggestion or entity page as markdown, whole or by line.

    ``id`` is an id, a page key or a reference from search or a link. Every answer says which lines it
    holds out of how many; a page also has its contents, so the next read can be exact.
    """
    ident = (id or "").strip()
    if not ident:
        raise ValidationError("id is required")
    ref = parse_ref(ident)
    span = parse_range(lines) if lines else None
    if lines and span is None:
        raise ValidationError('lines must look like "20-60"')
    item, text = await _open(runtime, decorated(runtime, principal), ref.id if ref else ident)

    context = 0
    if span is None and ref is not None:
        context = CONTEXT_LINES
        span = (ref.start, ref.end or ref.start) if ref.start else text.claims.get(ref.claim_id or "")
        if span is None and ref.claim_id and await runtime.store.get_claim(ref.claim_id, principal=decorated(runtime, principal)):  # a page shows only so many facts, so open this one by itself
            item, text = await _open(runtime, decorated(runtime, principal), ref.claim_id)
            ref, context = None, 0
        elif span is None:
            raise NotFoundError("Resource not found")
    if span is not None and span[1] < span[0]:
        raise ValidationError("The last line comes before the first")
    if span is not None and span[0] > len(text.lines):
        raise ValidationError(f"There are only {len(text.lines)} lines")
    sources = text.contents[-1] if text.claims and text.contents and text.contents[-1].title == SOURCES else None
    whole = (1, sources.start - 2 if sources else len(text.lines))
    item |= excerpt(text, *(span or whole), context=context)
    item["version"], item["use"] = text.version, INTERNAL_ONLY
    if text.claims:  # to quote these exact lines later, even after the page has changed
        item["ref"] = format_ref(item["id"], text.version, item["lines"]["start"], item["lines"]["end"])
    item["contents"] = [
        {"title": s.title, "lines": f"{s.start}-{s.end}", "count": s.count, "about": s.about} for s in text.contents
    ]
    notes = []
    if ref is not None and ref.version and ref.version != text.version:
        notes.append("This has changed since the reference was made, so the lines may have moved. Check the contents.")
    shown = item["lines"]
    if shown["end"] < min((span or whole)[1], shown["total"]):
        notes.append(f'Showing lines {shown["start"]}-{shown["end"]} of {shown["total"]}. Use the contents and `lines` to read the part you need.')
    elif sources and span is None:
        notes.append(f"Where each numbered statement comes from is on lines {sources.start}-{sources.end}.")
    if notes:
        item["note"] = " ".join(notes)
    if span is not None and text.claims:
        # Part of a page: only the links stated on the lines shown.
        for side in ("links", "backlinks"):
            item[side] = [link for link in item[side] if _on_lines(text, link.get("ref"), shown)]
    for side in ("links", "backlinks"):
        if len(item[side]) > _LINKS_SHOWN:
            item[f"{side}_total"] = len(item[side])
            item[side] = item[side][:_LINKS_SHOWN]
    return item


#: Links listed each way on a page. A system or bank can have hundreds; search finds the rest.
_LINKS_SHOWN = 20


def _on_lines(text: PageText, ref: str | None, shown: dict[str, int]) -> bool:
    where = text.claims.get(ref.rpartition("#")[2]) if ref else None
    return where is not None and where[0] <= shown["end"] and where[1] >= shown["start"]


def _count_read(runtime: LakeRuntime, principal: Principal, *, page: str | None = None, other: str | None = None) -> None:
    """Tell the usage counts what was opened (context_core.usage)."""
    usage = runtime.extra.get("usage")
    if usage is not None and page:
        usage.read(principal, page, "assistants")
    elif usage is not None and other:
        usage.opened(principal, other)


async def _open(runtime: LakeRuntime, principal: Principal, ident: str) -> tuple[dict[str, Any], PageText]:
    """The item and its full text; `tool_read_lake` cuts out the lines to return."""
    store = runtime.store
    versions = versions_of(runtime)
    if ident.startswith("cs-") and versions is not None:
        cs = versions.get(ident, principal)
        view = versions.view(cs, principal)
        lines = [f"# {cs.title}", "", f"Status: **{cs.status}** · source {cs.source} · by {cs.author_name or cs.author_id}", ""]
        if cs.reason:
            lines += [f"> {cs.reason}", ""]
        links: list[dict[str, str]] = []
        for it in view["items"]:
            after = it.get("after") or {}
            before = it.get("before") or {}
            text = after.get("object_value") or after.get("content") or before.get("object_value") or before.get("content") or ""
            lines.append(f"- {it['op']} {it['record_type']} {it.get('label') or ''}: {_snippet(text, 400)}")
            if after.get("subject_id"):
                links.append({"id": after["subject_id"], "title": it.get("label") or after["subject_id"]})
        blocked = asks_first() or curation.mcp_approval_blocked(cs)
        return {
            "kind": "change_set", "links": links, "backlinks": [],
            "provenance": {"rule_ids": cs.rule_ids, "approvers": cs.approvers, "can_approve": view["can_approve"],
                           "approve_via": "web" if blocked else "mcp_or_web"},
            "url": curation.web_url(cs.change_id), "web_url": curation.web_url(cs.change_id),
        }, plain_text("\n".join(lines))

    if ident.startswith("prop-"):
        proposal = await proposals.read_proposal(runtime, principal, ident)
        return {"kind": "proposal", "links": [], "backlinks": [], "url": proposal["review_url"], "web_url": proposal["review_url"],
                "provenance": {}, "proposal": proposal}, plain_text(proposals.as_markdown(proposal))

    if ident.lower() == GLOSSARY:
        return {"kind": "glossary", "links": [], "backlinks": [], "url": None, "provenance": {}}, await open_glossary(runtime, principal)

    if ident.startswith("topic:"):
        topic, text = await open_topic(runtime, principal, id_or_slug=ident)
        _count_read(runtime, principal, other=f"topic:{topic.slug}")
        return {"kind": "topic", "links": [], "backlinks": [], "url": _url("topic", topic.slug),
                "provenance": {}}, text

    if ident.startswith("sug-"):
        inbox_item = await curation.curation_of(runtime).get(ident)
        if inbox_item is not None and (
            (inbox_item["target_type"] == "user" and inbox_item["target_id"] == principal.user_id)
            or (inbox_item["target_type"] == "unit" and inbox_item["target_id"] in principal.steward_unit_ids)
        ) and await curation.readable(store, principal, inbox_item):
            md = f"# Suggestion ({inbox_item['kind']})\n\n{inbox_item.get('summary', '')}\n"
            return {"kind": "suggestion", "links": [], "backlinks": [], "url": curation.web_url(ident),
                    "provenance": {"reason_codes": inbox_item.get("reason_codes"), "source_refs": inbox_item.get("source_refs"),
                                   "next_call": inbox_item.get("next_call"), "status": inbox_item.get("status")}}, plain_text(md)
        raise NotFoundError("Resource not found")

    if runtime.policy.is_memory_allowed(principal):
        mem = await store.get_memory(ident, principal=principal)
        if mem is not None:
            return {
                "kind": "memory", "url": _url("memory", mem.memory_id),
                "links": [{"id": e, "title": e} for e in mem.linked_entity_ids], "backlinks": [],
                "provenance": {"origin": mem.origin, "external_key": mem.external_key, "updated_at": mem.updated_at.isoformat()},
            }, plain_text(_memory_markdown(mem))

    claim = await store.get_claim(ident, principal=principal)
    if claim is not None:
        clean = runtime.policy.sanitize_claim_for_principal(principal, claim) or claim
        subject = await store.get_entity(clean.subject_id, principal=principal)
        subj_key = subject.canonical_key if subject is not None else clean.subject_id
        _count_read(runtime, principal, page=subject.canonical_key if subject is not None else None)
        subj_title = subject.display_name if subject is not None else clean.subject_id
        tag = " [MANDATORY]" if clean.is_mandatory else ""
        md = (
            f"# {clean.predicate}{tag}\n\n{clean.object_value}\n\n"
            f"Subject: [[{subj_key}]] · layer {clean.scope_type}:{clean.scope_id} · {clean.channel} · {clean.epistemic_status}\n"
        )
        links = [{"id": subj_key, "title": subj_title, "ref": f"{subj_key}#{clean.claim_id}"}]
        if clean.object_entity_id:
            obj = await store.get_entity(clean.object_entity_id, principal=principal)
            if obj is not None:
                links.append({"id": obj.canonical_key, "title": obj.display_name})
        prov = clean.provenance.model_dump(mode="json")
        if prov.get("evidence_uri"):
            prov["evidence_uri"] = sanitize_uri_secrets(prov["evidence_uri"])
        out: dict[str, Any] = {"kind": "claim", "links": links, "backlinks": [], "provenance": prov,
                               "url": _url("claim", subj_key)}
        if versions is not None:
            try:
                hist = versions.history("claim", claim_slot_id(clean), principal)
                out["history"] = [
                    {k: v.get(k) for k in ("version_no", "op", "recorded_at", "change_id", "label")}
                    for v in hist.get("versions", [])[:20]
                ]
            except NotFoundError:
                pass
        return out, plain_text(md)

    opened = await open_page(runtime, principal, id_or_key=ident)
    if opened is None:
        guide = await open_guide(runtime, principal, item_id=ident)
        _count_read(runtime, principal, other=f"guide:{guide.item_id}")
        topics = [t for t in await store.list_topics(principal=principal) if t.slug in guide.topics]
        return {
            "kind": "guide", "links": [{"id": t.topic_id, "title": t.pref_label} for t in topics], "backlinks": [], "url": None,
            "provenance": {"source_path": guide.source_path, "recorded_at": guide.recorded_at.isoformat()},
        }, markdown_text(guide.body_markdown)
    page, text = opened
    _count_read(runtime, principal, page=page.canonical_key)
    links, back = await page_links(runtime, principal, page)
    return {
        "kind": "page", "id": page.canonical_key, "links": links, "backlinks": back, "url": _url("page", page.canonical_key),
        "provenance": {"citations": len(page.citations), "narrator": page.narrator},
    }, text


# ---------------------------------------------------------------------------
# remember / sync_memories
# ---------------------------------------------------------------------------


async def tool_remember(
    runtime: LakeRuntime,
    principal: Principal,
    *,
    key: str,
    content: str,
    memory_type: str = "note",
    description: str | None = None,
    delete: bool = False,
) -> dict[str, Any]:
    """Create, update or delete one of the caller's personal memories (user layer: no review)."""
    if delete:
        if not runtime.policy.is_memory_allowed(principal):
            raise ValidationError("Personal memory is disabled on this surface")
        for m in await runtime.store.list_memories(principal=principal):
            if m.key == key and m.scope_type == "user":
                deleted = await runtime.store.delete_memory(m.memory_id, principal=principal)
                return {"memory": m.model_dump(mode="json"), "deleted": bool(deleted)}
        raise NotFoundError("Memory not found")
    res = await tool_memory_upsert(
        runtime, principal, key=key, content=content, memory_type=memory_type, description=description or "",
    )
    out = {"memory": res["memory"], "deleted": False, "receipt_id": res["receipt_id"]}
    measures = find_moving_numbers(content)
    if measures:
        out["note"] = (
            f"Saved for you alone. It holds a figure that keeps changing ({', '.join(measures)}), so it cannot be shared. "
            "A note of where the figure comes from lasts longer."
        )
    return out


async def tool_sync_memories(
    runtime: LakeRuntime,
    principal: Principal,
    *,
    origin: str,
    items: list[dict[str, Any]],
    supersede_missing: bool = False,
) -> dict[str, Any]:
    if not runtime.policy.is_memory_allowed(principal):
        raise ValidationError("Personal memory is disabled on this surface")
    return await sync_memories(runtime.store, principal, origin, list(items or []), supersede_missing=supersede_missing)


# ---------------------------------------------------------------------------
# Curation: inbox, promote, propose_correction, flag, decide
# ---------------------------------------------------------------------------


async def tool_curation_inbox(runtime: LakeRuntime, principal: Principal, *, role: str = "mine", limit: int = 20) -> dict[str, Any]:
    return await curation.list_inbox(runtime, principal, role=role, limit=limit)


#: Items the curation tools file for the user are gathered in one proposal under this name.
CURATION = "ecl-curate"


def asks_first() -> bool:
    """Whether a change to a shared layer waits for the user's approval on the signed-in page (the default).

    ``ECL_ASSISTANT_CHANGES=direct`` sends it straight to the approval rules, as before ADR-017.
    """
    mode = (os.environ.get("ECL_ASSISTANT_CHANGES") or "confirm").strip().lower()
    if mode not in ("confirm", "direct"):
        raise ValidationError("ECL_ASSISTANT_CHANGES must be confirm or direct")
    return mode == "confirm"


async def _ask(runtime: LakeRuntime, principal: Principal, *items: dict[str, Any]) -> dict[str, Any]:
    """Put changes in front of the user. The result has the same shape as an attempted change."""
    check_items(runtime, items)
    try:
        res = await proposals.file_proposal(
            runtime, principal, title="Suggestions from your assistant", skill=CURATION, join=True,
            items=[proposals.ProposalItem(**i) for i in items],
        )
    except PydanticValidationError as exc:
        return {"outcome": "rejected", "reasons": sorted({f"{e['loc'][0]}: {e['msg']}" for e in exc.errors()})}
    except ValidationError as exc:
        return {"outcome": "rejected", "reasons": [exc.message]}
    states = {i["status"] for i in res["items"]}
    if states & {"ready", "already_waiting"}:
        return {"outcome": "waiting_for_you", "proposal_id": res["proposal_id"], "review_url": res["review_url"]}
    if states == {"unchanged"}:
        return {"outcome": "already_proposed"}
    return {"outcome": "rejected", "reasons": [r for i in res["items"] for r in i.get("reasons", [])]}


async def tool_promote(
    runtime: LakeRuntime,
    principal: Principal,
    *,
    source_id: str,
    target_unit: str,
    channel: str,
    statement: str,
    rationale: str,
    suggestion_id: str | None = None,
) -> dict[str, Any]:
    if asks_first():
        return await _ask(runtime, principal, {
            "key": f"promote:{source_id}", "kind": "promote", "to": target_unit, "text": statement, "based_on": source_id,
            "reason": rationale, "fields": {"channel": channel, **({"suggestion_id": suggestion_id} if suggestion_id else {})},
        })
    try:
        return await curation.promote_item(
            runtime, principal, source_id=source_id, target_unit=target_unit, channel=channel, statement=statement,
            rationale=rationale, suggestion_id=suggestion_id, source=SOURCE,
        )
    except ValidationError as exc:
        return {"outcome": "rejected", "reasons": [exc.message]}


async def tool_propose_correction(
    runtime: LakeRuntime,
    principal: Principal,
    *,
    claim_id: str,
    action: str,
    rationale: str,
    new_statement: str | None = None,
    target_unit: str | None = None,
    suggestion_id: str | None = None,
) -> dict[str, Any]:
    check_correction(runtime, action, target_unit)
    try:
        if asks_first():
            return await _ask_to_correct(
                runtime, principal, claim_id=claim_id, action=action, rationale=rationale, new_statement=new_statement,
                target_unit=target_unit, suggestion_id=suggestion_id,
            )
        return await curation.correct_item(
            runtime, principal, claim_id=claim_id, action=action, new_statement=new_statement, target_unit=target_unit,
            rationale=rationale, suggestion_id=suggestion_id, source=SOURCE,
        )
    except (ValidationError, NotFoundError) as exc:
        return {"outcome": "rejected", "reasons": [exc.message]}


async def _ask_to_correct(
    runtime: LakeRuntime, principal: Principal, *, claim_id: str, action: str, rationale: str,
    new_statement: str | None = None, target_unit: str | None = None, suggestion_id: str | None = None,
) -> dict[str, Any]:
    if action not in promotions.CORRECTION_ACTIONS:
        raise ValidationError(f"action must be one of {', '.join(promotions.CORRECTION_ACTIONS)}")
    claim = await runtime.store.get_claim(claim_id, principal=principal)
    if claim is None:
        raise NotFoundError("Claim not found")
    base = {
        "key": f"correct:{claim_id}", "claim_id": claim_id, "reason": rationale,
        "fields": {"suggestion_id": suggestion_id} if suggestion_id else {},
    }
    if action == "correct":
        return await _ask(runtime, principal, base | {"kind": "correct", "text": new_statement or ""})
    retire = base | {"kind": "retire"}
    if action == "retire":
        return await _ask(runtime, principal, retire)
    if action == "demote" and claim.scope_type != "team":
        refused = f"moving a {scope_label(claim.scope_type)} fact down a layer is done in the web app"
        return {"outcome": "rejected", "reasons": [refused], "web_url": _url("page", f"unit:{claim.scope_id}")}
    if action == "demote" and target_unit not in (None, "", "personal", "user"):
        raise ValidationError("A team claim can only be demoted to personal memory (leave target_unit empty)")
    keep = {"key": f"keep:{claim_id}", "kind": "note", "title": f"From {claim.scope_id}"[:120], "text": str(claim.object_value), "reason": rationale}
    return await _ask(runtime, principal, keep, retire)


async def _ask_about_suggestion(runtime: LakeRuntime, principal: Principal, id: str) -> dict[str, Any] | None:
    """Turn a suggestion that would change a shared layer into a proposal. None when it changes nothing shared."""
    suggestion = await curation.authorised_suggestion(runtime, principal, id)
    call = suggestion.get("next_call") or {}
    tool, args = call.get("tool"), dict(call.get("args") or {})
    why = args.get("rationale") or suggestion.get("summary") or "Curation suggestion"
    if suggestion["kind"] in ("conflict", "auto_merged") or tool not in ("promote", "propose_correction", "share_record"):
        return None
    if tool == "promote":
        return await tool_promote(
            runtime, principal, source_id=args["source_id"], target_unit=args["target_unit"], channel=args.get("channel", "fact"),
            statement=args.get("statement") or "", rationale=why, suggestion_id=id,
        )
    if tool == "propose_correction":
        return await _ask_to_correct(
            runtime, principal, claim_id=args["claim_id"], action=args["action"], rationale=why,
            new_statement=args.get("new_statement"), target_unit=args.get("target_unit"), suggestion_id=id,
        )
    return await _ask(runtime, principal, {
        "key": f"share:{args['based_on']}", "kind": args["kind"], "to": args["layer"], "based_on": args["based_on"], "reason": why,
    })


async def tool_propose(
    runtime: LakeRuntime, principal: Principal, *, title: str, items: list[proposals.ProposalItem], reason: str = "", skill: str = ""
) -> dict[str, Any]:
    check_items(runtime, (i.model_dump() for i in items))
    return await proposals.file_proposal(runtime, principal, title=title, items=items, reason=reason, skill=skill)


async def tool_find_data(runtime: LakeRuntime, principal: Principal, *, what: str) -> dict[str, Any]:
    """Where a figure lives, with links to open the source and the procedures that use it."""
    principal = decorated(runtime, principal)
    found = await record_service.find_data(runtime, principal, what)
    if (usage := runtime.extra.get("usage")) is not None:
        # The answer holds what the page says, so finding a source is also reading it
        usage.searched(principal, what, ((source["id"], True) for source in found["sources"]), "assistants")
        for source in found["sources"]:
            _count_read(runtime, principal, page=source["id"])
    for source in found["sources"]:
        source["url"] = _url("page", source["id"])
    if not found["sources"]:
        found["note"] = "No source on file. Ask the person where it lives, then propose it as a data_source, without the figure itself."
    return found


async def tool_domain_work(runtime: LakeRuntime, principal: Principal, *, about: str, limit: int = 10, offset: int = 0) -> dict[str, Any]:
    """What a team's or topic's pages need. A list of faults is not a reading of the pages, so the usage counts leave it out."""
    found = await domain_work(runtime, decorated(runtime, principal), about=about, limit=limit, offset=offset)
    for item in found["items"]:
        page = item["page"]
        if page["is"] != "fact":
            page["url"] = _url("page" if page["is"] == "page" else "memory", page["id"])
    return found


async def tool_flag(runtime: LakeRuntime, principal: Principal, *, subject: str, kind: str, description: str) -> dict[str, Any]:
    """A knowledge gap, stale or wrong item, or contradiction, as a quarantined team observation."""
    if kind not in ("gap", "stale", "wrong", "contradiction"):
        raise ValidationError("kind must be gap, stale, wrong or contradiction")
    reasons = content_reasons(description, subject)
    if reasons:
        return {"outcome": "rejected", "reasons": reasons}
    try:
        res = await tool_flag_knowledge_gap(runtime, principal, subject_key_or_topic=subject, kind=kind, description=description)
    except PendingApprovalError as exc:  # the whole firm would read it, or it may hold a moving figure: a steward reads it first
        out = {"outcome": "awaiting", "change_set_id": exc.change_set["change_id"], "kind": kind}
        if FIRM_UNIT_ID in decorated(runtime, principal).steward_unit_ids and "assistant-firm-wide" in exc.change_set["rule_ids"]:
            out["note"] = "Another firm steward has to approve this. If there is none, the user can add it in the web app."
        return out
    return {"id": res["claim"]["claim_id"], "kind": kind, "scope": f"{res['claim']['scope_type']}:{res['claim']['scope_id']}"}


async def tool_decide(
    runtime: LakeRuntime, principal: Principal, *, id: str, decision: str, note: str | None = None
) -> dict[str, Any]:
    """Decide a suggestion (approve=accept, dismiss, snooze) or a change set (approve, reject)."""
    principal = decorated(runtime, principal)
    if decision not in ("approve", "reject", "dismiss", "snooze"):
        raise ValidationError("decision must be approve, reject, dismiss or snooze")
    if id.startswith("sug-"):
        action = {"approve": "accept", "reject": "dismiss", "dismiss": "dismiss", "snooze": "snooze"}[decision]
        if action == "accept":
            # Accepting does what the suggestion says, so the switch of the tool it names counts too
            check_call(runtime, (await curation.authorised_suggestion(runtime, principal, id)).get("next_call") or {})
        if action == "accept" and asks_first() and (asked := await _ask_about_suggestion(runtime, principal, id)) is not None:
            return {"id": id, "status": "open", "result": asked}
        return await curation.act_on_suggestion(runtime, principal, id, action, source=SOURCE)
    versions = versions_of(runtime)
    if versions is None or not id.startswith("cs-"):
        raise NotFoundError("Unknown id: decide takes a suggestion id (sug-...) or a change set id (cs-...)")
    cs = versions.get(id, principal)
    if decision in ("dismiss", "snooze"):
        raise ValidationError("Change sets are approved or rejected")
    if decision == "approve":
        blocked = "approvals are made by a person, signed in to the web app" if asks_first() else curation.mcp_approval_blocked(cs)
        if not blocked and cs.author_id == principal.user_id:
            blocked = "confirming your own proposal is done in the web inbox"
        if blocked:
            return {"id": id, "status": cs.status, "refused": blocked, "web_url": curation.web_url(id)}
        cs = await versions.approve(id, principal, note or "")
    else:
        cs = await versions.reject(id, principal, note or "")
    return {"id": id, "status": cs.status}
