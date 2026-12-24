"""Letting hosted agents in, taking in what they find, and showing it to the stewards it is for (ADR-020).

``context_core.agents`` holds the two rules this rests on. Here is the rest: keys, the work list, findings, fixes and
reviews, limits on how much an agent may leave waiting, and a log of what each one did.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

from context_core import links, records
from context_core.agent_work import (
    FINDING_KINDS, JOBS, MAX_TEXT, WITH_DETAIL, Candidate, Holdings, Record, change_signals, consistency_job, gaps_job, pages_job,
    record_id, record_text,
)
from context_core.agents import FIX, REPORT, REVIEW, in_reach, own_unit
from context_core.compression import ensure_utc, format_utc, utc_now
from context_core.content_checks import _ADDRESS, content_reasons, hidden_reasons
from context_core.exceptions import AuthenticationError, AuthorizationError, ContextLakeError, NotFoundError, ValidationError
from context_core.models import Claim, Entity, Principal, WallSide
from context_core.moving_numbers import find_moving_numbers
from context_core.org import OrgDirectory
from context_core.policy import wall_allows
from context_core.ports import AgentPort
from context_core.record_service import names_a_person
from context_core.versioning import ChangeItem, ChangeItemInput, ChangeSet, claim_slot_id
from context_core.wiki import predicate_label

log = logging.getLogger(__name__)

KEY_DAYS, MOST_KEY_DAYS = 90, 365
LOG_DAYS = 180
#: How long after it started a run may still file things.
RUN_FOR = timedelta(hours=24)
#: A finding a steward dismissed comes back only once the page has changed and this long has passed.
DISMISSED_FOR = timedelta(days=30)
#: "Not looked at for a long time" is true again after this long, although nothing changed.
OLD_AGAIN = timedelta(days=180)
#: After this many answers of no in a row, an agent files nothing for a while.
DECLINES, REST = 5, timedelta(days=7)
MOST_CANDIDATES = 25
MAX_ITEMS = 10  # of one change, in a work list
CALLS_A_MINUTE = 120
_RUN_ID = re.compile(r"run-[0-9a-f]{16}")
_CHANGE_ID = re.compile(r"cs-[0-9a-f]{12,20}")
MAX_WORDS, MAX_EDIT, MAX_QUOTE, MOST_EVIDENCE = 400, 600, 300, 5


def _squash(text: str) -> str:
    return " ".join((text or "").split())


def _stamp(r: Record) -> str:
    """Changes when the page or fact does."""
    if isinstance(r, Claim):
        held: Any = [str(r.object_value), r.epistemic_status, r.acl.wall_side.value, sorted(r.acl.read_acl_groups)]
    else:
        held = [record_text(r), r.status, r.wall_side.value, sorted(r.read_acl_groups)]
    return hashlib.sha256(json.dumps(held).encode()).hexdigest()[:16]


def _lasting_id(r: Record) -> tuple[str, str]:
    """What stays the same when it is edited: a corrected fact gets a new id but keeps its place."""
    return ("entity", r.entity_id) if isinstance(r, Entity) else ("claim", claim_slot_id(r))


def _pointers(quoted: Iterable[tuple[Record, str]]) -> list[dict[str, str]]:
    kept = dict.fromkeys(_lasting_id(r) for r, _ in quoted)
    return [{"record_type": t, "record_id": i} for t, i in kept]


def _sides_open_to(steward: Principal) -> list[str]:
    return [s.value for s in WallSide if wall_allows(steward.wall_side, s)]


def _at(value: str | None) -> datetime | None:
    return ensure_utc(value) if value else None


class AgentService:
    """Everything a hosted agent can do, and what stewards see of it."""

    def __init__(self, runtime: Any, port: AgentPort | None, *, clock: Callable[[], datetime] = utc_now) -> None:
        self._runtime = runtime  # a LakeRuntime
        self._port = port
        self._clock = clock
        self._filing = asyncio.Lock()  # looking for an earlier one and adding a new one must not be interleaved
        self._log_cleared: str | None = None
        self._calls: Counter[str] = Counter()
        self._calls_in = 0

    @property
    def _store(self) -> Any:
        return self._runtime.store

    @property
    def _org(self) -> OrgDirectory | None:
        return self._runtime.extra.get("org")

    @property
    def _versions(self) -> Any:
        return self._runtime.extra["versions"]()

    @property
    def port(self) -> AgentPort:
        if self._port is None:
            raise ValidationError("This lake's database cannot keep hosted agents")
        return self._port

    # -- letting an agent in --------------------------------------------------------------------------

    async def _why_stopped(self, key: Mapping[str, Any]) -> str | None:
        """Why a key that is otherwise good no longer works. Whoever made it has to be able to make it today."""
        org = self._org
        agent = org.agent_principal(key["agent_id"], key["unit_id"]) if org is not None else None
        if org is None or agent is None:
            return "The organisation file no longer lists this agent here"
        if key["unit_id"] not in org.steward_units(key["created_email"]) or await self._store.is_principal_revoked(key["created_by"]):
            return "The person who made this key no longer looks after this unit"
        maker = org.resolve_login(key["created_email"])
        if not wall_allows(maker.wall_side if maker is not None else WallSide.public_side, agent.wall_side):
            return "The person who made this key may no longer see what this agent reads"
        return None

    async def resolve(self, headers: Mapping[str, str]) -> Principal:
        """The agent a key belongs to. Nothing else opens this door: no sign-in, and no person's own token."""
        sent = next((v for k, v in headers.items() if k.lower() == "authorization"), "")
        scheme, _, token = sent.partition(" ")
        token = token.strip()
        if scheme.lower() != "bearer" or not token.startswith("ecla_") or self._port is None:
            raise AuthenticationError("An agent key is required")
        key = await self._port.verify_agent_key(token)
        if key is None or self._org is None:
            raise AuthenticationError("This agent key is wrong, out of date or revoked")
        if (why := await self._why_stopped(key)) is not None:
            log.warning("Refused agent %s for %s: %s", key["agent_id"], key["unit_id"], why)
            raise AuthenticationError("This agent key no longer works. A steward can see why on the Agents screen")
        agent = self._org.agent_principal(key["agent_id"], key["unit_id"])
        assert agent is not None  # checked just above
        if await self._store.is_principal_revoked(agent.user_id):
            raise AuthenticationError("This agent has been revoked")
        used = _at(key["last_used_at"])
        if used is None or utc_now() - used > timedelta(minutes=1):
            await self._port.touch_agent_key(key["key_id"])
        return agent.model_copy(update={"agent_key_by": key["created_by"]})

    # -- log ------------------------------------------------------------------------------------------

    async def note(self, agent: Principal, action: str, target: str, outcome: str, run_id: str | None = None) -> None:
        """Stewards read the log, so it holds what the lake made up itself and nothing in an agent's own words."""
        run_id = run_id if _RUN_ID.fullmatch(run_id or "") else None
        await self.port.add_agent_log({
            "agent_id": agent.agent_id, "unit_id": own_unit(agent), "wall_side": agent.wall_side.value, "run_id": run_id,
            "action": action, "target": target, "outcome": outcome[:64],
        })

    async def logged(self, agent: Principal, action: str, target: str, run_id: str | None, work: Awaitable[dict[str, Any]]) -> dict[str, Any]:
        """Do something for an agent and note how it ended, also when it was refused."""
        try:
            self._spend_one_call(agent)
            target = await self._known_target(agent, target)
        except BaseException:
            work.close()  # type: ignore[attr-defined]  # it was never started
            raise
        try:
            out = await work
        except ContextLakeError as exc:
            # What it asked for may not be there, or may be hidden from it, so the log does not repeat it
            await self.note(agent, action, "" if isinstance(exc, NotFoundError) else target, f"refused: {exc.code}", run_id)
            raise
        await self.note(agent, action, target, str(out.get("outcome") or "ok"), run_id or out.get("run_id"))
        return out

    async def _known_target(self, agent: Principal, target: str) -> str:
        """The id of the page, fact, change or job that was meant, or nothing if there is none."""
        if target in JOBS or _CHANGE_ID.fullmatch(target):
            return target
        try:
            return record_id(await self._open(agent, target)) if target else ""
        except NotFoundError:
            return ""

    def _spend_one_call(self, agent: Principal) -> None:
        """A runaway agent is slowed down before it costs anything, a line in the log included."""
        minute = int(time.monotonic() // 60)
        if self._calls_in != minute:
            self._calls_in = minute
            self._calls.clear()
        self._calls[agent.user_id] += 1
        if self._calls[agent.user_id] > CALLS_A_MINUTE:
            raise ContextLakeError(f"More than {CALLS_A_MINUTE} calls in a minute. Wait a minute", code="too_many_calls", status_code=429)

    # -- shared checks --------------------------------------------------------------------------------

    def _spec(self, agent: Principal) -> Any:
        if agent.agent_id is None or self._org is None or agent.agent_id not in self._org.agents:
            raise AuthorizationError("Only a hosted agent can do this")
        return self._org.agents[agent.agent_id]

    def may(self, agent: Principal) -> frozenset[str]:
        return self._spec(agent).may

    def _allowed(self, agent: Principal, what: str) -> None:
        if what not in self._spec(agent).may:
            raise AuthorizationError(f"The organisation file does not let this agent {what}")

    async def check_run(self, agent: Principal, run_id: str) -> None:
        """Refuse a call that belongs to no run, so that the log shows what everything was for."""
        await self._job_of(agent, run_id)

    async def _job_of(self, agent: Principal, run_id: str) -> str:
        """The job a run was started for. The lake hands out run ids, so an agent cannot make one up."""
        rows = await self.port.list_agent_log([own_unit(agent)], wall_sides=[agent.wall_side.value], agent_id=agent.agent_id, run_id=run_id or "-", action="list_work", limit=1)
        started = _at(rows[0]["at"]) if rows and rows[0]["target"] in JOBS else None
        if started is None or utc_now() - started > RUN_FOR:
            raise ValidationError("Call list_work first and pass on its run_id")
        return str(rows[0]["target"])

    async def _open(self, reader: Principal, ident: str) -> Record:
        """A page or a current fact that the reader may see."""
        ident = (ident or "").strip().rpartition("#")[2] or (ident or "").strip()
        claim = await self._store.get_claim(ident, principal=reader)
        if claim is not None and claim.superseded_at is None and claim.scope_type in ("team", "bu", "firm"):
            return claim
        page = await self._store.get_entity(ident, principal=reader)
        if page is not None and page.status != "archived":
            return page
        raise NotFoundError("There is no such page or fact")

    def _mine(self, agent: Principal, r: Record) -> None:
        if not in_reach(agent, "claim" if isinstance(r, Claim) else "entity", r.model_dump(mode="json")):
            raise AuthorizationError("This agent only looks after what is read by exactly its own unit, on its own side")
        if isinstance(r, Claim) and r.epistemic_status not in ("approved_fact", "convention"):
            raise AuthorizationError("That is not an approved fact. Stewards deal with unverified ones and requests in their Inbox")

    async def _checked_evidence(self, agent: Principal, evidence: Iterable[Mapping[str, Any]] | None) -> list[tuple[Record, str]]:
        """Every quote has to be on the page it is said to come from."""
        given = list(evidence or [])
        if len(given) > MOST_EVIDENCE:
            raise ValidationError(f"Give at most {MOST_EVIDENCE} pieces of evidence")
        out = []
        for e in given:
            quote = _squash(str(e.get("quote") or ""))
            if not 2 <= len(quote) <= MAX_QUOTE:
                raise ValidationError(f"Each piece of evidence needs a quote of 2 to {MAX_QUOTE} characters")
            r = await self._open(agent, str(e.get("id") or ""))
            if quote not in _squash(record_text(r)):
                raise ValidationError(f"That quote is not in {record_id(r)}")
            out.append((r, quote))
        return out

    def _checked_words(self, words: str, sources: Iterable[str], what: str, most: int = MAX_WORDS) -> str:
        """Text an agent wrote for people to read. A page could have told it what to write."""
        words = words.strip()
        if not words or len(words) > most:
            raise ValidationError(f"The {what} must be 1 to {most} characters")
        if reasons := [*content_reasons(words), *hidden_reasons(words)]:
            raise ValidationError(f"The {what} was refused: " + "; ".join(reasons))
        if names_a_person(self._org, [words]):
            raise ValidationError(f"The {what} names a person. Name the team or role")
        if figures := find_moving_numbers(words):
            raise ValidationError(f"The {what} repeats a figure that keeps changing ({', '.join(figures)})")
        known = "\n".join(sources)
        if any(m.group() not in known for m in _ADDRESS.finditer(words)):
            raise ValidationError(f"The {what} holds a web address that is not on the pages it is about")
        return words

    # -- limits ---------------------------------------------------------------------------------------

    def _changes_by(self, agent: Principal, statuses: list[str]) -> list[ChangeSet]:
        return self._versions.list_visible(agent, statuses=statuses, limit=200, mine=True)

    async def _open_items(self, agent: Principal) -> int:
        found = await self.port.list_findings([own_unit(agent)], agent_id=agent.agent_id, wall_sides=[agent.wall_side.value])
        return len(found) + len(self._changes_by(agent, ["proposed"]))

    async def resting_until(self, agent: Principal) -> datetime | None:
        """Until when an agent whose last few were all declined files nothing. Worked out from the decisions themselves."""
        decided: list[tuple[datetime, bool]] = []
        for f in await self.port.list_findings([own_unit(agent)], agent_id=agent.agent_id, wall_sides=[agent.wall_side.value], statuses=("done", "dismissed")):
            if (at := _at(f["decided_at"])) is not None:
                decided.append((at, f["status"] == "dismissed"))
        for cs in self._changes_by(agent, ["merged", "rejected"]):
            if not _withdrawn(cs) and (at := _at(cs.decided_at)) is not None:
                decided.append((at, cs.status == "rejected"))
        last = sorted(decided, reverse=True)[:DECLINES]
        if len(last) < DECLINES or not all(declined for _, declined in last):
            return None
        until = last[0][0] + REST
        return until if until > self._clock() else None

    async def _held_back(self, agent: Principal) -> dict[str, Any] | None:
        if (until := await self.resting_until(agent)) is not None:
            return {"outcome": "resting", "until": format_utc(until)}
        if await self._open_items(agent) >= self._spec(agent).open_limit:
            return {"outcome": "full", "open_limit": self._spec(agent).open_limit}
        return None

    # -- findings -------------------------------------------------------------------------------------

    @staticmethod
    def _finding_id(agent: Principal, kind: str, found: Iterable[Record], detail: str) -> str:
        """The same finding always has the same id, whichever agent made it. It holds the side, so that one side's
        findings can never tell the other anything."""
        about = sorted("/".join(_lasting_id(r)) for r in found)
        parts = json.dumps([agent.wall_side.value, own_unit(agent), kind, about, detail.casefold()])
        return "find-" + hashlib.sha256(parts.encode()).hexdigest()[:20]

    def _settled(self, row: Mapping[str, Any] | None, found: Iterable[Record]) -> str | None:
        """Why a finding should not be filed again, or None."""
        if row is None:
            return None
        if row["status"] == "open":
            return "already_open"
        ago = self._clock() - (_at(row["decided_at"]) or self._clock())
        if row["kind"] == "old":
            return None if ago > OLD_AGAIN else "already_decided"
        same = {e["record"]: e["stamp"] for e in row["body"]["records"]} == {"/".join(_lasting_id(r)): _stamp(r) for r in found}
        if same or (row["status"] == "dismissed" and ago <= DISMISSED_FOR):
            return "already_decided"
        return None

    async def report(
        self, agent: Principal, *, run_id: str, kind: str, subject: str, related: list[str] | None = None, detail: str = "", summary: str,
        evidence: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """File something for the unit's stewards to look at. It changes nothing."""
        self._allowed(agent, REPORT)
        job = await self._job_of(agent, run_id)
        if kind not in JOBS[job]:
            raise ValidationError(f"In this job a finding is one of: {', '.join(sorted(JOBS[job])) or 'none, use review_change'}")
        first = await self._open(agent, subject)
        self._mine(agent, first)
        if len(related or []) > MOST_EVIDENCE:
            raise ValidationError(f"Name at most {MOST_EVIDENCE} related pages or facts")
        found = {record_id(r): r for r in [first, *[await self._open(agent, i) for i in related or []]]}
        quoted = await self._checked_evidence(agent, evidence)
        if not quoted or any(record_id(r) not in found for r, _ in quoted):
            raise ValidationError("Quote at least one of the pages or facts this is about, and nothing else")
        detail = _squash(detail)[:80] if kind in WITH_DETAIL else ""
        if kind in WITH_DETAIL and (not detail or detail not in _squash(record_text(first))):
            raise ValidationError("detail must be the name or term as it stands on the page")
        summary = self._checked_words(summary, [record_text(r) for r in found.values()], "summary")
        fid = self._finding_id(agent, kind, found.values(), detail)
        async with self._filing:
            if (settled := self._settled(await self.port.get_finding(fid), found.values())) is not None:
                return {"outcome": settled, "finding_id": fid}
            if (held := await self._held_back(agent)) is not None:
                return held
            await self.port.save_finding({
                "finding_id": fid, "agent_id": agent.agent_id, "unit_id": own_unit(agent), "wall_side": agent.wall_side.value,
                "kind": kind, "status": "open", "created_at": format_utc(self._clock()), "decided_at": None, "decided_by": None,
                "body": {
                    "subject": record_id(first), "detail": detail, "summary": summary, "run_id": run_id,
                    "records": [{"id": i, "record": "/".join(_lasting_id(r)), "stamp": _stamp(r)} for i, r in found.items()],
                    # A figure or anything sensitive stays on its page: the finding only points at it
                    "evidence": [
                        {"id": record_id(r), "quote": "" if content_reasons(q) or find_moving_numbers(q) else q} for r, q in quoted
                    ],
                },
            })
        return {"outcome": "filed", "finding_id": fid}

    # -- fixes ----------------------------------------------------------------------------------------

    def _in_the_way(self, agent: Principal, r: Record) -> str | None:
        """Why this page or fact should not get another proposed change now."""
        record_type, rid = _lasting_id(r)
        latest = self._versions.ledger.latest_version(record_type, rid)
        for cs in self._versions.ledger.change_sets_for_record(record_type, rid):
            if not self._versions.can_view_change_set(agent, cs):
                continue
            if cs.status == "proposed":
                return "already_open"
            base = next((i.base_version for i in cs.items if i.record_id == rid), None)
            if cs.by_agent and cs.status == "rejected" and not _withdrawn(cs) and latest is not None and base == latest.version_no:
                return "already_decided"
        return None

    async def propose_fix(
        self, agent: Principal, *, run_id: str, target: str, action: str, new_text: str = "", find: str = "", replace: str = "", reason: str,
        evidence: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Propose better words for a fact or a page, or that a fact be retired. A steward decides."""
        self._allowed(agent, FIX)
        if await self._job_of(agent, run_id) == "proposals":
            raise ValidationError("A run that checks proposals only reviews them")
        r = await self._open(agent, target)
        self._mine(agent, r)
        quoted = await self._checked_evidence(agent, evidence)
        if not quoted:
            raise ValidationError("Give at least one piece of evidence")
        sources = [record_text(r), *(record_text(e) for e, _ in quoted)]
        reason = self._checked_words(reason, sources, "reason")
        if isinstance(r, Claim):
            label, item = predicate_label(r.predicate), self._fact_change(r, action, new_text, sources, reason)
        else:
            label, item = r.display_name, self._page_change(r, action, find, replace, sources)
        verb = {"correct": "Correct", "retire": "Retire", "edit": "Edit"}[action]
        async with self._filing:
            if (outcome := self._in_the_way(agent, r)) is not None:
                return {"outcome": outcome}
            if (held := await self._held_back(agent)) is not None:
                return held
            cs = await self._versions.propose(
                title=f"{verb}: {label}"[:200], reason=reason, items=[item], principal=agent, run_id=run_id,
                agent_evidence=_pointers(quoted),
            )
        return {"outcome": "waiting_for_a_steward", "change_id": cs.change_id, "url": links.inbox_url(cs.change_id)}

    def _fact_change(self, c: Claim, action: str, new_text: str, sources: list[str], reason: str) -> ChangeItemInput:
        if c.channel != "fact" or c.is_mandatory:
            raise AuthorizationError("Agents cannot change directives or mandatory rules. Report it instead")
        if action == "retire":
            return ChangeItemInput(record_type="claim", op="claim_update", payload={"claim_id": c.claim_id, "epistemic_status": "revoked", "rationale": reason})
        if action != "correct":
            raise ValidationError("For a fact, action is correct or retire")
        text = self._checked_words(new_text, sources, "new text", MAX_EDIT)
        if _squash(text) == _squash(str(c.object_value)):
            raise ValidationError("The new text is the same as the old")
        return ChangeItemInput(record_type="claim", op="claim_update", payload={"claim_id": c.claim_id, "object_value": text, "rationale": reason})

    def _page_change(self, e: Entity, action: str, find: str, replace: str, sources: list[str]) -> ChangeItemInput:
        if action != "edit":
            raise ValidationError("For a page, action is edit")
        if not find.strip() or len(find) > MAX_EDIT or e.description.count(find) != 1:
            raise ValidationError(f"find must be words that stand exactly once in the page's text, up to {MAX_EDIT} characters")
        if replace.strip():
            self._checked_words(replace, sources, "replacement", MAX_EDIT)
        after = e.description.replace(find, replace)
        if after == e.description or not after.strip():
            raise ValidationError("The edit must change the text and leave some")
        if set(hidden_reasons(after)) - set(hidden_reasons(e.description)):  # pieces can be harmless and the whole not
            raise ValidationError("The replacement was refused: the page would hold something its readers could not see")
        latest = self._versions.ledger.latest_version("entity", e.entity_id)
        if latest is None:
            raise ValidationError("This page has no history yet, so an edit to it could not be undone. Report it instead")
        return ChangeItemInput(record_type="entity", op="upsert", record_id=e.entity_id, base_version=latest.version_no, payload={"description": after})

    # -- reviews --------------------------------------------------------------------------------------

    async def review_change(
        self, agent: Principal, *, run_id: str, change_id: str, verdict: str, note: str, evidence: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        """Leave an opinion on a waiting change for the steward who decides. It is not an approval."""
        self._allowed(agent, REVIEW)
        if await self._job_of(agent, run_id) != "proposals":
            raise ValidationError("Only a run of the proposals job reviews changes")
        if verdict not in ("concerns", "no_concerns_found"):
            raise ValidationError("verdict is concerns or no_concerns_found")
        cs = self._versions.get(change_id, agent)
        if not self._versions.reviewable_by(agent, cs):
            raise NotFoundError(f"Change set not found: {change_id}")
        if verdict == "no_concerns_found" and (unseen := _shown_change(cs)[1]):
            raise ValidationError(f"You were not shown all of this change ({'; '.join(unseen)}), so you cannot say that you found nothing. Leave it, or say what concerns you")
        quoted = await self._checked_evidence(agent, evidence)
        # The quotes were only checked. What is kept points at the records, and whoever opens the note sees those they may
        note = self._checked_words(note, [*_change_texts(cs), *(record_text(r) for r, _ in quoted)], "note")
        done = self._versions.review_by_agent(change_id, agent, verdict=verdict, note=note, evidence=_pointers(quoted), run_id=run_id)
        return {"outcome": "noted" if done is not None else "already_reviewed", "change_id": change_id}

    # -- the work list --------------------------------------------------------------------------------

    async def list_work(self, agent: Principal, *, job: str, limit: int = 10) -> dict[str, Any]:
        """Start a run: tidy up what is out of date, then say what there is to look at. Settled things are left out."""
        if job not in JOBS:
            raise ValidationError(f"job is one of: {', '.join(JOBS)}")
        self._allowed(agent, REVIEW if job == "proposals" else REPORT)
        spec = self._spec(agent)
        await self._clear_old_log()
        run = {"run_id": f"run-{uuid.uuid4().hex[:16]}", "job": job, "unit": own_unit(agent), "side": agent.wall_side.value, "may": sorted(spec.may)}
        async with self._filing:
            await self._tidy(agent)
            if job != "proposals" and (held := await self._held_back(agent)) is not None:
                return run | held | {"candidates": []}
            room = MOST_CANDIDATES if job == "proposals" else spec.open_limit - await self._open_items(agent)
        limit = max(1, min(int(limit), MOST_CANDIDATES, room))
        now = self._clock()
        holds = await Holdings.load(self._store, agent, now)
        if job == "proposals":
            found = self._waiting_changes(agent, holds, limit)
        else:
            found = [self._shown(agent, c) for c in await self._candidates(agent, job, holds, now, limit)]
        return run | {"outcome": f"{len(found)} to look at", "candidates": found}

    async def _tidy(self, agent: Principal) -> None:
        """Close findings about pages that have changed since, whichever agent made them, and take back its own changes to
        an older version."""
        for f in await self.port.list_findings([own_unit(agent)], wall_sides=[agent.wall_side.value]):
            if await self._unchanged(agent, f) is None:
                await self.port.decide_finding(f["finding_id"], status="closed", body=_bare(f["body"]), decided_by=agent.user_id)
        ledger = self._versions.ledger
        for cs in self._changes_by(agent, ["proposed"]):
            latest = [(i, ledger.latest_version(i.record_type, i.record_id)) for i in cs.items]
            if any(v is None or v.version_no != i.base_version for i, v in latest):
                await self._versions.reject(cs.change_id, agent, "")

    async def _unchanged(self, reader: Principal, finding: Mapping[str, Any]) -> list[Record] | None:
        """The pages and facts a finding is about, or None if one has changed, gone, or is not for this reader."""
        out = []
        for e in finding["body"]["records"]:
            try:
                r = await self._open(reader, e["id"])
            except NotFoundError:
                return None
            if _stamp(r) != e["stamp"]:
                return None
            out.append(r)
        return out

    async def _candidates(self, agent: Principal, job: str, holds: Holdings, now: datetime, limit: int) -> list[Candidate]:
        if job == "pages":
            usage = self._runtime.extra.get("usage")
            reads = await usage.reads_of_pages(own_unit(agent), agent.wall_side.value) if usage is not None else Counter()
            found = pages_job(holds, reads, now)
        elif job == "consistency":
            found = consistency_job(holds, await self._in_the_inbox(agent))
        else:
            found = gaps_job(holds, await self._store.list_topics(principal=agent), self._org)
        out: list[Candidate] = []
        for c in found:
            both = [c.subject, *c.related]
            fid = self._finding_id(agent, c.kind, both, c.detail)
            if self._settled(await self.port.get_finding(fid), both) is None and self._in_the_way(agent, c.subject) is None:
                out.append(c)
                if len(out) >= limit:
                    break
        return out

    async def _in_the_inbox(self, agent: Principal) -> set[frozenset[str]]:
        """Pairs the lake has already pointed out to stewards by itself."""
        curation = self._runtime.extra["curation"]()
        rows = await curation.list_for_targets(
            [("unit", own_unit(agent))], kinds=("conflict", "shadowed"), statuses=("open", "snoozed", "dismissed", "accepted"), limit=1000
        )
        return {frozenset(str(ref["id"]) for ref in s.get("source_refs") or []) for s in rows}

    def _shown(self, agent: Principal, c: Candidate) -> dict[str, Any]:
        def about(r: Record) -> dict[str, Any]:
            text = record_text(r)
            return {
                "id": record_id(r), "is": "page" if isinstance(r, Entity) else "fact",
                "can_fix": in_reach(agent, "entity" if isinstance(r, Entity) else "claim", r.model_dump(mode="json"))
                and (isinstance(r, Entity) or (r.channel == "fact" and not r.is_mandatory)),
                "text": text[:MAX_TEXT], "cut": len(text) > MAX_TEXT,
                # Only the page's own text can be edited; what sits in its fields cannot
                **({"editable_text": r.description[:MAX_TEXT]} if isinstance(r, Entity) else {}),
            }
        return {
            "kind": c.kind, "means": FINDING_KINDS[c.kind], "subject": about(c.subject), "related": [about(r) for r in c.related],
            "detail": c.detail, "summary": c.summary,
            "evidence": [{"id": record_id(r), "quote": _squash(q)[:MAX_QUOTE]} for r, q in c.evidence if len(_squash(q)) >= 2],
        }

    def _waiting_changes(self, agent: Principal, holds: Holdings, limit: int) -> list[dict[str, Any]]:
        out = []
        for cs in reversed(self._versions.list_visible(agent, statuses=["proposed"], limit=200)):  # longest waiting first
            if not self._versions.reviewable_by(agent, cs) or any(r.agent_id == agent.agent_id for r in cs.agent_reviews):
                continue
            items, unseen = _shown_change(cs)
            out.append({
                "kind": "change", "change_id": cs.change_id, "title": cs.title, "reason": cs.reason, "notes": cs.notes,
                "items": items, "not_shown": unseen, "signals": change_signals(holds, cs.items),
            })
            if len(out) >= limit:
                break
        return out

    async def _clear_old_log(self) -> None:
        day = utc_now().date().isoformat()
        if self._log_cleared != day:
            await self.port.clear_agent_log(str(format_utc(utc_now() - timedelta(days=LOG_DAYS))))
            self._log_cleared = day

    # -- what stewards see and do ---------------------------------------------------------------------

    @staticmethod
    def _units_of(steward: Principal) -> list[str]:
        if steward.agent_id is not None or steward.viewer_only or steward.revoked or not steward.steward_unit_ids:
            raise AuthorizationError("Only stewards look after agents")
        return sorted(steward.steward_unit_ids)

    async def findings(self, steward: Principal, *, limit: int = 100) -> list[dict[str, Any]]:
        """What agents found in the units this person looks after, on the sides they may see and about pages they can open."""
        if not steward.steward_unit_ids or self._port is None or self._org is None:
            return []
        out = []
        for f in await self._port.list_findings(self._units_of(steward), wall_sides=_sides_open_to(steward)):
            view = await self._finding_view(steward, f)
            if view is not None:
                out.append(view)
                if len(out) >= limit:
                    break
        return out

    async def _finding_view(self, steward: Principal, f: Mapping[str, Any]) -> dict[str, Any] | None:
        """None when any page it is about is closed to this steward. Once a page has changed, the words are left out:
        they could repeat something that was taken off it."""
        body, about = f["body"], []
        for e in body["records"]:
            try:
                r = await self._open(steward, e["id"])
            except NotFoundError:
                return None
            page = r if isinstance(r, Entity) else await self._store.get_entity(r.subject_id, principal=steward)
            title = r.display_name if isinstance(r, Entity) else f"{page.display_name if page else ''} · {predicate_label(r.predicate)}".strip(" ·")
            about.append({"id": e["id"], "title": title, "page": page.canonical_key if page else None, "changed": _stamp(r) != e["stamp"]})
        changed = any(a["changed"] for a in about)
        org = self._org
        return {
            "id": f["finding_id"], "kind": f["kind"], "title": FINDING_KINDS.get(f["kind"], f["kind"]), "unit_id": f["unit_id"],
            "unit_name": org.units[f["unit_id"]].name if org and f["unit_id"] in org.units else f["unit_id"],
            "agent_name": org.agents[f["agent_id"]].name if org and f["agent_id"] in org.agents else f["agent_id"],
            "wall_side": f["wall_side"], "created_at": f["created_at"], "about": about, "changed": changed,
            "summary": "" if changed else body["summary"], "evidence": [] if changed else [q for q in body["evidence"] if q["quote"]],
        }

    async def decide_finding(self, steward: Principal, finding_id: str, action: str) -> dict[str, Any]:
        """Handled, or not worth doing. Either way its words are let go and only the fact that it was decided is kept."""
        status = {"done": "done", "dismiss": "dismissed"}.get(action)
        if status is None:
            raise ValidationError("action is done or dismiss")
        f = await self.port.get_finding(finding_id)
        if (
            f is None or f["unit_id"] not in self._units_of(steward) or not wall_allows(steward.wall_side, f["wall_side"])
        ):
            raise NotFoundError("Finding not found")
        if f["status"] != "open":
            raise ValidationError("Someone has already dealt with this")
        if await self._finding_view(steward, f) is None:
            raise NotFoundError("Finding not found")
        if not await self.port.decide_finding(finding_id, status=status, body=_bare(f["body"]), decided_by=steward.user_id):
            raise ValidationError("Someone has already dealt with this")
        return {"id": finding_id, "status": status}

    async def overview(self, steward: Principal) -> dict[str, Any]:
        """The agents that may work for this person's units, their keys, and when each last ran."""
        units, org = self._units_of(steward), self._org
        if org is None or self._port is None:
            return {"agents": [], "file_lists_agents": False}
        keys = await self._port.list_agent_keys(units)
        rows = []
        for spec in org.agents.values():
            if not wall_allows(steward.wall_side, spec.wall_side):
                continue
            for unit in (u for u in units if u in spec.units):
                agent = org.agent_principal(spec.id, unit)
                assert agent is not None
                last = await self._port.list_agent_log([unit], wall_sides=[spec.wall_side.value], agent_id=spec.id, action="list_work", limit=1)
                resting = await self.resting_until(agent)
                rows.append({
                    "agent_id": spec.id, "name": spec.name, "unit_id": unit, "unit_name": org.units[unit].name,
                    "wall_side": spec.wall_side.value, "may": [m for m in (REPORT, FIX, REVIEW) if m in spec.may], "open_limit": spec.open_limit,
                    "open_items": await self._open_items(agent), "last_run": last[0]["at"] if last else None,
                    "resting_until": format_utc(resting) if resting else None,
                    "keys": [await self._key_view(k) for k in keys if (k["agent_id"], k["unit_id"]) == (spec.id, unit)],
                })
        return {"agents": rows, "file_lists_agents": bool(org.agents)}

    async def _key_view(self, key: Mapping[str, Any]) -> dict[str, Any]:
        expires, why = _at(key["expires_at"]), None
        if key["revoked_at"]:
            status = "revoked"
        elif expires is None or expires <= utc_now():
            status = "expired"
        else:
            why = await self._why_stopped(key)
            status = "stopped" if why else "active"
        return {k: key[k] for k in ("key_id", "created_by", "created_at", "expires_at", "last_used_at", "revoked_at")} | {"status": status, "why": why}

    async def create_keys(self, steward: Principal, *, unit_id: str, agent_id: str | None = None, days: int = KEY_DAYS) -> list[dict[str, Any]]:
        """A key for one agent in one unit, or for each agent that may work there. The keys are shown once."""
        org = self._org
        if unit_id not in self._units_of(steward) or org is None:
            raise AuthorizationError("Only a steward of this unit can let an agent in")
        if not 1 <= days <= MOST_KEY_DAYS:
            raise ValidationError(f"A key lasts 1 to {MOST_KEY_DAYS} days")
        allowed = [
            s for s in org.agents.values()
            if unit_id in s.units and wall_allows(steward.wall_side, s.wall_side) and agent_id in (None, s.id)
        ]
        if not allowed:
            raise NotFoundError("The organisation file lists no such agent for this unit")
        maker = {"created_by": steward.user_id, "created_email": (steward.email or steward.user_id).lower()}
        out = []
        for spec in allowed:
            row, key = await self.port.add_agent_key(
                agent_id=spec.id, unit_id=unit_id, expires_at=str(format_utc(utc_now() + timedelta(days=days))), **maker
            )
            log.info("Agent key %s for %s in %s made by %s", row["key_id"], spec.id, unit_id, steward.user_id)
            out.append({"agent_id": spec.id, "name": spec.name, "unit_id": unit_id, "wall_side": spec.wall_side.value, "key_id": row["key_id"], "expires_at": row["expires_at"], "key": key})
        return out

    async def revoke_key(self, steward: Principal, key_id: str) -> None:
        """Any steward of the unit can stop an agent, whoever let it in and whichever side it works on."""
        rows = await self.port.list_agent_keys(self._units_of(steward))
        if key_id not in {r["key_id"] for r in rows} or not await self.port.revoke_agent_key(key_id, revoked_by=steward.user_id):
            raise NotFoundError("Key not found")
        log.info("Agent key %s revoked by %s", key_id, steward.user_id)

    async def activity(self, steward: Principal, *, limit: int = 100) -> list[dict[str, Any]]:
        """The log for this person's units. The name of a page they cannot open is left out."""
        out, seen = [], {}
        for row in await self.port.list_agent_log(self._units_of(steward), wall_sides=_sides_open_to(steward), limit=limit):
            target = row["target"]
            if target and target not in JOBS:
                if target not in seen:
                    seen[target] = await self._can_open(steward, target)
                target = target if seen[target] else ""
            out.append({k: row[k] for k in ("at", "agent_id", "unit_id", "run_id", "action", "outcome")} | {"target": target})
        return out

    async def _can_open(self, steward: Principal, target: str) -> bool:
        try:
            if target.startswith("cs-"):
                self._versions.get(target, steward)
            else:
                await self._open(steward, target)
        except NotFoundError:
            return False
        return True


def _withdrawn(cs: ChangeSet) -> bool:
    return bool(cs.approvals) and cs.approvals[-1].approver_id == cs.author_id


def _bare(body: Mapping[str, Any]) -> dict[str, Any]:
    """What is kept of a finding once it is decided: which records, as they were."""
    return {"subject": body["subject"], "records": body["records"], "run_id": body.get("run_id")}


def _words(record_type: str, payload: Mapping[str, Any] | None) -> str:
    if not payload:
        return ""
    if record_type == "claim":
        return "" if payload.get("epistemic_status") == "revoked" else str(payload.get("object_value") or "")
    held = (payload.get("attributes") or {}).get("record")
    return "\n".join([str(payload.get("display_name") or ""), str(payload.get("description") or ""), *records.texts(held or {})])


#: What differs between two versions without anyone having changed it, or is shown as text.
_NOT_A_CHANGE = {
    "created_at", "updated_at", "recorded_at", "created_by", "superseded_at", "superseded_by", "claim_id", "provenance", "evidence_redacted",
    "evidence_redaction_label", "evidence_request_group", "display_name", "description", "object_value", "attributes",
}
#: What every new record has, and the lake itself settles or the reach of an agent already limits.
_SET_WHEN_NEW = {
    "entity_id", "entity_type", "canonical_key", "subject_id", "predicate", "context_purpose", "scope_type", "scope_id", "kind", "acl", "facets",
    "valid_from", "owner_group", "wall_side", "read_acl_groups", "write_acl_groups",
}
_USUAL = {"channel": "fact", "epistemic_status": "approved_fact", "status": "active"}


def _changed_unseen(item: ChangeItem) -> list[str]:
    """The names of what an item changes besides the text an agent is shown."""
    before, after = item.before or {}, item.after or {}
    skip = _NOT_A_CHANGE | (_SET_WHEN_NEW if item.before is None else set())
    was = before if item.before is not None else _USUAL
    out = [k for k in {**before, **after} if k not in skip and (was.get(k) or None) != (after.get(k) or None)]
    if item.record_type == "claim" and after.get("epistemic_status") == "revoked":
        out = [k for k in out if k not in ("epistemic_status", "valid_to")]  # shown as an empty text
    old, new = before.get("attributes") or {}, after.get("attributes") or {}
    return sorted({*out, *(k for k in {**old, **new} if k != "record" and (old.get(k) or None) != (new.get(k) or None))})


def _shown_change(cs: ChangeSet) -> tuple[list[dict[str, Any]], list[str]]:
    """What an agent is shown of a change, and what is missing from that. Only names of what is missing, not the values:
    a topic, for example, can be one that the agent may not know about."""
    items: list[dict[str, Any]] = []
    unseen: list[str] = []
    for n, i in enumerate(cs.items[:MAX_ITEMS], 1):
        before, after = _words(i.record_type, i.before), _words(i.record_type, i.after)
        cut = max(len(before), len(after)) > MAX_TEXT
        items.append({
            "is": "page" if i.record_type == "entity" else "fact", "new": i.before is None,
            "before": before[:MAX_TEXT], "after": after[:MAX_TEXT], "cut": cut,
        })
        if cut:
            unseen.append(f"item {n}: the text after {MAX_TEXT} characters")
        if fields := _changed_unseen(i):
            unseen.append(f"item {n}: it also changes {', '.join(fields)[:200]}")
    if (more := len(cs.items) - MAX_ITEMS) > 0:
        unseen.append(f"{more} more item{'s' if more > 1 else ''}")
    return items, unseen


def _change_texts(cs: ChangeSet) -> list[str]:
    return [cs.title, cs.reason, *(_words(i.record_type, side) for i in cs.items for side in (i.before, i.after))]


