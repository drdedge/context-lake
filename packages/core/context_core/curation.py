"""Agent-driven curation: deterministic detectors that suggest what should move between layers.

Detectors read every personal memory and every current team, BU and firm claim server-side and
produce *suggestions* (derived rows, regenerated idempotently by fingerprint; dismissals persist):

- ``promote_corroborated``: at least two teammates (same team, same wall side, team of three or
  more) hold a similar note. The owner sees only the count, never their text or names; stewards
  never see corroboration detail.
- ``promote_feedback``: a feedback, project or reference note that reads as a durable fact or
  convention (never ``memory_type`` user).
- ``already_covered``: a note repeats a claim already in one of the owner's upper layers.
- ``roll_up``: the same statement is a claim in two or more teams of one BU (to each team's stewards).
- ``share_procedure``: at least two teammates keep a similar procedure (same team, side and size rules, counts only).
- ``roll_up_procedure``: sister units each have a similar shared procedure (to each unit's stewards).
- ``demote``: a layer claim that reads as personal, or that names a single child unit.
- ``conflict``: a narrower claim that seems to contradict a wider one that applies to it.
- ``origin_retracted``: a promoted claim whose origin note was deleted or changed, or whose origin
  claim was corrected.
- ``shadowed``: a narrower claim with exactly the text of a wider claim that already applies.

Nothing flagged by the secret scan or the sensitive-topic check is ever suggested for promotion,
and nothing private-side is suggested for a public-side layer.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Sequence

from context_core import links, promotions, record_service, records
from context_core.content_checks import find_secrets, find_sensitive
from context_core.curation_kinds import DERIVED_KINDS, NOTIFICATION_KIND
from context_core.exceptions import NotFoundError, ValidationError
from context_core.layer_service import _store_of, decorated, org_of, versions_of
from context_core.versioning import planning
from context_core.models import Claim, MemoryRecord, Principal
from context_core.org import FIRM_UNIT_ID, OrgDirectory, scope_label
from context_core.policy import wall_allows

# Similarity thresholds (Jaccard over normalised token sets)
SIM_CORROBORATE = 0.6
SIM_COVERED = 0.8
SIM_ROLLUP = 0.8
SIM_CONFLICT = 0.5
MIN_TEAM_SIZE = 3
MIN_CORROBORATORS = 2
LAYER_STATUSES = frozenset({"approved_fact", "convention"})
PROMOTABLE_MEMORY_TYPES = frozenset({"feedback", "project", "reference"})
SNOOZE_DAYS = 7
#: A promoted statement must stay this close to its source note to count its corroboration.
SIM_STATEMENT = 0.7
#: Minimum seconds between two full regenerations triggered by reads (ECL_CURATION_MIN_INTERVAL_S).
DEFAULT_MIN_INTERVAL_S = 30.0
#: How long a reader waits for the regeneration it starts. A longer one finishes in the background.
REFRESH_WAIT_S = 2.0

_log = logging.getLogger("ecl.curation")

_STOP = frozenset(
    "a an the and or of to in on for with at by from as is are be been was were it its this that these those "
    "we our you your they their them he she his her".split()
)
_WORD = re.compile(r"[a-z0-9][a-z0-9.%-]*", re.I)
_NUM = re.compile(r"\d+(?:\.\d+)?")
_NEG = re.compile(r"\b(?:not|never|no|don't|do not|doesn't|does not|isn't|aren't|avoid|must not|shouldn't)\b", re.I)
_FIRST_PERSON = re.compile(r"(?:\bI\b|\bI'm\b|\bI've\b|\bI'd\b|\b(?:me|my|mine|myself)\b)", re.UNICODE)
_FIRST_PERSON_CI = re.compile(r"\b(?:me|my|mine|myself)\b", re.I)
_EPHEMERAL = re.compile(
    r"\b(?:today|tomorrow|yesterday|tonight|this (?:week|morning|afternoon|sprint)|next week|remind me|todo|currently working on)\b",
    re.I,
)
_DURABLE = re.compile(
    r"\b(?:always|never|must|should|do not|don't|use|uses|quote|report|format|policy|convention|standard|rule|required?|"
    r"closes?|due|owner|lives? (?:in|at)|is|are|means)\b",
    re.I,
)


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------


def tokens(text: str) -> frozenset[str]:
    return _tokens(text or "")


@lru_cache(maxsize=50_000)
def _tokens(text: str) -> frozenset[str]:
    """Normalised token set (cached by text, so by memory id and version in practice)."""
    out = set()
    for w in _WORD.findall(text.lower()):
        w = w.strip(".-")
        if not w or w in _STOP:
            continue
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.add(w)
    return frozenset(out)


def similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


class SimilarTexts:
    """Finds every text at or above one similarity, without comparing against all of them.

    Gives exactly what calling ``similarity`` on each text would. Two sets that share at least a
    fraction ``t`` of their words must share one of their rarest words, so only texts filed under one
    of the probe's rarest words are compared.
    """

    def __init__(self, texts: Sequence[str], threshold: float) -> None:
        self.threshold = threshold
        self._tokens = [tokens(t) for t in texts]
        self._freq = Counter(w for ts in self._tokens for w in ts)
        self._filed: dict[str, list[int]] = {}
        for i, ts in enumerate(self._tokens):
            for w in self._rarest(ts):
                self._filed.setdefault(w, []).append(i)

    def _rarest(self, ts: frozenset[str]) -> list[str]:
        shared = math.ceil(self.threshold * len(ts) - 1e-9)
        return sorted(ts, key=lambda w: (self._freq[w], w))[: len(ts) - shared + 1]

    def find(self, text: str) -> list[int]:
        """Positions of the similar texts, in order."""
        ts = tokens(text)
        near = {i for w in self._rarest(ts) for i in self._filed.get(w, ())}
        return sorted(i for i in near if len(ts & self._tokens[i]) / len(ts | self._tokens[i]) >= self.threshold)


def normalise(text: str) -> str:
    return " ".join(w.strip(".-") for w in _WORD.findall((text or "").lower()))


def _sha(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def fingerprint(kind: str, *parts: str) -> str:
    return hashlib.sha256("|".join((kind, *parts)).encode("utf-8")).hexdigest()


def suggestion_id(fp: str) -> str:
    return "sug-" + fp[:16]


def is_unsafe(text: str) -> bool:
    return bool(find_secrets(text) or find_sensitive(text))


def reads_personal(text: str) -> bool:
    return bool(_FIRST_PERSON.search(text or "") or _FIRST_PERSON_CI.search(text or ""))


def reads_durable(text: str, memory_type: str) -> bool:
    t = (text or "").strip()
    if not 15 <= len(t) <= 500 or reads_personal(t) or _EPHEMERAL.search(t):
        return False
    return memory_type == "reference" or bool(_DURABLE.search(t))


def _contradicts(a: str, b: str) -> bool:
    if normalise(a) == normalise(b):
        return False
    na, nb = set(_NUM.findall(a)), set(_NUM.findall(b))
    if na and nb and na != nb:
        return True
    if bool(_NEG.search(a)) != bool(_NEG.search(b)):
        return True
    la, lb = a.lower(), b.lower()
    return ("always" in la and "never" in lb) or ("never" in la and "always" in lb)


def _strip_signals(text: str) -> str:
    return _NEG.sub(" ", _NUM.sub(" ", text or ""))


# ---------------------------------------------------------------------------
# Runtime access
# ---------------------------------------------------------------------------


def curation_of(runtime: Any) -> Any:
    """The CurationStore for this runtime (registry.curation or runtime.extra['curation'])."""
    for holder in (runtime, getattr(runtime, "registry", None)):
        cur = getattr(holder, "curation", None) if holder is not None else None
        if cur is not None:
            return cur
    extra = getattr(runtime, "extra", None)
    if isinstance(extra, dict) and extra.get("curation") is not None:
        cur = extra["curation"]
        return cur() if callable(cur) and not hasattr(cur, "sync_derived") else cur
    raise RuntimeError("This runtime has no curation store")


def _directory_of(runtime: Any) -> Any:
    auth = getattr(runtime, "auth", None)
    if auth is not None and getattr(auth, "directory", None) is not None:
        return auth.directory
    extra = getattr(runtime, "extra", None)
    return extra.get("directory") if isinstance(extra, dict) else None


def web_url(item_id: str) -> str:
    """Link that opens this inbox item in the web app (see ``context_core.links``)."""
    return links.inbox_url(item_id)


# ---------------------------------------------------------------------------
# Snapshot of the world the detectors see
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Profile:
    user_id: str
    email: str
    units: tuple[str, ...]
    teams: tuple[str, ...]
    wall_side: str
    groups: frozenset[str]


@dataclass
class Snapshot:
    org: OrgDirectory
    memories: list[MemoryRecord]
    claims: list[Claim]
    profiles: dict[str, Profile] = field(default_factory=dict)
    procedures: list[tuple[Any, records.SopRecord]] = field(default_factory=list)  # shared pages
    all_memories: list[MemoryRecord] = field(default_factory=list)  # as read, before anything is left out
    all_claims: list[Claim] = field(default_factory=list)
    _by_team: dict[tuple[str, str], list[MemoryRecord]] | None = None
    _by_scope: dict[str, list[tuple[int, Claim]]] | None = None
    _indexes: dict[Any, Any] = field(default_factory=dict)

    def team_notes(self, team_id: str, wall_side: str) -> list[MemoryRecord]:
        """Notes that may corroborate within one team and wall side (never ``user`` notes or sensitive ones)."""
        if self._by_team is None:
            idx: dict[tuple[str, str], list[MemoryRecord]] = {}
            for m in self.memories:
                p = self.profiles.get(m.user_id)
                if p is None or not corroboration_eligible(m):
                    continue
                for t in p.teams:
                    idx.setdefault((t, p.wall_side), []).append(m)
            self._by_team = idx
        return self._by_team.get((team_id, wall_side), [])

    def similar_team_notes(self, team_id: str, wall_side: str, text: str) -> list[MemoryRecord]:
        notes = self.team_notes(team_id, wall_side)
        key = ("notes", team_id, wall_side)
        if key not in self._indexes:
            self._indexes[key] = SimilarTexts([m.content for m in notes], SIM_CORROBORATE)
        return [notes[i] for i in self._indexes[key].find(text)]

    def claims_in(self, scope_id: str) -> list[tuple[int, Claim]]:
        """This unit's claims, each with its position in ``claims``."""
        if self._by_scope is None:
            by_scope: dict[str, list[tuple[int, Claim]]] = {}
            for i, c in enumerate(self.claims):
                by_scope.setdefault(c.scope_id, []).append((i, c))
            self._by_scope = by_scope
        return self._by_scope.get(scope_id, [])

    def similar_claims(self, scope_id: str, text: str, threshold: float, *, signals: bool = True) -> list[tuple[int, Claim]]:
        """This unit's claims at or above ``threshold``, or with the same words. ``signals=False`` ignores numbers and negations."""
        held = self.claims_in(scope_id)
        key = ("claims", scope_id, threshold, signals)
        if key not in self._indexes:
            texts = [str(c.object_value) for _, c in held]
            same: dict[str, list[int]] = {}
            for i, t in enumerate(texts):
                same.setdefault(normalise(t), []).append(i)
            self._indexes[key] = (SimilarTexts(texts if signals else [_strip_signals(t) for t in texts], threshold), same)
        index, same = self._indexes[key]
        found = {*index.find(text if signals else _strip_signals(text)), *same.get(normalise(text), ())}
        return [held[i] for i in sorted(found)]

    def team_size(self, team_id: str) -> int:
        u = self.org.units.get(team_id)
        return len(set(u.members) | set(u.stewards)) if u is not None else 0

    def applies_to(self, claim: Claim, units: tuple[str, ...]) -> bool:
        return (claim.scope_type == "firm" and claim.scope_id == FIRM_UNIT_ID) or claim.scope_id in units

    def chain_of_unit(self, unit_id: str) -> list[str]:
        """Wider units that apply to members of ``unit_id`` (parent BU, firm)."""
        out: list[str] = []
        cur = self.org.units.get(unit_id)
        while cur is not None and cur.parent is not None:
            out.append(cur.parent)
            cur = self.org.units.get(cur.parent)
        return out


def _profile(org: OrgDirectory, directory: Any, user_id: str) -> Profile:
    ident = org.resolve_login(user_id)
    email = ident.email if ident is not None else ""
    if ident is None and directory is not None:
        try:
            email = directory.resolve_mock_principal(user_id).email
        except Exception:  # noqa: BLE001 - unknown users simply have no units
            email = ""
        ident = org.resolve_login(email) if email else None
    key = ident.email if ident is not None else (email or user_id)
    chain = org.chain(key)
    teams = tuple(u for u in chain if u in org.units and org.units[u].kind == "team")
    wall = ident.wall_side.value if ident is not None else "public_side"
    groups = frozenset({"firm-all", *(f"unit:{u}" for u in chain)})
    return Profile(user_id=user_id, email=key, units=chain, teams=teams, wall_side=wall, groups=groups)


def _current_layer_claim(c: Claim) -> bool:
    if c.superseded_at is not None or c.epistemic_status not in LAYER_STATUSES:
        return False
    if c.valid_to is not None and c.valid_to <= datetime.now(timezone.utc):
        return False
    return c.scope_type in ("team", "bu", "firm")


async def build_snapshot(runtime: Any, *, notes_only: bool = False) -> Snapshot | None:
    """What the detectors see. ``notes_only`` leaves out the shared layers, for counting corroborators."""
    org = org_of(runtime)
    if org is None:
        return None
    cur = curation_of(runtime)
    all_memories = await cur.all_memories()
    all_claims = [] if notes_only else await cur.layer_claims()
    memories = [m for m in all_memories if m.scope_type in ("user", "user_x_skill")]
    claims = [c for c in all_claims if _current_layer_claim(c)]
    directory = _directory_of(runtime)
    revoked = await _revoked_users(runtime, directory, {m.user_id for m in memories})
    snap = Snapshot(
        org=org, memories=[m for m in memories if m.user_id not in revoked], claims=claims,
        all_memories=all_memories, all_claims=all_claims,
    )
    for page in [] if notes_only else await cur.pages_of_type(records.PAGE_TYPE["sop"]):
        held = records.record_of(page)
        if held is not None and isinstance(held[1], records.SopRecord) and page.attributes.get("home_unit_id") in org.units:
            snap.procedures.append((page, held[1]))
    for m in snap.memories:
        if m.user_id not in snap.profiles:
            snap.profiles[m.user_id] = _profile(org, directory, m.user_id)
    return snap


async def _revoked_users(runtime: Any, directory: Any, user_ids: set[str]) -> set[str]:
    """Users whose notes are left out entirely: revoked accounts (leavers) never corroborate or get suggestions."""
    store = _store_of(runtime)
    out: set[str] = set()
    for uid in user_ids:
        try:
            if await store.is_principal_revoked(uid):
                out.add(uid)
                continue
        except Exception:  # noqa: BLE001 - stores without a revocation list
            pass
        if directory is not None:
            try:
                if directory.resolve_mock_principal(uid).revoked:
                    out.add(uid)
            except Exception:  # noqa: BLE001 - unknown users are not in the fixture directory
                pass
    return out


def corroboration_eligible(m: MemoryRecord) -> bool:
    """Only durable, clean notes may corroborate: never ``user`` notes, secrets or sensitive topics."""
    return m.memory_type != "user" and not is_unsafe(m.content) and not is_unsafe(m.description)


def corroborates(text: str, other: str) -> bool:
    """A similar note that says the same thing (a flipped negation or different number never counts)."""
    return similarity(text, other) >= SIM_CORROBORATE and not _contradicts(text, other)


def corroborators_in(snap: Snapshot, owner: Profile, text: str, team_id: str) -> int:
    """Distinct teammates (same team and wall side, team of 3+) holding a similar note. Counts only."""
    if team_id not in owner.teams or snap.team_size(team_id) < MIN_TEAM_SIZE or is_unsafe(text):
        return 0
    holders: set[str] = set()
    for m in snap.similar_team_notes(team_id, owner.wall_side, text):
        if m.user_id == owner.user_id or m.user_id in holders:
            continue
        if corroborates(text, m.content):
            holders.add(m.user_id)
    return len(holders)


async def count_corroborators(runtime: Any, principal: Principal, memory: MemoryRecord, statement: str | None, team_id: str) -> int:
    """Server-verified corroborator count for promoting ``memory`` (the caller's own note) to ``team_id``.

    Counted against the source note, never against caller-supplied text, and only when the promoted
    statement still says what the note says. Used for the approval decision only: never returned.
    """
    if memory.user_id != principal.user_id or not corroboration_eligible(memory):
        return 0
    text = " ".join((statement or "").split())
    if text and (similarity(text, memory.content) < SIM_STATEMENT or _contradicts(text, memory.content)):
        return 0
    snap = await build_snapshot(runtime, notes_only=True)
    if snap is None or principal.user_id not in snap.profiles:
        return 0
    return corroborators_in(snap, snap.profiles[principal.user_id], memory.content, team_id)


# ---------------------------------------------------------------------------
# Detectors
# ---------------------------------------------------------------------------


def _suggestion(
    kind: str,
    fp_parts: tuple[str, ...],
    *,
    target_type: str,
    target_id: str,
    summary: str,
    reason_codes: list[str],
    score: float,
    source_refs: list[dict[str, str]],
    next_call: dict[str, Any] | None,
) -> dict[str, Any]:
    fp = fingerprint(kind, target_type, target_id, *fp_parts)
    sid = suggestion_id(fp)
    if next_call is not None and next_call.get("tool") in ("promote", "propose_correction"):
        next_call = {**next_call, "args": {**next_call.get("args", {}), "suggestion_id": sid}}
    return {
        "id": sid,
        "kind": kind,
        "fingerprint": fp,
        "target_type": target_type,
        "target_id": target_id,
        "payload": {
            "summary": summary,
            "reason_codes": reason_codes,
            "score": round(score, 2),
            "source_refs": source_refs,
            "next_call": next_call,
        },
    }


def _unit_name(org: OrgDirectory, uid: str) -> str:
    u = org.units.get(uid)
    return u.name if u is not None else uid


def _covering_claim(snap: Snapshot, owner: Profile, m: MemoryRecord) -> Claim | None:
    near = [hit for u in {FIRM_UNIT_ID, *owner.units} for hit in snap.similar_claims(u, m.content, SIM_COVERED)]
    for _, c in sorted(near, key=lambda hit: hit[0]):
        if not snap.applies_to(c, owner.units) or not wall_allows(owner.wall_side, c.acl.wall_side):
            continue
        if not owner.groups.intersection(c.acl.read_acl_groups):
            continue
        if (c.provenance.origin_ref or "").startswith(f"memory:{m.memory_id}@"):
            continue  # the note this claim was promoted from: not a redundant copy
        return c
    return None


def detect_memory_suggestions(snap: Snapshot) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in snap.memories:
        owner = snap.profiles[m.user_id]
        if m.memory_type == "user":
            continue
        covering = _covering_claim(snap, owner, m)
        if covering is not None:
            layer = covering.scope_type
            out.append(
                _suggestion(
                    "already_covered",
                    (m.memory_id, covering.claim_id),
                    target_type="user",
                    target_id=m.user_id,
                    summary=f"Your note '{m.key}' repeats a {layer} rule that already applies to you; consider retiring the note.",
                    reason_codes=["already_covered", f"layer:{layer}"],
                    score=0.7,
                    source_refs=[{"kind": "memory", "id": m.memory_id}, {"kind": "claim", "id": covering.claim_id}],
                    next_call={"tool": "remember", "args": {"key": m.key, "content": m.content, "memory_type": m.memory_type, "delete": True}},
                )
            )
            continue
        if owner.wall_side != "public_side" or not owner.teams or not corroboration_eligible(m):
            continue
        corroborated = False
        for team in owner.teams:
            n = corroborators_in(snap, owner, m.content, team)
            if n < MIN_CORROBORATORS:
                continue
            corroborated = True
            out.append(
                _suggestion(
                    "promote_corroborated",
                    (m.memory_id, team, _sha(m.content)),
                    target_type="user",
                    target_id=m.user_id,
                    summary=f"{n} teammates hold a similar note; consider promoting '{m.key}' to {_unit_name(snap.org, team)}.",
                    reason_codes=["corroborated", f"corroborators:{n}"],
                    score=min(1.0, 0.5 + 0.15 * n),
                    source_refs=[{"kind": "memory", "id": m.memory_id}],
                    next_call={
                        "tool": "promote",
                        "args": {
                            "source_id": m.memory_id,
                            "target_unit": team,
                            "channel": "directive" if m.memory_type == "feedback" else "fact",
                            "statement": m.content,
                            "rationale": "Durable team knowledge from my notes",
                        },
                    },
                )
            )
        if corroborated or m.memory_type not in PROMOTABLE_MEMORY_TYPES or not reads_durable(m.content, m.memory_type):
            continue
        team = owner.teams[0]
        out.append(
            _suggestion(
                "promote_feedback",
                (m.memory_id, team, _sha(m.content)),
                target_type="user",
                target_id=m.user_id,
                summary=f"Your {m.memory_type} note '{m.key}' reads as a durable team {'convention' if m.memory_type == 'feedback' else 'fact'}; consider promoting it to {_unit_name(snap.org, team)}.",
                reason_codes=["durable", f"memory_type:{m.memory_type}"],
                score=0.5 if m.memory_type == "feedback" else 0.4,
                source_refs=[{"kind": "memory", "id": m.memory_id}],
                next_call={
                    "tool": "promote",
                    "args": {
                        "source_id": m.memory_id,
                        "target_unit": team,
                        "channel": "directive" if m.memory_type == "feedback" else "fact",
                        "statement": m.content,
                        "rationale": "Durable team knowledge from my notes",
                    },
                },
            )
        )
    return out


def _similar_wider_claims(snap: Snapshot, c: Claim) -> list[Claim]:
    """Entries of the wider units that say the same as ``c``, or nearly so once numbers and negations are set aside."""
    wider_units = set(snap.chain_of_unit(c.scope_id)) if c.scope_type in ("team", "bu") else set()
    near = [hit for u in wider_units for hit in snap.similar_claims(u, str(c.object_value), SIM_CONFLICT, signals=False)]
    return [w for _, w in sorted(near, key=lambda hit: hit[0]) if w.claim_id != c.claim_id and w.scope_type != c.scope_type]


def _mentions(text: str, *names: str) -> bool:
    return any(names) and _naming(tuple(n for n in names if n)).search(text) is not None


@lru_cache(maxsize=1000)
def _naming(names: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-])(?:{'|'.join(map(re.escape, names))})(?![\w-])", re.I)


def detect_claim_suggestions(snap: Snapshot, memory_index: dict[str, MemoryRecord], claim_index: dict[str, Claim]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    org = snap.org
    for c in snap.claims:
        text = str(c.object_value)
        unit = c.scope_id

        # shadowed / conflict against wider layers that apply to this unit
        for w in _similar_wider_claims(snap, c):
            wtext = str(w.object_value)
            if normalise(text) == normalise(wtext):
                out.append(
                    _suggestion(
                        "shadowed",
                        (c.claim_id, w.claim_id),
                        target_type="unit",
                        target_id=unit,
                        summary=f"This {scope_label(c.scope_type)} entry repeats a {scope_label(w.scope_type)} entry that already applies. Consider retiring the narrower copy.",
                        reason_codes=["exact_match", f"wider:{w.scope_type}"],
                        score=0.8,
                        source_refs=[{"kind": "claim", "id": c.claim_id}, {"kind": "claim", "id": w.claim_id}],
                        next_call={"tool": "propose_correction", "args": {"claim_id": c.claim_id, "action": "retire", "rationale": f"Covered by {w.scope_type} claim {w.claim_id}"}},
                    )
                )
            elif _contradicts(text, wtext):
                out.append(
                    _suggestion(
                        "conflict",
                        (c.claim_id, w.claim_id),
                        target_type="unit",
                        target_id=unit,
                        summary=f"This {scope_label(c.scope_type)} entry may contradict a {scope_label(w.scope_type)} entry that applies to the same people.",
                        reason_codes=["contradiction", f"wider:{w.scope_type}"],
                        score=0.6,
                        source_refs=[{"kind": "claim", "id": c.claim_id}, {"kind": "claim", "id": w.claim_id}],
                        next_call={"tool": "read", "args": {"id": c.claim_id}},
                    )
                )

        # demote: personal wording, or a wide claim that names one child unit
        if reads_personal(text):
            out.append(
                _suggestion(
                    "demote",
                    (c.claim_id, "personal"),
                    target_type="unit",
                    target_id=unit,
                    summary=f"This {scope_label(c.scope_type)} entry reads as a personal preference. The shared wiki should hold lasting facts and conventions only.",
                    reason_codes=["personal_preference"],
                    score=0.6,
                    source_refs=[{"kind": "claim", "id": c.claim_id}],
                    next_call={"tool": "propose_correction", "args": {"claim_id": c.claim_id, "action": "retire", "rationale": "Reads as a personal preference"}},
                )
            )
        elif c.scope_type in ("bu", "firm"):
            child_kind = "team" if c.scope_type == "bu" else "bu"
            children = [u for u in org.units.values() if u.kind == child_kind and (u.parent == unit or c.scope_type == "firm")]
            named = []
            if _mentions(text, *(n for u in children for n in (u.name, u.id))):  # rare, and one search instead of dozens
                named = [u.id for u in children if _mentions(text, u.name, u.id)]
            if len(named) == 1 and len(children) > 1:
                target = named[0]
                out.append(
                    _suggestion(
                        "demote",
                        (c.claim_id, target),
                        target_type="unit",
                        target_id=unit,
                        summary=f"This {scope_label(c.scope_type)} entry names only {_unit_name(org, target)}. Consider moving it to that {scope_label(child_kind)}.",
                        reason_codes=["single_unit", f"names:{target}"],
                        score=0.5,
                        source_refs=[{"kind": "claim", "id": c.claim_id}],
                        next_call={"tool": "propose_correction", "args": {"claim_id": c.claim_id, "action": "demote", "target_unit": target, "rationale": f"Applies to {_unit_name(org, target)} only"}},
                    )
                )

        # origin retracted
        origin = c.provenance.origin_ref or ""
        why = None
        if origin.startswith("memory:"):
            mem_id, _, sha = origin[len("memory:"):].partition("@")
            m = memory_index.get(mem_id)
            if m is None:
                why = "deleted"
            elif sha and _sha(m.content) != sha:
                why = "changed"
            what = "note"
        elif origin.startswith("claim:"):
            src = claim_index.get(origin[len("claim:"):])
            if src is not None and src.superseded_at is not None and src.superseded_by:
                succ = claim_index.get(src.superseded_by)
                if succ is not None and succ.epistemic_status != "revoked" and normalise(str(succ.object_value)) != normalise(str(src.object_value)):
                    why = "corrected"
            what = "claim"
        if why is not None:
            out.append(
                _suggestion(
                    "origin_retracted",
                    (c.claim_id, origin, why),
                    target_type="unit",
                    target_id=unit,
                    summary=f"The {what} this {scope_label(c.scope_type)} entry was shared from was {why}; check it still holds.",
                    reason_codes=["origin_retracted", f"origin_{why}"],
                    score=0.7,
                    source_refs=[{"kind": "claim", "id": c.claim_id}],
                    next_call={"tool": "propose_correction", "args": {"claim_id": c.claim_id, "action": "retire", "rationale": f"Origin {what} was {why}"}},
                )
            )
    out.extend(_roll_ups(snap))
    return out


def _roll_ups(snap: Snapshot) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    org = snap.org
    team_claims = [
        c for c in snap.claims
        if c.scope_type == "team" and c.scope_id in org.units and c.epistemic_status in promotions.PROMOTABLE_STATUSES
        and c.acl.wall_side.value == "public_side" and not is_unsafe(str(c.object_value))
    ]
    by_bu: dict[str, list[Claim]] = {}
    for c in team_claims:
        if (bu := org.units[c.scope_id].parent) is not None:
            by_bu.setdefault(bu, []).append(c)
    indexes = {bu: SimilarTexts([str(c.object_value) for c in held], SIM_ROLLUP) for bu, held in by_bu.items()}
    for c in team_claims:
        bu = org.units[c.scope_id].parent
        if bu is None:
            continue
        others = {by_bu[bu][i].scope_id for i in indexes[bu].find(str(c.object_value))} - {c.scope_id}
        if not others:
            continue
        if any(similarity(str(c.object_value), str(w.object_value)) >= SIM_ROLLUP for _, w in snap.similar_claims(bu, str(c.object_value), SIM_ROLLUP)):
            continue
        n = len(others) + 1
        out.append(
            _suggestion(
                "roll_up",
                (c.claim_id, bu),
                target_type="unit",
                target_id=c.scope_id,
                summary=f"{n} teams in {_unit_name(org, bu)} hold the same statement; consider proposing it to the business unit.",
                reason_codes=["roll_up", f"teams:{n}"],
                score=min(1.0, 0.4 + 0.2 * n),
                source_refs=[{"kind": "claim", "id": c.claim_id}],
                next_call={
                    "tool": "promote",
                    "args": {
                        "source_id": c.claim_id,
                        "target_unit": bu,
                        "channel": c.channel,
                        "statement": str(c.object_value),
                        "rationale": f"The same statement is held by {n} teams in {_unit_name(org, bu)}",
                    },
                },
            )
        )
    return out


def _own_procedure(m: MemoryRecord) -> records.SopRecord | None:
    """The procedure in a personal note, when it is clean enough to compare."""
    if records.NOTE_TAG not in m.tags or is_unsafe(m.content):
        return None
    held = records.from_note(m.content)
    return held[1] if held is not None and isinstance(held[1], records.SopRecord) else None


def detect_procedure_suggestions(snap: Snapshot) -> list[dict[str, Any]]:
    """Procedures worth writing once: held by several teammates, or by several units under one parent."""
    out: list[dict[str, Any]] = []
    org = snap.org
    own: list[tuple[MemoryRecord, records.SopRecord]] = []
    for m in snap.memories:
        sop = _own_procedure(m)
        if sop is not None:
            own.append((m, sop))
    for m, sop in own:
        owner = snap.profiles[m.user_id]
        if owner.wall_side != "public_side":
            continue
        for team in owner.teams:
            if snap.team_size(team) < MIN_TEAM_SIZE:
                continue
            if any(p.attributes["home_unit_id"] == team and p.wall_side.value == "public_side" and records.same_procedure(sop, s) for p, s in snap.procedures):
                continue  # the team has written it down already
            holders = {
                o.user_id for o, other in own
                if o.user_id != m.user_id and team in snap.profiles[o.user_id].teams
                and snap.profiles[o.user_id].wall_side == owner.wall_side and records.same_procedure(sop, other)
            }
            if len(holders) < MIN_CORROBORATORS:
                continue
            n = len(holders)
            out.append(
                _suggestion(
                    "share_procedure",
                    (m.memory_id, team, _sha(m.content)),
                    target_type="user",
                    target_id=m.user_id,
                    summary=f"{n} teammates follow a similar procedure; consider writing '{sop.name}' as a {_unit_name(org, team)} procedure.",
                    reason_codes=["corroborated", f"corroborators:{n}"],
                    score=min(1.0, 0.5 + 0.15 * n),
                    source_refs=[{"kind": "memory", "id": m.memory_id}],
                    next_call={"tool": "share_record", "args": {"kind": "sop", "layer": team, "based_on": m.memory_id}},
                )
            )
    shared = [(p, s) for p, s in snap.procedures if p.wall_side.value == "public_side"]
    for page, sop in shared:
        unit = str(page.attributes["home_unit_id"])
        parent = org.units[unit].parent
        if parent is None or any(p.attributes["home_unit_id"] == parent and records.same_procedure(sop, s) for p, s in shared):
            continue
        sisters = {
            u for p, s in shared
            if (u := str(p.attributes["home_unit_id"])) != unit and org.units[u].parent == parent and records.same_procedure(sop, s)
        }
        if not sisters:
            continue
        n = len(sisters) + 1
        out.append(
            _suggestion(
                "roll_up_procedure",
                (page.entity_id, parent, _sha(records.search_text(page.attributes))),
                target_type="unit",
                target_id=unit,
                summary=f"{n} teams in {_unit_name(org, parent)} follow a procedure like '{sop.name}'; consider proposing it more widely.",
                reason_codes=["roll_up", f"teams:{n}"],
                score=min(1.0, 0.4 + 0.2 * n),
                source_refs=[{"kind": "page", "id": page.canonical_key}],
                next_call={"tool": "share_record", "args": {"kind": "sop", "layer": parent, "based_on": page.canonical_key}},
            )
        )
    return out


# ---------------------------------------------------------------------------
# Service functions (contract)
# ---------------------------------------------------------------------------


async def generate_suggestions(runtime: Any, principal: Principal | None = None) -> dict[str, int]:
    """Recompute every derived suggestion (idempotent by fingerprint; dismissals persist)."""
    store = _store_of(runtime)
    cur = curation_of(runtime)
    epoch = (await store.get_epochs()).data_epoch
    snap = await build_snapshot(runtime)
    if snap is None:
        cur.last_epoch = epoch
        cur.last_run_at = time.monotonic()
        return {"created": 0, "updated": 0, "pruned": 0, "total": 0}
    memory_index = {m.memory_id: m for m in snap.all_memories}
    claim_index = {c.claim_id: c for c in snap.all_claims}
    # include superseded origins so corrections are visible
    for c in snap.claims:
        origin = c.provenance.origin_ref or ""
        if origin.startswith("claim:") and origin[6:] not in claim_index:
            raw = await store.get_claim_raw(origin[6:])
            if raw is not None:
                claim_index[raw.claim_id] = raw
    for c in list(claim_index.values()):
        if c.superseded_by and c.superseded_by not in claim_index:
            raw = await store.get_claim_raw(c.superseded_by)
            if raw is not None:
                claim_index[raw.claim_id] = raw

    def detect() -> list[dict[str, Any]]:
        return detect_memory_suggestions(snap) + detect_claim_suggestions(snap, memory_index, claim_index) + detect_procedure_suggestions(snap)

    found = await asyncio.to_thread(detect)  # no database access, and other people's requests go on meanwhile
    unique = {s["fingerprint"]: s for s in found}
    counts = await cur.sync_derived(unique.values())
    cur.last_epoch = epoch
    cur.last_run_at = time.monotonic()
    return {**counts, "total": len(unique)}


def min_interval_s() -> float:
    try:
        return max(0.0, float(os.environ.get("ECL_CURATION_MIN_INTERVAL_S", DEFAULT_MIN_INTERVAL_S)))
    except ValueError:
        return DEFAULT_MIN_INTERVAL_S


_LOCKS: dict[int, asyncio.Lock] = {}
_RUNNING: set[asyncio.Task[None]] = set()


async def refresh_if_stale(runtime: Any) -> None:
    """Regenerate after data changed, at most once per ``min_interval_s`` and one run at a time.

    Readers never pile onto a regeneration: while one runs, or within the minimum interval of the
    last, they are served the last results. The reader who starts one waits ``REFRESH_WAIT_S`` at most.
    Slow runs are spaced out, so that they take a small share of the time. Stewards can force a run
    (POST /api/v1/curation/run).
    """
    cur = curation_of(runtime)
    epoch = (await _store_of(runtime).get_epochs()).data_epoch
    if getattr(cur, "last_epoch", None) == epoch:
        return
    last = getattr(cur, "last_run_at", None)
    interval = min_interval_s()
    if interval:
        interval = max(interval, 10 * getattr(cur, "last_run_took_s", 0.0))
    if last is not None and time.monotonic() - last < interval:
        return
    lock = _LOCKS.setdefault(id(cur), asyncio.Lock())
    if lock.locked():
        return
    await lock.acquire()  # free, so this doesn't wait, and no other reader can start a run now

    async def run() -> None:
        began = time.monotonic()
        try:
            await generate_suggestions(runtime)
        except Exception:  # noqa: BLE001 - logged: the reader who asked may have gone, and gets the last results
            _log.exception("Regenerating suggestions failed")
            cur.last_run_at = time.monotonic()
        finally:
            cur.last_run_took_s = time.monotonic() - began
            lock.release()

    task = asyncio.create_task(run())
    _RUNNING.add(task)
    task.add_done_callback(_RUNNING.discard)
    await asyncio.wait({task}, timeout=REFRESH_WAIT_S)


def _public(s: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "kind", "summary", "reason_codes", "score", "source_refs", "next_call", "status", "created_at")
    out = {k: s.get(k) for k in keys}
    if (s.get("next_call") or {}).get("tool") == "share_record":  # done by the server when the suggestion is accepted
        out["next_call"] = {"tool": "decide", "args": {"id": s["id"], "decision": "approve"}}
    out["target"] = {"type": s.get("target_type"), "id": s.get("target_id")}
    return out


def _change_set_summary(versions: Any, principal: Principal, cs: Any) -> dict[str, Any]:
    can, _, _ = versions._can_approve(principal, cs)
    restricted = mcp_approval_blocked(cs)
    return {
        "change_set_id": cs.change_id,
        "title": cs.title,
        "author_id": cs.author_id,
        "author_name": cs.author_name,
        "source": cs.source,
        "rule_ids": list(cs.rule_ids),
        "created_at": cs.created_at,
        "can_approve": can,
        # A hosted agent's change, shown to the steward who made its key: they may turn it down
        "needs_another_steward": cs.by_agent and cs.status == "proposed" and not can and cs.on_behalf_of == principal.user_id,
        "approve_via": "web" if restricted else "mcp_or_web",
        "web_url": web_url(cs.change_id),
    }


WEB_ONLY_RULES = frozenset({"wall-crossing", "private-side", "new-page"})


def mcp_approval_blocked(cs: Any) -> str | None:
    """Why an assistant may not approve this change set (it needs the web inbox), or None."""
    if WEB_ONLY_RULES.intersection(cs.rule_ids or []):
        return "new pages, private-side and wall-crossing changes are approved in the web inbox"
    if cs.by_agent:
        return "what a hosted agent proposes is approved in the web inbox, by a person"
    if getattr(cs, "notes", None):
        return "a check left a note for the approver, who reads it in the web inbox"
    for item in cs.items:
        if item.wall_side_after not in (None, "public_side") or item.wall_side_before not in (None, "public_side"):
            return "private-side items are approved in the web inbox"
        rec = item.after or item.before or {}
        if item.record_type != "claim":
            return "pages, notes, topics and terms are approved in the web inbox"
        if rec.get("channel") == "directive":
            return "directives are approved in the web inbox"
        if rec.get("is_mandatory"):
            return "mandatory items are approved in the web inbox"
        if rec.get("scope_type") in ("bu", "firm"):
            return "business-unit and firm items are approved in the web inbox"
    return None


async def readable(store: Any, principal: Principal, s: dict[str, Any]) -> bool:
    """True when the caller can read every claim and memory a suggestion refers to (e.g. not across the wall)."""
    for r in s.get("source_refs") or []:
        kind, rid = r.get("kind"), r.get("id")
        if kind == "claim" and await store.get_claim(rid, principal=principal) is None:
            return False
        if kind == "page" and await store.get_entity(rid, principal=principal) is None:
            return False
        if kind == "memory":
            m = await store.get_memory(rid, principal=principal)
            if m is None or m.user_id != principal.user_id:
                return False
    return True


async def _readable(store: Any, principal: Principal, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop suggestions that point at anything the caller cannot read."""
    return [s for s in items if await readable(store, principal, s)]


async def list_inbox(runtime: Any, principal: Principal, role: str = "mine", limit: int = 20) -> dict[str, Any]:
    """Suggestions for the caller (or the units they steward), change sets awaiting their approval,
    conflicts in their layers, and recent auto-merges in their units."""
    if role not in ("mine", "steward"):
        raise ValidationError("role must be 'mine' or 'steward'")
    principal = decorated(runtime, principal)
    limit = max(1, min(int(limit), 200))
    cur = curation_of(runtime)
    await refresh_if_stale(runtime)
    if role == "mine":
        targets = [("user", principal.user_id)]
        note_units = [u for u in principal.unit_ids]
    else:
        targets = [("unit", u) for u in sorted(principal.steward_unit_ids)]
        note_units = sorted(principal.steward_unit_ids)
    store = _store_of(runtime)
    suggestions = await _readable(store, principal, await cur.list_for_targets(targets, kinds=DERIVED_KINDS - {"conflict"}, limit=limit))
    conflicts: list[dict[str, Any]] = []
    if role == "steward":
        conflicts = [_public(s) for s in await _readable(store, principal, await cur.list_for_targets(targets, kinds=["conflict"], limit=limit))]
    try:
        open_sets = await store.list_conflicts(principal=principal, status="open")
    except Exception:  # noqa: BLE001 - conflicts are best effort in the inbox
        open_sets = []
    scope_units = set(principal.steward_unit_ids) if role == "steward" else {u for u in principal.unit_ids if u != FIRM_UNIT_ID}
    for cset in open_sets:
        if cset.scope_type in ("team", "bu", "firm") and cset.scope_id in scope_units:
            conflicts.append(
                {"id": cset.conflict_set_id, "kind": "conflict_set", "summary": cset.summary or f"{len(cset.claim_ids)} competing claims",
                 "source_refs": [{"kind": "claim", "id": cid} for cid in cset.claim_ids], "scope": f"{cset.scope_type}:{cset.scope_id}"}
            )
    awaiting: list[dict[str, Any]] = []
    versions = versions_of(runtime)
    if versions is not None:
        for cs in versions.list_visible(principal, statuses=["proposed"], limit=200):
            row = _change_set_summary(versions, principal, cs)
            if row["can_approve"] or row["needs_another_steward"]:
                awaiting.append(row)
            if len(awaiting) >= limit:
                break
    notes = await cur.list_for_targets([("unit", u) for u in note_units], kinds=[NOTIFICATION_KIND], limit=limit * 2)
    recent = []
    for n in notes:
        if not wall_allows(principal.wall_side, n.get("wall_side") or "public_side"):
            continue
        csid = str(n.get("change_set_id"))
        entry = {**_public(n), "change_set_id": csid, "title": n.get("title"), "author_id": n.get("author_id"),
                 "merged_at": n.get("merged_at"), "web_url": web_url(csid)}
        if versions is not None:
            try:
                cs = versions.get(csid, principal)
            except Exception:  # noqa: BLE001 - not visible to this caller
                cs = None
            if cs is not None:
                entry.update(author_name=cs.author_name, source=cs.source, status=cs.status,
                             reverted_by_change_id=cs.reverted_by_change_id)
        recent.append(entry)
        if len(recent) >= limit:
            break
    return {
        "role": role,
        "suggestions": [_public(s) for s in suggestions],
        "awaiting_approval": awaiting,
        "conflicts": conflicts[:limit],
        "recent_auto_merges": recent,
    }


async def pending_counts(runtime: Any, principal: Principal) -> dict[str, int]:
    """What ``get_context`` reports as waiting: one refresh, the caller's inbox, plus their units' suggestions."""
    principal = decorated(runtime, principal)
    mine = await list_inbox(runtime, principal, role="mine", limit=200)
    out = {
        "suggestions": len(mine["suggestions"]),
        "awaiting_my_approval": sum(c["can_approve"] for c in mine["awaiting_approval"]),
        "conflicts": len(mine["conflicts"]),
    }
    if principal.steward_unit_ids:
        targets = [("unit", u) for u in sorted(principal.steward_unit_ids)]
        store = _store_of(runtime)
        items = await _readable(store, principal, await curation_of(runtime).list_for_targets(targets, kinds=DERIVED_KINDS, limit=200))
        out["suggestions"] += sum(1 for s in items if s["kind"] != "conflict")
        out["conflicts"] += sum(1 for s in items if s["kind"] == "conflict")
    return out


async def authorised_suggestion(runtime: Any, principal: Principal, sid: str) -> dict[str, Any]:
    s = await curation_of(runtime).get(sid)
    if s is None:
        raise NotFoundError("Suggestion not found")
    mine = s["target_type"] == "user" and s["target_id"] == principal.user_id
    stewarded = s["target_type"] == "unit" and s["target_id"] in principal.steward_unit_ids
    if not (mine or stewarded):
        raise NotFoundError("Suggestion not found")
    return s


def notifier(runtime: Any) -> promotions.Notify:
    """Record an inbox notification for the unit's stewards whenever an item auto-merges."""
    cur = curation_of(runtime)
    org = org_of(runtime)

    async def _notify(cs: Any, unit_id: str, kind: str) -> None:
        item = next((i for i in cs.items if i.record_type == "claim"), None)
        rec = (item.after or item.before or {}) if item is not None else {}
        name = org.units[unit_id].name if org is not None and unit_id in org.units else unit_id
        await cur.add_notification(
            fingerprint=f"auto_merged:{cs.change_id}",
            target_id=unit_id,
            payload={
                "summary": f"Auto-merged into {name}: {cs.title}",
                "reason_codes": list(cs.rule_ids),
                "score": 1.0,
                "source_refs": [{"kind": "change_set", "id": cs.change_id}],
                "next_call": {"tool": "decide", "args": {"id": cs.change_id, "decision": "reject"}, "revert": f"POST /api/v1/change-sets/{cs.change_id}/revert"},
                "change_set_id": cs.change_id,
                "title": cs.title,
                "author_id": cs.author_id,
                "kind_of_change": kind,
                "wall_side": (item.wall_side_after if item is not None else None) or rec.get("acl", {}).get("wall_side") or "public_side",
                "merged_at": cs.merged_at,
            },
        )

    return _notify


async def mark_accepted(runtime: Any, principal: Principal, sid: str | None) -> None:
    if not sid:
        return
    try:
        await authorised_suggestion(runtime, principal, sid)
    except NotFoundError:
        return
    await curation_of(runtime).set_status(sid, "accepted")


async def promote_item(
    runtime: Any,
    principal: Principal,
    *,
    source_id: str,
    target_unit: str,
    channel: str,
    statement: str | None,
    rationale: str,
    suggestion_id: str | None = None,
    source: str = "harness",
    predicate: str | None = None,
    evidence_uri: str | None = None,
    source_kind: str | None = None,
) -> dict[str, Any]:
    """Promote a memory or claim one layer up with server-verified corroboration (MCP and REST)."""
    principal = decorated(runtime, principal)
    org = org_of(runtime)
    versions = versions_of(runtime)
    store = _store_of(runtime)
    if org is None:
        raise ValidationError("Promotions need an organisation directory (ECL_ORG_CONFIG)")
    if versions is None:
        raise ValidationError("Version control is not enabled for this runtime")
    unit = org.units.get(target_unit)
    if unit is None:
        raise ValidationError(f"Unknown unit '{target_unit}'")
    kind = source_kind
    memory = None
    if kind in (None, "memory"):
        memory = await store.get_memory(source_id, principal=principal)
        if memory is not None:
            kind = "memory"
    if kind is None:
        kind = "claim"
    if kind == "memory" and memory is None:
        raise NotFoundError("Source memory not found")
    corroborators = 0
    if kind == "memory" and unit.kind == "team" and memory is not None:
        corroborators = await count_corroborators(runtime, principal, memory, statement, target_unit)
    result = await promotions.promote(
        store=store,
        versions=versions,
        org=org,
        principal=principal,
        source_kind=kind,  # type: ignore[arg-type]
        source_id=source_id,
        target_scope_type=unit.kind,
        target_scope_id=target_unit,
        channel=channel,  # type: ignore[arg-type]
        predicate=predicate,
        statement=statement,
        rationale=rationale,
        evidence_uri=evidence_uri,
        source=source,
        suggestion_id=suggestion_id,
        corroborators=corroborators,
        notify=notifier(runtime),
    )
    if result.outcome != "rejected" and planning.get() is None:
        await mark_accepted(runtime, principal, suggestion_id)
    return result.to_dict()  # never the corroborator count: that would let callers probe teammates' notes


async def correct_item(
    runtime: Any,
    principal: Principal,
    *,
    claim_id: str,
    action: str,
    new_statement: str | None = None,
    target_unit: str | None = None,
    rationale: str,
    suggestion_id: str | None = None,
    source: str = "harness",
) -> dict[str, Any]:
    principal = decorated(runtime, principal)
    result = await promotions.propose_correction(
        runtime, principal, claim_id, action, new_statement, target_unit, rationale, source,
        suggestion_id=suggestion_id, notify=notifier(runtime),
    )
    if result.outcome != "rejected":
        await mark_accepted(runtime, principal, suggestion_id)
    return result.to_dict()


async def act_on_suggestion(
    runtime: Any, principal: Principal, id: str, action: str, *, snooze_days: int = SNOOZE_DAYS, source: str = "api"
) -> dict[str, Any]:
    """accept (runs the suggested call), dismiss (persists by fingerprint) or snooze a suggestion."""
    principal = decorated(runtime, principal)
    s = await authorised_suggestion(runtime, principal, id)
    cur = curation_of(runtime)
    if action == "dismiss":
        await cur.set_status(id, "dismissed")
        return {"id": id, "status": "dismissed"}
    if action == "snooze":
        until = (datetime.now(timezone.utc) + timedelta(days=max(1, int(snooze_days)))).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        await cur.set_status(id, "snoozed", snooze_until=until)
        return {"id": id, "status": "snoozed", "snooze_until": until}
    if action != "accept":
        raise ValidationError("action must be accept, dismiss or snooze")
    call = s.get("next_call") or {}
    args = dict(call.get("args") or {})
    result: dict[str, Any] | None = None
    tool = call.get("tool")
    if s["kind"] in ("conflict", "auto_merged") or tool == "read":
        result = None  # acknowledgement only
    elif tool == "promote":
        result = await promote_item(
            runtime, principal, source_id=args["source_id"], target_unit=args["target_unit"], channel=args.get("channel", "fact"),
            # an older suggestion, or its summary, may hold the count of teammates, which only its owner may see
            statement=args.get("statement"), rationale=re.sub(r"^\d+ teammates.*", "", args.get("rationale") or "") or "Durable team knowledge from my notes",
            suggestion_id=id, source=source,
        )
    elif tool == "propose_correction":
        result = await correct_item(
            runtime, principal, claim_id=args["claim_id"], action=args["action"], new_statement=args.get("new_statement"),
            target_unit=args.get("target_unit"), rationale=args.get("rationale") or "Curation suggestion", suggestion_id=id, source=source,
        )
    elif tool == "share_record":
        try:
            # the summary counts teammates, which is for this person's eyes only
            result = await record_service.save_record(runtime, principal, reason="Shared from a suggestion", source=source, **args)
        except ValidationError as exc:
            result = {"outcome": "rejected", "reasons": [exc.message]}
    elif tool == "remember" and args.get("delete"):
        store = _store_of(runtime)
        mem_ref = next((r["id"] for r in s.get("source_refs") or [] if r.get("kind") == "memory"), None)
        deleted = bool(mem_ref) and await store.delete_memory(mem_ref, principal=principal)
        result = {"outcome": "auto_merged" if deleted else "rejected", "deleted": bool(deleted)}
    if result is not None and result.get("outcome") == "rejected":
        return {"id": id, "status": s["status"], "result": result}
    await cur.set_status(id, "accepted")
    return {"id": id, "status": "accepted", **({"result": result} if result is not None else {})}
