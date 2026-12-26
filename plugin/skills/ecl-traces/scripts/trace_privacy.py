"""What may be read from a trace, and what may be shown from it.

Two separate jobs. `refusal` decides whether a whole conversation is set aside before anything is looked for.
`excerpt` cleans the few words of a person that a finding is allowed to carry.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

PUBLIC = "public_side"
UNREADABLE = "unreadable"
MAX_EXCERPT = 200

# Keep in sync with packages/core/context_core/content_checks.py (tests/test_trace_skill.py compares them).
SECRET_PATTERNS: tuple[tuple[str, str], ...] = (
    ("AWS access key id", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("GitHub token", r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,})"),
    ("JWT", r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"),
    ("private key block", r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
    (
        "password assignment",
        r"(?i)\b(?:password|passwd|pwd)\b\s*[=:]\s*[^\s'\"]{3,}|\b(?:password|passwd|pwd)\s*[=:]\s*['\"][^'\"]{3,}['\"]",
    ),
    ("connection string with credentials", r"(?i)\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@]+:[^\s@/]+@[^\s/]+"),
    ("Context Lake API token", r"\becla?_[A-Za-z0-9_-]{16,}"),
    ("OpenAI or Anthropic key", r"\bsk-(?=[A-Za-z0-9_-]{0,200}[a-z])(?=[A-Za-z0-9_-]{0,200}[A-Z])(?=[A-Za-z0-9_-]{0,200}\d)[A-Za-z0-9_-]{20,}"),
    ("Slack token", r"\bxox[abeprs]-\d{6,}-[A-Za-z0-9-]{6,}|\bxapp-\d-[A-Za-z0-9-]{10,}"),
    ("service API key", r"\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{16,}|\bnpm_[A-Za-z0-9]{36}|\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}"),
    ("Hugging Face token", r"\bhf_[A-Za-z0-9]{30,}"),
    ("GitLab token", r"\bglpat-[A-Za-z0-9_-]{20,}"),
    ("Google API key", r"\bAIza[A-Za-z0-9_-]{35}"),
    ("LangSmith key", r"\blsv2_(?:pt|sk)_[A-Za-z0-9_]{20,}"),
    ("Azure key", r"(?i)\b(?:AccountKey|SharedAccessKey)\s*=\s*[A-Za-z0-9+/]{40,}"),
    ("AWS secret key", r"(?i)\baws_?secret_?(?:access_?)?key\b['\"]?\s*[=:]\s*['\"]?[A-Za-z0-9/+]{40}"),
    ("API key or token assignment", r"(?i)\b(?:(?:api|access|secret|client|auth)[ _-]?(?:key|secret|token)|token|secret)\b['\"]?\s*[=:]\s*['\"]?(?=[a-z0-9]{0,200}\d[a-z]+\d)(?=[a-z0-9]{0,200}[a-z]\d+[a-z])[a-z0-9]{20,}|\b(?:client[ _-]?secret|api[ _-]?(?:key|token))\b['\"]?\s*[=:]\s*['\"]?[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"),
    ("bearer token", r"(?i)\bauthorization\b['\"]?\s*[=:]\s*['\"]?bearer\s+[^\s'\"<$]{16,}|\bbearer\s+(?=[a-z_]{0,100}\d)[a-z0-9_]{20,}"),
    ("password in a sentence", r"(?i)\bpassword\s+is\s+['\"]?(?:(?=[a-z]+\d)[a-z][^\s-]{7,}(?!\S)|(?=\S{0,60}\d)(?=\S{0,60}[a-z])(?=\S{0,60}[!@#$%^&*])\S{8,})"),
)
#: Looser forms, for people typing to an assistant. A quote is optional, so here a false alarm costs nothing.
MORE_SECRETS: tuple[tuple[str, str], ...] = (
    ("password", r"(?i)\b(?:password|passwd|pwd|passcode|passphrase)\b(?:\s+is)?\s+\S*[\d!@#$%^&*]\S*"),
    ("key or token", r"(?i)\b(?:api[_ -]?key|secret|token|credential)s?\b\s*(?:[=:]|is\b)\s*\S{4,}"),
    ("key", r"\b(?:sk|pk|rk|lsv2|xox[a-z])[-_][A-Za-z0-9_-]{10,}"),
)
SENSITIVE_PATTERNS: tuple[tuple[str, str], ...] = (
    (
        "leaver",
        r"\b(?:resign(?:s|ed|ing|ation|ations)?|garden[- ]leave|notice period|leaver|leavers|exit interview"
        r"|handed in (?:his|her|their) notice|(?:is|are|was) leaving (?:the (?:firm|company|team|desk"
        r"|business))|leaves? the (?:firm|company) (?:on|at|in|next)|last (?:working )?day (?:at"
        r"|with) the (?:firm|company))\b",
    ),
    (
        "redundancy",
        r"\b(?:redundanc(?:y|ies)|made redundant|lay[- ]?offs?|laid off|reduction in force|headcount (?:cuts?"
        r"|reductions?)|(?:team|staff|headcount|desk|department) restructur\w*"
        r"|restructur\w* (?:of )?(?:the )?(?:team|desk|department|headcount|roles))\b",
    ),
    ("redundancy", r"\bRIFs?\b"),
    (
        "hr_performance",
        r"\b(?:performance (?:review|rating|appraisal|improvement plan|management|issue)s?|disciplinar(?:y"
        r"|ies)|grievances?|misconduct|written warning|final warning|(?:HR|internal|conduct"
        r"|workplace) investigation|under ?performing|underperformer)\b",
    ),
    ("hr_performance", r"\bPIPs?\b"),
    (
        "compensation",
        r"\b(?:salar(?:y|ies)|bonus(?:es)?|deferred comp(?:ensation)?|comp(?:ensation)? (?:package|review"
        r"|band|round|number)s?|pay (?:rise|raise|cut|band|grade|review)s?|carry (?:allocation|points"
        r"|award)s?|carried interest (?:allocation|award|points)s?|equity (?:grant|award)s?)\b",
    ),
    (
        "health",
        r"\b(?:medical (?:leave|condition|appointment|issue|history|record|treatment|note|procedure)s?"
        r"|sick (?:leave|day|note)s?|off sick|signed off sick|mental health|disabilit(?:y|ies)|disabled"
        r"|diagnos(?:is|ed|es)|illness|hospital(?:ised|ized)?|surgery|chemotherapy|therapist|burn-?out)\b",
    ),
    (
        "personal_circumstances",
        r"\b(?:pregnan(?:t|cy)|maternity|paternity|parental leave|bereave(?:d|ment)|passed away|funeral"
        r"|divorc(?:e|ed|ing)|compassionate leave|family emergency|childcare|immigration|visa (?:status"
        r"|sponsorship|application|renewal)|work permit|(?:his|her|their) (?:wife|husband|partner|girlfriend"
        r"|boyfriend))\b",
    ),
    (
        "legal_personal",
        r"\b(?:tribunals?|whistle-?blow(?:er|ers|ing)?|unfair dismissal|constructive dismissal|harass(?:ment"
        r"|ed)|discrimination (?:claim|complaint|case)s?|employment (?:claim|dispute|litigation|lawsuit)s?"
        r"|su(?:ed|ing) (?:him|her|them|the firm))\b",
    ),
    (
        "mnpi",
        r"\b(?:mnpi|material non-?public|inside information|insider information|wall[- ]?cross(?:ed|ing)?"
        r"|over the wall|price[- ]sensitive|restricted list|unannounced (?:deal|acquisition|merger|results"
        r"|transaction|offering)s?)\b",
    ),
    (
        "client_confidential",
        r"\b(?:client[- ]confidential|confidential to the client|side letters?|fee (?:rebate|discount"
        r"|arrangement)s?|(?:client|investor|LP)(?:'s|s'|s)? (?:position|holding|mandate|fee|allocation"
        r"|commitment)s?)\b",
    ),
)
_SECRETS = tuple((label, re.compile(rx)) for label, rx in (*SECRET_PATTERNS, *MORE_SECRETS))
_SENSITIVE = tuple((cat, re.compile(rx, 0 if rx in (r"\bRIFs?\b", r"\bPIPs?\b") else re.I)) for cat, rx in SENSITIVE_PATTERNS)

#: A conversation that touches one of these anywhere is not used at all, not only its excerpt.
WHOLE_CONVERSATION = {"mnpi", "client_confidential"}


def secrets_in(text: str) -> list[str]:
    return [label for label, pat in _SECRETS if pat.search(text)]


def sensitive_in(text: str) -> set[str]:
    return {cat for cat, pat in _SENSITIVE if pat.search(text)}


# ---------------------------------------------------------------- information barrier

_PRIVATE_NAMES = {"private", "private_side", "above_the_wall"}
_SIDE_KEY = re.compile(r"(?i)(?:^|[^a-z])wall[\s_-]*side$")
_SIDE_TAG = re.compile(r"(?i)(?:^|[^a-z])wall[\s_-]*side\s*[:=]\s*(.*)$")
# How the lake writes a wall side: as a value, in JSON (escaped or not), and in the heading of a page.
_PRIVATE_VALUE = re.compile(r"(?i)private_side|above_the_wall")
_SIDE_IN_TEXT = re.compile(r"""wall_side(?:\\*["'])?\s*[:=]\s*(?:\\*["'])?([A-Za-z_ -]+)""")
_SIDE_LABEL = re.compile(r"(?i)\b(?:Private side|Above the wall) view(?![a-z])")  # the heading of a wiki page


def normal_side(value: Any) -> str:
    """`public`, `public_side` and `Public side` are the same. Anything else is kept, and is not public."""
    side = re.sub(r"[\s-]+", "_", str(value).strip().lower()).strip("_")
    return PUBLIC if side in ("public", PUBLIC) else (side or UNREADABLE)


def side_marks(attributes: dict[str, Any], tags: list[Any] | None = None) -> set[str]:
    """Every wall side written on one span: in any attribute called `wall_side` (however prefixed or spelt), and in tags."""
    marks: set[str] = set()

    def look(value: Any, depth: int = 0) -> None:
        if isinstance(value, str) and re.search(r"(?i)wall[\s_-]*side", value) and value.lstrip()[:1] in ("{", "["):
            try:
                value = json.loads(value)
            except (ValueError, RecursionError):
                marks.add(UNREADABLE)
                return
        if depth > 8:
            return
        if isinstance(value, dict):
            for key, inner in value.items():
                if _SIDE_KEY.search(str(key)):
                    marks.update(normal_side(v) for v in (inner if isinstance(inner, list) else [inner]))
                else:
                    look(inner, depth + 1)
        elif isinstance(value, list):
            for inner in value:
                look(inner, depth + 1)

    look(attributes)
    for tag in tags or []:
        m = _SIDE_TAG.search(str(tag))
        side = normal_side(m.group(1) if m else re.split(r"[:=]", str(tag))[-1])
        if m or side in _PRIVATE_NAMES:
            marks.add(side)
    return marks


def shows_private(text: str, standing: bool = False) -> bool:
    """Whether a text shows content from the private side or above the wall.

    Standing instructions may name the sides in order to explain them, so there only a stated side counts.
    """
    if _SIDE_LABEL.search(text) or (not standing and _PRIVATE_VALUE.search(text)):
        return True
    return any(normal_side(m.group(1)) != PUBLIC for m in _SIDE_IN_TEXT.finditer(text))


def refusal(
    marks: set[str], source_is_public: bool, content: Iterable[str] = (), standing: Iterable[str] = ()
) -> str | None:
    """Why a conversation may not be used, or None. Anything unclear is refused.

    `content` is all text in it. `standing` is what an agent is told every time: system instructions, the lake's
    briefing, tool descriptions. Those name sensitive topics in order to forbid them, so they are checked for a
    stated wall side only. Both are empty while only the marks are known, before any content has been asked for.
    """
    content = list(content)
    if marks - {PUBLIC, UNREADABLE}:
        return "private"
    if any(map(shows_private, content)) or any(shows_private(text, standing=True) for text in standing):
        return "private"
    if UNREADABLE in marks:
        return "unreadable"
    if not marks and not source_is_public:
        return "unmarked"
    if any(sensitive_in(text) & WHOLE_CONVERSATION for text in content):
        return "sensitive"
    return None


# ---------------------------------------------------------------- what a finding may show

#: Things whose value keeps changing. The lake records where to get them, never what they were.
MEASURES = (
    "nav", "aum", "assets under management", "performance", "returns", "attribution", "irr", "tvpi", "dpi", "moic",
    "price", "prices", "spread", "spreads", "yield", "yields", "exposure", "exposures", "leverage", "headroom",
    "market value", "fx rate", "interest rate", "benchmark level", "cash position", "cash balance", "holdings",
    "drawdown", "default rate",
)
_MEASURE = re.compile(r"(?<![a-z])(?:" + "|".join(sorted(map(re.escape, MEASURES), key=len, reverse=True)) + r")(?![a-z])")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
_PHONE = re.compile(r"(?<!\w)\+?\d[\d\s().-]{8,}\d(?!\w)")
_LONG_ID = re.compile(r"\b(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{16,}\b")
_TITLED_NAME = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr|Prof|Sir)\.?\s+[A-Z][\w'-]+(?:\s+[A-Z][\w'-]+)?")
_HANDLE = re.compile(r"(?<!\w)@\w[\w.-]*")
_NUM = r"\d(?:[\d,.]*\d)?"
_FIGURE = re.compile(
    rf"(?i)[£$€¥]\s?{_NUM}(?:\s?(?:bn|billion|mm|mn|m|million|k|thousand)\b)?"
    rf"|\b{_NUM}\s?(?:%|(?:bps?|basis points|percent|per cent|bn|billion|mm|mn|m|million|k|thousand|x|usd|eur|gbp|chf|jpy)\b)"
    rf"|\b(?:usd|eur|gbp|chf|jpy)\s?{_NUM}"
    r"|\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b|\b\d+\.\d+\b|\b\d{5,}\b"
)
# Conventions and dates are worth quoting: ACT/360, 30/360, T+2, Q3, 2026. Every other number is masked.
_NUMBER_OR_CONVENTION = re.compile(rf"(?i)(?P<keep>\b(?:act|30E?|actual)/\d{{3}}\b|\bT\+\d\b|\bQ[1-4]\b|\b20\d\d\b)|{_NUM}")
_MARKUP = re.compile(r"[`*#<>\[\]{}|\\]+")


def words_of(name: str) -> str:
    """`getFundNAV` and `get_fund_nav` as plain lower-case words."""
    split = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)
    return re.sub(r"[^a-z0-9]+", " ", split.lower()).strip()


def measures_in(text: str) -> set[str]:
    return set(_MEASURE.findall(words_of(text)))


def excerpt(text: str, people: set[str] = frozenset()) -> str | None:
    """A short, cleaned quote, or None when the text may not be quoted at all."""
    if secrets_in(text) or sensitive_in(text):
        return None
    for person in sorted((p for p in people if len(p) > 2), key=len, reverse=True):
        text = re.sub(re.escape(person), "(person)", text, flags=re.I)
    for pattern, mask in ((_EMAIL, "(email)"), (_URL, "(link)"), (_HANDLE, "(person)"), (_TITLED_NAME, "(person)"),
                          (_PHONE, "(number)"), (_LONG_ID, "(id)"), (_FIGURE, "(figure)")):
        text = pattern.sub(mask, text)
    text = _NUMBER_OR_CONVENTION.sub(lambda m: m.group("keep") or "(figure)", text)
    text = " ".join(_MARKUP.sub(" ", text).split())
    return text if len(text) <= MAX_EXCERPT else text[: MAX_EXCERPT - 1].rsplit(" ", 1)[0] + "…"


def plain_name(value: Any, people: set[str] = frozenset()) -> str | None:
    """A tool, argument, workflow or page name from a trace, or None when it is not shaped like a name.

    Anyone who can write a trace chooses these, so a sentence is never passed on as if it were a name.
    """
    name = str(value).strip()
    if not re.fullmatch(r"[A-Za-z_][\w.:/-]{0,79}", name) or re.search(r"\d{5}|://", name):
        return None
    plain = words_of(name)
    if secrets_in(name) or sensitive_in(name) or sensitive_in(plain) or any(len(p) > 2 and p.lower() in name.lower() for p in people):
        return None
    return name


def plain_names(values: Iterable[Any], most: int = 10) -> list[str]:
    return sorted({name for name in map(plain_name, values) if name})[:most]
