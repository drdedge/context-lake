"""Spots figures that keep changing, such as fund AUM or performance, so the lake never stores them.

The lake says where a figure lives, who owns it and how to get it. The value itself would be wrong by the
next run, so it is refused and the writer is pointed to the source instead.

Standard library only, on purpose: scripts outside the lake can copy or import this file.
"""

from __future__ import annotations

import re

#: What people call a changing figure -> the patterns that name it.
MEASURES: dict[str, str] = {
    "AUM": r"aum|assets under management|(?:fund|strategy|portfolio) size|size of the (?:fund|strategy|portfolio)",
    "NAV": r"navs?|net asset values?",
    "performance": r"(?:investment |fund |portfolio |net |gross )?performance(?! fees?\b)",
    "return": r"(?:total |net |gross |annualised |annualized )?(?:returns?|returned)",
    "IRR": r"irrs?",
    "multiple": r"moics?|tvpi|dpi|rvpi",
    "attribution": r"attribution",
    "yield": r"(?:portfolio |running )?yields?(?: to (?:maturity|worst|call))?|ytm|ytw",
    "spread": r"(?:credit |discount )?spreads?|discount margin",
    "price": r"prices?|market values?|fair values?|mark-to-market|marks",
    "exposure": r"(?:net |gross )?exposures?",
    "leverage": r"(?:net |gross )?leverage",
    "P&L": r"p&l|pnl|profit and loss",
    "cash balance": r"cash balances?|dry powder|undrawn commitments?|cash position",
    "default rate": r"default rates?|loss rates?|recovery rates?",
    "volatility": r"volatility|tracking error|sharpe(?: ratio)?|alpha|value at risk|var",
    "headcount": r"headcount|number of (?:employees|clients|positions|loans|investors)",
}

_MONEY = r"(?:[$£€¥]|\b(?:usd|gbp|eur|jpy|chf)\s?)\s?\d[\d,]*(?:\.\d+)?\s?(?:k|m|mm|mn|bn|b|tn|thousand|million|billion|trillion)?\b"
_RATIO = r"[-+]?\d[\d,]*(?:\.\d+)?\s?(?:%|(?:bps?|basis points|per ?cent|pct)\b)"
_WITH_UNIT = r"[-+]?\d[\d,]*(?:\.\d+)?\s?(?:%|(?:bps?|basis points|per ?cent|pct|x|mm|mn|bn|tn|million|billion|trillion|m|k|usd|gbp|eur)\b)"
_LARGE = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?\b|\b\d{5,}(?:\.\d+)?\b"
_VALUE = rf"(?:{_MONEY}|{_WITH_UNIT}|{_LARGE})"
_PLAIN = r"[-+]?\d+\.\d+\b"
_VERB = (
    r"(?:\bis\b|\bwas\b|\bare\b|\bwere\b|=|:|\bstands? at\b|\bstood at\b|\bcame in at\b|\breached\b|\bhit\b|\btotal(?:s|led|ed)\b"
    r"|\b(?:rose|fell|grew|dropped|increased|decreased)(?: to| by)?\b|\breturned\b|\bof\b|\bat\b)"
)
_HEDGE = r"(?:\s+(?:about|around|approximately|roughly|circa|currently|now|just|over|under|nearly|c\.))*"
#: "3% of NAV" sizes something else against the fund; it is not the fund's NAV.
_NOT_A_SHARE = rf"(?!{_RATIO}\s+of\b)"


def _pattern(name: str, words: str) -> re.Pattern[str]:
    before = _NOT_A_SHARE if name in ("AUM", "NAV") else ""
    return re.compile(
        rf"\b(?:{words})\b[^.;\n]{{0,60}}?{_VERB}{_HEDGE}\s*{_VALUE}"  # AUM of the fund is $4.2bn
        rf"|\b(?:{words})(?:\s+(?:per|of|for)\s+[\w ]{{1,30}}?)?\s*(?:\([^)\n]{{0,30}}\))?\s*(?:\bis\b|\bwas\b|=|:|\bof\b)\s*{_PLAIN}"  # NAV: 1.043
        rf"|\b(?:{words})\s+{_VALUE}"  # AUM $4.2bn
        rf"|{before}(?<![\d.,]){_VALUE}\s+(?:of |in |net |gross )*(?:{words})\b",  # $4.2bn of AUM
        re.I,
    )


_PATTERNS = {name: _pattern(name, words) for name, words in MEASURES.items()}
_MORE = {
    "cash balance": rf"\bcash(?: on hand| in hand)?\s*(?:\bis\b|\bwas\b|=|:|\bstands? at\b|\bstood at\b){_HEDGE}\s*{_MONEY}",
    "performance": rf"\b(?:up|down)\s+(?:by\s+)?{_RATIO}\s+(?:ytd|qtd|mtd|(?:year|quarter|month) to date|this (?:year|quarter|month)|on the (?:year|quarter|month))\b"
    rf"|\b(?:fund|portfolio|strategy|composite|book)\b[^.;\n]{{0,30}}?\b(?:is|was|are|were|ended|finished|closed)\s+(?:\w+\s+){{0,2}}?(?:up|down)\s+(?:by\s+)?{_RATIO}",
}
_EXTRA = {name: re.compile(words, re.I) for name, words in _MORE.items()}

#: A limit or target is lasting knowledge: "leverage must stay below 6x" is a rule, not a reading.
_LIMIT = re.compile(
    r"\b(?:limits?|caps?|capped|max(?:imum)?|min(?:imum)?|targets?|thresholds?|covenants?|tolerances?|hurdles?|floors?|ceilings?"
    r"|triggers?|exceeds?|must|round(?:ed)?|format|decimals?|e\.g\.|for example)\b",
    re.I,
)
#: Words that make it a condition, a contract term or a fact fixed at a date. Often lasting, so a person decides.
_TERM = re.compile(
    r"\b(?:if|when(?:ever)?|unless|should|shall|may not|cannot|needs?|requires?|sign-?off|escalat\w+|breach\w*|fees?|coupon|tranche"
    r"|sofr|sonia|euribor|libor|at clos(?:e|ing)|at signing|(?:credit|loan|facility) agreement|term sheet|indenture|documents?)\b",
    re.I,
)
#: A current reading, whatever else the sentence says: "our target is $5bn and we are at $4.2bn".
_READING = re.compile(
    rf"\b(?:we are|we're|now|currently|today|latest)\b(?:\s+(?:is|at|about|around|roughly|stands? at))*\s*{_VALUE}", re.I
)
#: The limit itself has moved: "the leverage covenant is now 6x".
_LIMIT_NOW = re.compile(rf"(?:{_LIMIT.pattern})(?:\s+(?!and\b|but\b|while\b|though\b)\w+){{0,2}}?\s+(?:{_READING.pattern})", re.I)
#: The size of the fund itself is a reading even beside a contract term, unless it is a condition or a dated event.
_FUND_SIZE = ("AUM", "NAV")
_CONDITION = re.compile(r"\b(?:if|when(?:ever)?|unless|once)\b[^,;]*$", re.I)
_FIXED = re.compile(r"\b(?:final|first|initial) clos(?:e|ing)\b|\bat (?:launch|inception)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.;!?])\s+|\n+")


def _look(text: str | None) -> tuple[list[str], list[str]]:
    sure: list[str] = []
    unsure: list[str] = []
    for sentence in _SENTENCE.split((text or "").replace("_", " ")):
        if not any(ch.isdigit() for ch in sentence):
            continue
        names = [n for n in MEASURES if _PATTERNS[n].search(sentence) or (n in _EXTRA and _EXTRA[n].search(sentence))]
        reading = _READING.search(sentence) and not _LIMIT_NOW.search(sentence)
        limit, term = _LIMIT.search(sentence), _TERM.search(sentence)
        for name in names:
            if reading:
                sure.append(name)
            elif name in _FUND_SIZE:
                found = _PATTERNS[name].search(sentence)
                lasting = limit or _FIXED.search(sentence) or (found and _CONDITION.search(sentence[: found.start()]))
                (unsure if lasting else sure).append(name)
            elif not limit:
                (unsure if term else sure).append(name)
    return list(dict.fromkeys(sure)), list(dict.fromkeys(n for n in unsure if n not in sure))


def find_moving_numbers(text: str | None) -> list[str]:
    """The measures ``text`` gives a current value for (empty means none). Never returns the value."""
    return _look(text)[0]


def maybe_moving_numbers(text: str | None) -> list[str]:
    """Measures with a value that could be a lasting term or a passing reading. Warn about these, never refuse."""
    return _look(text)[1]
