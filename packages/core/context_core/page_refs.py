"""References to exact lines of a page, so an assistant reads the lines it needs and nothing else.

Two forms, both accepted by the MCP `read` tool:

- ``issuer:harbourline@3f9c21ab#L24-L26``: lines 24 to 26 of that version of the page. When the page
  has changed since, the reader is told, because the lines may have moved.
- ``issuer:harbourline#clm-0123``: wherever that claim sits on the page now. Links between pages use
  this form, so they stay right when the other page changes.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

#: The most lines `read` returns in one go. Longer pages come back as their contents plus their first lines.
MAX_LINES = 200
#: Lines shown either side of a referenced statement, enough to see its section and neighbours.
CONTEXT_LINES = 3

_REF = re.compile(r"^(?P<id>[^#]+?)(?:@(?P<version>[0-9a-f]{8}))?#(?:L(?P<start>\d{1,7})(?:-L?(?P<end>\d{1,7}))?|(?P<claim>[^#\s]+))$")
_RANGE = re.compile(r"^L?(\d{1,7})(?:\s*-\s*L?(\d{1,7}))?$")


@dataclass(frozen=True)
class Section:
    """One entry of a page's contents: a heading, the lines it covers and a hint of what is there."""

    title: str
    start: int
    end: int
    count: int = 0
    about: str = ""


@dataclass(frozen=True)
class PageText:
    """A page as numbered lines, with its contents and the lines each claim is stated on."""

    lines: list[str]
    contents: list[Section] = field(default_factory=list)
    claims: dict[str, tuple[int, int]] = field(default_factory=dict)
    version: str = ""

    @property
    def markdown(self) -> str:
        return "\n".join(self.lines) + "\n"


@dataclass(frozen=True)
class Ref:
    """A parsed reference. ``start`` or ``claim_id`` is set, never both."""

    id: str
    version: str | None = None
    start: int | None = None
    end: int | None = None
    claim_id: str | None = None


def text_version(lines: Iterable[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:8]


def plain_text(markdown: str) -> PageText:
    """A memory, claim or other short item as numbered lines."""
    lines = markdown.removesuffix("\n").split("\n")
    return PageText(lines=lines, version=text_version(lines))


def markdown_text(markdown: str) -> PageText:
    """A guide someone wrote, with its own top-level headings as the contents."""
    text = plain_text(markdown)
    starts, fenced = [], False
    for n, line in enumerate(text.lines, 1):
        if line.startswith("```"):
            fenced = not fenced
        elif line.startswith("## ") and not fenced:
            starts.append((n, line[3:].strip()))
    ends = [n - 1 for n, _ in starts[1:]] + [len(text.lines)]
    contents = [
        Section(title, start, end, sum(bool(ln.strip()) for ln in text.lines[start:end]))
        for (start, title), end in zip(starts, ends, strict=False)
    ]
    return PageText(lines=text.lines, contents=contents, version=text.version)


def format_ref(ident: str, version: str, start: int, end: int) -> str:
    return f"{ident}@{version}#L{start}" + (f"-L{end}" if end != start else "")


def parse_ref(text: str) -> Ref | None:
    """The parts of a reference, or None when the text is a plain id."""
    m = _REF.match(text.strip())
    if m is None:
        return None
    start = int(m["start"]) if m["start"] else None
    end = int(m["end"]) if m["end"] else start
    return Ref(id=m["id"], version=m["version"], start=start, end=end, claim_id=m["claim"])


def parse_range(text: str) -> tuple[int, int] | None:
    """``"20-60"``, ``"L20-L60"`` or ``"20"`` as (first, last), or None when it is not a range."""
    m = _RANGE.match(text.strip())
    if m is None:
        return None
    return int(m[1]), int(m[2] or m[1])


def excerpt(page: PageText, start: int, end: int, *, context: int = 0) -> dict[str, Any]:
    """The asked-for lines, clamped to the page and to MAX_LINES, with where they sit in it."""
    total = len(page.lines)
    first = min(max(1, start - context), total)
    last = max(first, min(end + context, total, first + MAX_LINES - 1))
    return {
        "markdown": "\n".join(page.lines[first - 1 : last]) + "\n",
        "lines": {"start": first, "end": last, "total": total},
    }
