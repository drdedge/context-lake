"""Personal memory sync from an assistant's local memory files (claude-code, codex).

Shared by the token REST surface (POST /agent/v1/memory/sync) and the MCP ``sync_memories`` tool.
The secret scan guards every item; sensitive topics are allowed here because the personal layer is
private to its owner (they are only kept out of shared layers).
"""

from __future__ import annotations

import hashlib
from typing import Any

from context_core.content_checks import find_secrets
from context_core.exceptions import ValidationError
from context_core.models import MemoryUpsertInput, Principal

REFERENCE_MAX_CHARS = 500
MAX_ITEMS = 500
MAX_CONTENT_CHARS = 20_000
ORIGINS = ("claude-code", "codex")
MEMORY_TYPES = ("user", "feedback", "project", "reference")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def origin_memories(store: Any, principal: Principal, origin: str) -> dict[str, Any]:
    mems = await store.list_memories(principal=principal)
    return {m.external_key: m for m in mems if m.origin == origin and m.scope_type == "user" and m.external_key}


async def sync_memories(
    store: Any,
    principal: Principal,
    origin: str,
    items: list[dict[str, Any]],
    supersede_missing: bool = True,
    delete: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Create, update or (optionally) delete the caller's memories from one origin; returns key lists.

    ``supersede_missing`` treats ``items`` as the full list and deletes the rest. ``delete`` removes named keys, each
    only while its content still has the given SHA-256, so one machine cannot remove what another has since rewritten.
    """
    if origin not in ORIGINS:
        raise ValidationError(f"origin must be one of {', '.join(ORIGINS)}")
    if len(items) > MAX_ITEMS:
        raise ValidationError(f"At most {MAX_ITEMS} items per sync")
    existing = await origin_memories(store, principal, origin)
    created: list[str] = []
    updated: list[str] = []
    unchanged: list[str] = []
    deleted: list[str] = []
    skipped: list[dict[str, Any]] = []
    seen: set[str] = set()

    for item in items:
        key = str(item.get("external_key") or "").strip()
        content = str(item.get("content") or "")
        description = str(item.get("description") or "")
        memory_type = item.get("memory_type")
        name = str(item.get("name") or "")
        if not key or memory_type not in MEMORY_TYPES or len(content) > MAX_CONTENT_CHARS:
            skipped.append({"external_key": key, "reasons": ["invalid item (external_key, memory_type or content length)"]})
            continue
        reasons = find_secrets(content) + find_secrets(description)
        if memory_type == "reference" and len(content) > REFERENCE_MAX_CHARS:
            reasons.append(f"reference memories must be a short pointer (max {REFERENCE_MAX_CHARS} characters)")
        if reasons:
            skipped.append({"external_key": key, "reasons": reasons})
            continue
        seen.add(key)
        prev = existing.get(key)
        if (
            prev is not None
            and sha256_text(prev.content) == sha256_text(content)
            and prev.description == description
            and prev.memory_type == memory_type
        ):
            unchanged.append(key)
            continue
        await store.upsert_memory(
            MemoryUpsertInput(
                memory_id=prev.memory_id if prev is not None else None,
                scope_type="user",
                key=key,
                content=content,
                memory_type=memory_type,
                description=description,
                origin=origin,  # type: ignore[arg-type]
                external_key=key,
                tags=[t for t in (name,) if t],
            ),
            principal=principal,
        )
        (updated if prev is not None else created).append(key)

    if supersede_missing:
        # Keys skipped for policy reasons still exist locally, so they must not be treated as missing.
        skipped_keys = {s["external_key"] for s in skipped}
        for key, prev in existing.items():
            if key not in seen and key not in skipped_keys:
                if await store.delete_memory(prev.memory_id, principal=principal):
                    deleted.append(key)

    for key, content_sha256 in (delete or {}).items():
        prev = existing.get(key)
        if prev is None or key in seen or key in deleted or sha256_text(prev.content) != content_sha256:
            continue
        if await store.delete_memory(prev.memory_id, principal=principal):
            deleted.append(key)

    return {"created": created, "updated": updated, "unchanged": unchanged, "deleted": deleted, "skipped": skipped}
