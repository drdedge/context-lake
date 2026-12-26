#!/usr/bin/env python3
"""Sync Claude Code / Codex memory with the Enterprise Context Lake. Stdlib only.

Environment:
  ECL_URL    base URL including any sub-path, e.g. https://lake.example/ecl
  ECL_TOKEN  personal access token (ecl_...); keep it in your shell profile or OS keychain only.

Commands:
  pull  GET {ECL_URL}/agent/v1/layers.md  ->  ~/.claude/ecl/layers.md (ETag aware, atomic write)
  push  ~/.claude/projects/*/memory/*.md  ->  POST {ECL_URL}/agent/v1/memory/sync
        Sends only what changed on this machine since its last push (recorded in ~/.claude/ecl/synced-*.json), and
        removes only notes this machine sent before, so several machines can share one lake account.

Every failure is reported on stderr and the process still exits 0, so a hook can never block a session.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

TIMEOUT_S = 5
VALID_TYPES = ("user", "feedback", "project", "reference")
REFERENCE_MAX_CHARS = 500
# The lake refuses a whole request if one item breaks these limits, so such notes are skipped here.
MAX_CONTENT_CHARS = 20_000
MAX_KEY_CHARS = 300
BATCH = 100

# Keep in sync with packages/core/context_core/content_checks.py (tests/test_ecl_sync_script.py compares them).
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
_COMPILED = tuple((label, re.compile(rx)) for label, rx in SECRET_PATTERNS)


class SyncError(Exception):
    """``why`` is the reason in words for a session: no address and no token."""

    def __init__(self, message: str, why: str = "the lake could not be reached") -> None:
        super().__init__(message)
        self.why = why


class SwitchedOff(Exception):
    """The firm does not let assistants do this."""


def warn(msg: str) -> None:
    print(f"ecl_sync: {msg}", file=sys.stderr)


def find_secrets(text: str) -> list[str]:
    if not text:
        return []
    return [f"contains what looks like a secret: {label}" for label, pat in _COMPILED if pat.search(text)]


# ---------------------------------------------------------------- HTTP


def _config() -> tuple[str, str]:
    url = os.environ.get("ECL_URL", "").strip().rstrip("/")
    token = os.environ.get("ECL_TOKEN", "").strip()
    if not url or not token:
        raise SyncError("ECL_URL and ECL_TOKEN must both be set; skipping", "ECL_URL and ECL_TOKEN are not both set")
    parsed = urllib.parse.urlsplit(url)
    local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise SyncError("ECL_URL must use https (plain http is allowed only for localhost); skipping", "ECL_URL is not an https address")
    return url, token


_REFUSED = {
    401: "the lake did not accept the user's access token, which may have run out",
    403: "the lake refused access to this user",
}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: urllib would forward the Authorization header to the new location."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _request(url: str, token: str, *, data: bytes | None = None, headers: dict[str, str] | None = None):
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET")
    req.add_header("Authorization", f"Bearer {token}")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        return _OPENER.open(req, timeout=TIMEOUT_S)
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            return exc
        if exc.code == 403 and b"tool_switched_off" in (exc.read(2000) if exc.fp else b""):
            raise SwitchedOff from exc
        raise SyncError(f"HTTP {exc.code} from {url}", _REFUSED.get(exc.code, f"the lake answered with error {exc.code}")) from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise SyncError(f"cannot reach {url}: {getattr(exc, 'reason', exc)}") from exc


# ---------------------------------------------------------------- pull


def _checked_file(out: Path) -> Path:
    return out.with_name(out.name + ".checked")


def _note_check(out: Path) -> None:
    """Remember when the lake last confirmed the saved briefing. An unchanged one is not written again."""
    try:
        _atomic_write(_checked_file(out), date.today().isoformat().encode("ascii"))
    except OSError as exc:  # the briefing itself is fine
        warn(f"could not record the date: {exc}")


def say_if_old(out: Path, why: str) -> None:
    """Tell the session that the briefing it is about to read was not checked today.

    A start hook prints the saved copy after this script, and what it prints is all the assistant sees: stderr is not.
    """
    if not out.exists():
        return
    try:
        day = date.fromisoformat(_checked_file(out).read_text(encoding="ascii").strip())
        if day > date.today():
            raise ValueError("a date to come")
        when = f"was last checked on {day.isoformat()}"
    except (OSError, ValueError):
        when = f"was saved on {date.fromtimestamp(out.stat().st_mtime).isoformat()}"
    print(
        f"NOTE: The briefing below may be out of date. It {when}, and could not be checked now because {why}. "
        "Rules marked [MANDATORY] still apply. Tell the user once, and check anything important with them.\n"
    )


def pull(out: Path, quiet: bool = False) -> str:
    base, token = _config()
    etag_file = out.with_name(out.name + ".etag")
    headers: dict[str, str] = {}
    if out.exists() and etag_file.exists():
        etag = etag_file.read_text(encoding="utf-8").strip()
        if etag:
            headers["If-None-Match"] = etag
    resp = _request(f"{base}/agent/v1/layers.md", token, headers=headers)
    if getattr(resp, "status", None) == 304 or getattr(resp, "code", None) == 304:
        _note_check(out)
        return "unchanged"
    body = resp.read()
    etag = resp.headers.get("ETag", "")
    out.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(out, body)
    if etag:
        _atomic_write(etag_file, etag.encode("utf-8"))
    elif etag_file.exists():
        etag_file.unlink()
    _note_check(out)
    return "updated"


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


# ---------------------------------------------------------------- push


def parse_memory_file(text: str) -> tuple[dict[str, str], str]:
    """Parse `---` fenced `key: value` frontmatter. Returns (meta, body)."""
    text = text.replace("\r\n", "\n").lstrip("\ufeff")
    meta: dict[str, str] = {}
    if not text.startswith("---\n"):
        return meta, text.strip()
    end = text.find("\n---", 4)
    if end == -1:
        return meta, text.strip()
    for line in text[4:end].split("\n"):
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if m:
            val = m.group(2).strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            meta[m.group(1).lower()] = val
    rest = text[end + 4 :]
    nl = rest.find("\n")
    body = rest[nl + 1 :] if nl != -1 else ""
    return meta, body.strip()


def build_items(root: Path, types: set[str]) -> tuple[list[dict], list[dict]]:
    items: list[dict] = []
    skipped: list[dict] = []
    for path in sorted(root.glob("*/memory/*.md")):
        if path.name == "MEMORY.md":
            continue
        try:
            meta, body = parse_memory_file(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            skipped.append({"external_key": str(path), "reasons": [f"unreadable: {exc}"]})
            continue
        name = meta.get("name") or path.stem
        key = f"{path.parent.parent.name}/{name}"
        mtype = (meta.get("type") or "").lower()
        if mtype not in VALID_TYPES:
            skipped.append({"external_key": key, "reasons": [f"unsupported memory type: {mtype or 'missing'}"]})
            continue
        if mtype not in types:
            continue
        description = meta.get("description", "")
        reasons = find_secrets(body) + find_secrets(description)
        if mtype == "reference" and len(body) > REFERENCE_MAX_CHARS:
            reasons.append(f"reference memories must be a short pointer (max {REFERENCE_MAX_CHARS} characters)")
        if len(body) > MAX_CONTENT_CHARS or len(key) > MAX_KEY_CHARS:
            reasons.append(f"too long (max {MAX_CONTENT_CHARS} characters of text, {MAX_KEY_CHARS} of name)")
        if reasons:
            skipped.append({"external_key": key, "reasons": reasons})
            continue
        items.append(
            {
                "external_key": key,
                "memory_type": mtype,
                "name": name,
                "description": description,
                "content": body,
                "content_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
            }
        )
    return items, skipped


def _load_record(path: Path) -> dict[str, dict[str, dict[str, str]]]:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}  # no record: send everything, remove nothing
    return record if isinstance(record, dict) else {}


def _save_record(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps(record, indent=1).encode("utf-8"))


def _fingerprint(item: dict) -> dict[str, str]:
    return {k: item[k] for k in ("memory_type", "description", "content_sha256")}


def _changes(
    root: Path, sent: dict[str, dict[str, str]], types: set[str], supersede: bool
) -> tuple[list[dict], dict[str, str], list[dict]]:
    """What changed on this machine since ``sent``: notes to send, notes to remove, and notes skipped locally."""
    present, skipped = build_items(root, set(VALID_TYPES))
    items = [i for i in present if i["memory_type"] in types and sent.get(i["external_key"]) != _fingerprint(i)]
    unreadable = any(r.startswith("unreadable") for s in skipped for r in s["reasons"])
    # An empty or missing folder is more likely a new or reset machine than a wish to delete everything, and an
    # unreadable file has no known key, so neither removes anything.
    if not supersede or not present or unreadable:
        return items, {}, skipped
    here = {i["external_key"] for i in present} | {s["external_key"] for s in skipped}
    delete = {k: v["content_sha256"] for k, v in sent.items() if k not in here and v["memory_type"] in types}
    return items, delete, skipped


def _json_reply(resp) -> dict:
    try:
        reply = json.loads(resp.read().decode("utf-8"))
    except ValueError as exc:
        raise SyncError("invalid JSON from server") from exc
    if not isinstance(reply, dict):
        raise SyncError("unexpected reply from server")
    return reply


def push(
    root: Path,
    *,
    dry_run: bool = False,
    types: set[str] | None = None,
    supersede: bool = True,
    origin: str = "claude-code",
    record_file: Path | None = None,
    resend: bool = False,
) -> str:
    types = types or set(VALID_TYPES)
    record_file = record_file or Path(f"~/.claude/ecl/synced-{origin}.json").expanduser()
    record = _load_record(record_file)
    # What this machine last sent, kept apart for each lake and memory folder.
    place = f"{os.environ.get('ECL_URL', '').strip().rstrip('/')} {root}"
    sent = {} if resend else dict(record.get(place, {}))

    if dry_run:
        items, delete, skipped = _changes(root, sent, types, supersede)
        return f"dry run: {len(items)} to sync, {len(delete)} to remove, {len(skipped)} skipped locally"

    base, token = _config()
    in_lake = _json_reply(_request(f"{base}/agent/v1/memory/state?origin={origin}", token))
    if not sent.keys() & in_lake.keys():
        sent = {}  # none of it is there: another account's token, or a lake that was reset
    items, delete, skipped = _changes(root, sent, types, supersede)
    for key in [k for k, sha in delete.items() if in_lake.get(k) != sha]:
        del delete[key], sent[key]  # already gone, or rewritten by another machine

    counts = dict.fromkeys(("created", "updated", "unchanged", "deleted"), 0)
    deletions = list(delete.items())
    for start in range(0, max(len(items), len(deletions)), BATCH):
        batch = items[start : start + BATCH]
        payload = {
            "origin": origin,
            "items": batch,
            "supersede_missing": False,
            "delete": dict(deletions[start : start + BATCH]),
        }
        reply = _json_reply(
            _request(
                f"{base}/agent/v1/memory/sync",
                token,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
        )
        for name in counts:
            counts[name] += len(reply.get(name, []))
        skipped += reply.get("skipped", [])
        # Record only what the lake confirms, after every batch, so anything else is tried again next time.
        stored = {k for name in ("created", "updated", "unchanged") for k in reply.get(name, [])}
        sent |= {i["external_key"]: _fingerprint(i) for i in batch if i["external_key"] in stored}
        for key in reply.get("deleted", []):
            sent.pop(key, None)
        _save_record(record_file, record | {place: sent})

    for s in skipped:
        warn(f"skipped {s.get('external_key')}: {'; '.join(s.get('reasons', []))}")
    return "memory sync: " + ", ".join(f"{n} {name}" for name, n in counts.items()) + f", {len(skipped)} skipped"


# ---------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sync agent memory and layers with the Enterprise Context Lake.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pull", help="fetch the caller's layers Markdown")
    p.add_argument("--out", default="~/.claude/ecl/layers.md")
    p.add_argument("--quiet", action="store_true")
    q = sub.add_parser("push", help="sync memory files to the lake")
    q.add_argument("--root", default="~/.claude/projects")
    q.add_argument("--dry-run", action="store_true")
    q.add_argument("--types", default=",".join(VALID_TYPES))
    q.add_argument("--no-supersede", action="store_true", help="do not remove notes deleted on this machine")
    q.add_argument("--resend", action="store_true", help="send every note again, even if unchanged")
    q.add_argument("--origin", default="claude-code", choices=("claude-code", "codex"))
    q.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    out = Path(getattr(args, "out", "")).expanduser()
    try:
        if args.cmd == "pull":
            msg = f"layers: {pull(out, args.quiet)}"
        else:
            types = {t.strip() for t in args.types.split(",") if t.strip()}
            msg = push(
                Path(args.root).expanduser(),
                dry_run=args.dry_run,
                types=types,
                supersede=not args.no_supersede,
                resend=args.resend,
                origin=args.origin,
            )
        if not args.quiet:
            print(msg)
    except SwitchedOff:  # the firm's choice, so nothing to warn about in every session
        if args.cmd == "pull":
            say_if_old(out, "your firm has switched the briefing off")
        if not args.quiet:
            print(f"{args.cmd}: your firm has switched this off, so nothing was sent or fetched")
    except SyncError as exc:
        if args.cmd == "pull":
            say_if_old(out, exc.why)
        warn(str(exc))
    except Exception as exc:  # never block a session
        if args.cmd == "pull":
            say_if_old(out, "the update failed")
        warn(f"unexpected error: {type(exc).__name__}: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
