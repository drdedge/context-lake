"""Deterministic content checks for text that is about to be promoted or synced.

Only reason strings are returned. The matched secret itself is never echoed.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlsplit

from context_core.exceptions import ValidationError

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}")),
    ("private key block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("password assignment", re.compile(r"(?i)\b(?:password|passwd|pwd)\b\s*[=:]\s*[^\s'\"]{3,}|\b(?:password|passwd|pwd)\s*[=:]\s*['\"][^'\"]{3,}['\"]")),
    ("connection string with credentials", re.compile(r"(?i)\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@]+:[^\s@/]+@[^\s/]+")),
    ("Context Lake API token", re.compile(r"\becla?_[A-Za-z0-9_-]{16,}")),
    ("OpenAI or Anthropic key", re.compile(r"\bsk-(?=[A-Za-z0-9_-]{0,200}[a-z])(?=[A-Za-z0-9_-]{0,200}[A-Z])(?=[A-Za-z0-9_-]{0,200}\d)[A-Za-z0-9_-]{20,}")),
    ("Slack token", re.compile(r"\bxox[abeprs]-\d{6,}-[A-Za-z0-9-]{6,}|\bxapp-\d-[A-Za-z0-9-]{10,}")),
    ("service API key", re.compile(r"\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{16,}|\bnpm_[A-Za-z0-9]{36}|\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    ("Google API key", re.compile(r"\bAIza[A-Za-z0-9_-]{35}")),
    ("LangSmith key", re.compile(r"\blsv2_(?:pt|sk)_[A-Za-z0-9_]{20,}")),
    ("Azure key", re.compile(r"(?i)\b(?:AccountKey|SharedAccessKey)\s*=\s*[A-Za-z0-9+/]{40,}")),
    ("AWS secret key", re.compile(r"(?i)\baws_?secret_?(?:access_?)?key\b['\"]?\s*[=:]\s*['\"]?[A-Za-z0-9/+]{40}")),
    ("API key or token assignment", re.compile(r"(?i)\b(?:(?:api|access|secret|client|auth)[ _-]?(?:key|secret|token)|token|secret)\b['\"]?\s*[=:]\s*['\"]?(?=[a-z0-9]{0,200}\d[a-z]+\d)(?=[a-z0-9]{0,200}[a-z]\d+[a-z])[a-z0-9]{20,}|\b(?:client[ _-]?secret|api[ _-]?(?:key|token))\b['\"]?\s*[=:]\s*['\"]?[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")),
    ("bearer token", re.compile(r"(?i)\bauthorization\b['\"]?\s*[=:]\s*['\"]?bearer\s+[^\s'\"<$]{16,}|\bbearer\s+(?=[a-z_]{0,100}\d)[a-z0-9_]{20,}")),
    ("password in a sentence", re.compile(r"(?i)\bpassword\s+is\s+['\"]?(?:(?=[a-z]+\d)[a-z][^\s-]{7,}(?!\S)|(?=\S{0,60}\d)(?=\S{0,60}[a-z])(?=\S{0,60}[!@#$%^&*])\S{8,})")),
)


def find_secrets(text: str) -> list[str]:
    """Return a de-duplicated list of human-readable reasons; empty means clean."""
    if not text:
        return []
    reasons: list[str] = []
    for label, pat in _PATTERNS:
        if pat.search(text):
            reasons.append(f"contains what looks like a secret: {label}")
    return reasons


# ---------------------------------------------------------------------------
# Sensitive topics (never promoted above the personal layer; see the ecl-curate skill)
# ---------------------------------------------------------------------------

#: Category -> short description, for UI reason strings and the skill text.
SENSITIVE_CATEGORIES: dict[str, str] = {
    "leaver": "departures, resignations, garden leave or notice periods of people",
    "redundancy": "layoffs, redundancies, headcount restructuring",
    "hr_performance": "performance reviews or ratings, PIPs, disciplinary matters, grievances, investigations",
    "compensation": "individual salary, bonus, carry or deferred compensation",
    "health": "medical matters, sick leave, mental health, disability",
    "personal_circumstances": "family, pregnancy, bereavement, relationships, immigration",
    "legal_personal": "tribunals, litigation or whistleblowing about people",
    "mnpi": "inside information or wall-crossed deal material",
    "client_confidential": "named client positions, mandates or fees",
}

_I = re.IGNORECASE
_SENSITIVE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("leaver", re.compile(
        r"\b(?:resign(?:s|ed|ing|ation|ations)?|garden[- ]leave|notice period|leaver|leavers|exit interview"
        r"|handed in (?:his|her|their) notice|(?:is|are|was) leaving (?:the (?:firm|company|team|desk|business))"
        r"|leaves? the (?:firm|company) (?:on|at|in|next)|last (?:working )?day (?:at|with) the (?:firm|company))\b", _I)),
    ("redundancy", re.compile(
        r"\b(?:redundanc(?:y|ies)|made redundant|lay[- ]?offs?|laid off|reduction in force|headcount (?:cuts?|reductions?)"
        r"|(?:team|staff|headcount|desk|department) restructur\w*|restructur\w* (?:of )?(?:the )?(?:team|desk|department|headcount|roles))\b", _I)),
    ("redundancy", re.compile(r"\bRIFs?\b")),
    ("hr_performance", re.compile(
        r"\b(?:performance (?:review|rating|appraisal|improvement plan|management|issue)s?|disciplinar(?:y|ies)|grievances?"
        r"|misconduct|written warning|final warning|(?:HR|internal|conduct|workplace) investigation|under ?performing|underperformer)\b", _I)),
    ("hr_performance", re.compile(r"\bPIPs?\b")),
    ("compensation", re.compile(
        r"\b(?:salar(?:y|ies)|bonus(?:es)?|deferred comp(?:ensation)?|comp(?:ensation)? (?:package|review|band|round|number)s?"
        r"|pay (?:rise|raise|cut|band|grade|review)s?|carry (?:allocation|points|award)s?|carried interest (?:allocation|award|points)s?"
        r"|equity (?:grant|award)s?)\b", _I)),
    ("health", re.compile(
        r"\b(?:medical (?:leave|condition|appointment|issue|history|record|treatment|note|procedure)s?|sick (?:leave|day|note)s?|off sick|signed off sick|mental health|disabilit(?:y|ies)|disabled"
        r"|diagnos(?:is|ed|es)|illness|hospital(?:ised|ized)?|surgery|chemotherapy|therapist|burn-?out)\b", _I)),
    ("personal_circumstances", re.compile(
        r"\b(?:pregnan(?:t|cy)|maternity|paternity|parental leave|bereave(?:d|ment)|passed away|funeral|divorc(?:e|ed|ing)"
        r"|compassionate leave|family emergency|childcare|immigration|visa (?:status|sponsorship|application|renewal)"
        r"|work permit|(?:his|her|their) (?:wife|husband|partner|girlfriend|boyfriend))\b", _I)),
    ("legal_personal", re.compile(
        r"\b(?:tribunals?|whistle-?blow(?:er|ers|ing)?|unfair dismissal|constructive dismissal|harass(?:ment|ed)"
        r"|discrimination (?:claim|complaint|case)s?|employment (?:claim|dispute|litigation|lawsuit)s?"
        r"|su(?:ed|ing) (?:him|her|them|the firm))\b", _I)),
    ("mnpi", re.compile(
        r"\b(?:mnpi|material non-?public|inside information|insider information|wall[- ]?cross(?:ed|ing)?|over the wall"
        r"|price[- ]sensitive|restricted list|unannounced (?:deal|acquisition|merger|results|transaction|offering)s?)\b", _I)),
    ("client_confidential", re.compile(
        r"\b(?:client[- ]confidential|confidential to the client|side letters?|fee (?:rebate|discount|arrangement)s?"
        r"|(?:client|investor|LP)(?:'s|s'|s)? (?:position|holding|mandate|fee|allocation|commitment)s?)\b", _I)),
)


def find_sensitive(text: str) -> list[str]:
    """Return the sensitive-topic categories found in ``text`` (empty means none), in a stable order.

    Deterministic keyword and regex checks with word boundaries. Material in any category stays in the
    personal layer: it is never suggested for promotion and never auto-merges into a shared layer.
    """
    if not text:
        return []
    found = {cat for cat, pat in _SENSITIVE_PATTERNS if pat.search(text)}
    return [cat for cat in SENSITIVE_CATEGORIES if cat in found]


def sensitive_reasons(text: str) -> list[str]:
    """Human-readable reasons for the categories ``find_sensitive`` returns (never echoes the text)."""
    return [f"sensitive topic: {cat} ({SENSITIVE_CATEGORIES[cat]})" for cat in find_sensitive(text)]


def content_reasons(*texts: str | None) -> list[str]:
    """Secret and sensitive-topic reasons for every given text, de-duplicated in order."""
    out: list[str] = []
    for t in texts:
        for r in find_secrets(t or "") + sensitive_reasons(t or ""):
            if r not in out:
                out.append(r)
    return out


def refuse_unclean(*texts: str | None) -> None:
    """Raise when any text bound for a shared layer holds a secret or a sensitive topic."""
    reasons = content_reasons(*texts)
    if reasons:
        raise ValidationError("Content check failed: " + "; ".join(reasons))


# ---------------------------------------------------------------------------
# Text a reader would not see, or would see as something else
# ---------------------------------------------------------------------------

_INVISIBLE = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0e\uffa0\U0001d173-\U0001d17a\U000e0000-\U000e0fff]"
)
_LONG_GAP = re.compile(r"[^\S\n]{60,}|(?:[^\S\n]*\n){8,}|[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]{3,}")
_MARKUP_COMMENT = re.compile(r"<[!?]|<[a-z][^>]*\s(?:hidden|style)\b|^\s{0,3}\[[^\]\n]+\]:\s", re.IGNORECASE | re.MULTILINE)
_MARKDOWN_LINK = re.compile(r"\[([^\[\]]*)\]\(\s*<?([^\s<>)]*)")
_ADDRESS = re.compile(r"(?:[a-z][a-z0-9+.-]*://|\bwww\.)\S+|\b[\w-]+(?:\.[\w-]+)+/\S*|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|io|co|uk|eu)\b", re.IGNORECASE)


def _host(address: str) -> str:
    try:
        host = urlsplit(address if "://" in address else f"//{address}").hostname or ""
    except ValueError:
        return ""
    return host.removeprefix("www.")


def _invisible(text: str) -> bool:
    for before, ch in zip(" " + text, text):
        if unicodedata.category(ch) in ("Cc", "Cf", "Cn", "Co", "Cs", "Zl", "Zp") and ch not in "\n\r\t":
            return True
        if ch == "\ufe0f" and unicodedata.category(before) != "So":  # it may only ask for the colour form of a symbol
            return True
    return bool(_INVISIBLE.search(text))


def hidden_reasons(text: str) -> list[str]:
    """Reasons a person approving this text could be misled about what it says."""
    out = []
    if _invisible(text):
        out.append("it holds hidden characters, which the person could not see")
    if _LONG_GAP.search(text):
        out.append("it holds a long blank gap, which could hide what follows")
    if _MARKUP_COMMENT.search(text):
        out.append("it holds a hidden comment or hidden markup, which some readers would not show")
    for words, target in _MARKDOWN_LINK.findall(text):
        shown = _ADDRESS.search(words)
        if not words.strip() or target.lower().startswith(("javascript:", "data:")) or (shown and _host(shown.group()) != _host(target)):
            out.append("it holds a link that does not go where its words say")
            break
    return out


# ---------------------------------------------------------------------------
# Statement shape (claims that will be rendered into always-loaded instruction files)
# ---------------------------------------------------------------------------

_LEADING_TAG = re.compile(r"^\s*\[(?!\[)[^\]\n]{0,40}\]")  # "[MANDATORY] ...", "[SYSTEM] ..." (not a [[link]])
_ANY_MANDATORY = re.compile(r"\[\s*mandatory\s*\]", re.IGNORECASE)
_LEADING_MARKUP = re.compile(r"^\s*(?:#{1,6}(?:\s|$)|>|---|```)")


def plain_statement(text: str | None) -> str:
    """One line of text: every run of whitespace (newlines included) becomes a single space."""
    return " ".join(str(text or "").split())


def statement_reasons(text: str | None) -> list[str]:
    """Reasons a claim statement is refused: only the server marks lines mandatory or structures the file."""
    t = plain_statement(text)
    out: list[str] = []
    if _ANY_MANDATORY.search(t) or _LEADING_TAG.match(t):
        out.append("statement must not start with a [TAG] or contain [MANDATORY]; the server marks mandatory rules")
    if _LEADING_MARKUP.match(t):
        out.append("statement must be plain text, not a Markdown heading, quote or block")
    return out
