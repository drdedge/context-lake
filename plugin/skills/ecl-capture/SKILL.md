---
name: ecl-capture
description: Capture notes into the user's private layer of the Enterprise Context Lake as work happens. Use when the user states a lasting preference, gives a correction, makes a project decision, or points to a useful resource, and when importing an assistant's local memory folder in bulk. Covers memory types, writing good descriptions, link syntax and bulk sync.
license: PolyForm-Noncommercial-1.0.0
compatibility: Needs the Enterprise Context Lake MCP server (streamable HTTP, personal access token). Works in Claude Code, Codex, OpenCode and Pi.
metadata:
  version: "1.0"
  audience: portfolio managers, analysts, engineers
---

# Capturing notes

Notes go into the user's own layer. That layer is private until something is promoted. See the `ecl-curate` skill for what may move up and what never may.

## When to call `remember`

Call `remember(key, content, memory_type, description)` when something will matter in a later session. It returns the saved `memory` (with its `memory_id`). To delete a note, call `remember(key, content="", delete=true)`.

- The user states a lasting preference or way of working.
- The user corrects you, or confirms an approach worked.
- A decision is made, with its reason.
- You learn where something lives (a dashboard, a folder, a ticket queue).

Do not save: one-off chatter, things already obvious from the code or documents, secrets, or anything sensitive. If a note touches a leaver, redundancy, HR, pay, health, personal circumstances, a legal matter about a person, MNPI or a named client's position, do not save it, or save only the minimum the user asks for and keep it personal. Never save passwords, tokens or keys.

Do it quietly. Save, then mention it in a few words if it helps ("Noted: you prefer weekly summaries.").

## Memory types

| `memory_type` | Use for | Example |
|---|---|---|
| `user` | Who the user is: role, background, how they like to work. Personal. Never promoted, never suggested, never counted as corroboration. | "Senior analyst covering European credit. Prefers short bullet summaries." |
| `feedback` | A correction or confirmed approach. Include the reason. | "Do not round yields in tables. The desk compares them to two decimals." |
| `project` | State, decisions and context for ongoing work. Give absolute dates. | "The 2026 stress-test pack is due 15 January. Scenarios are signed off." |
| `reference` | A short pointer to where something is. A link, not a copy. Under about 500 characters. | "Counterparty limits live in the Risk wiki, page 'Limits 2026'." |
| `note` | Anything else worth keeping that fits none of the above. | "The loader leaves partial files after a timeout." |

When unsure, use `note`.

## Writing good notes

- **Key.** A short, stable, lower-case name such as `yield-rounding`. Reusing a key updates the note. A new key makes a new note. Check with `search(query, kind="memory")` first if you may be duplicating.
- **Description.** One line, under about 120 characters, that says when the note is useful. Good: "Rounding rule for yields in client tables". Weak: "Yield stuff".
- **Content.** Lead with the fact. Then the reason. Then when it applies. Use full sentences and absolute dates ("from 3 March 2026", not "next week"). Keep it self-contained: a reader with no context should understand it.
- **One idea per note.** Split unrelated points.
- **No names unless needed.** Prefer roles to people.

## Links between notes

Link to entities, topics and other pages with `[[canonical_key]]`. For example: "Counterparty limits are set in [[risk-limits-2026]] and reviewed by [[credit-committee]]."

- Use the canonical key as it appears on the page or in `search` results.
- Link the first mention of each thing, not every mention.
- Do not invent keys. If you are unsure one exists, use plain words. Use `read(id)` with the canonical key to check that a page exists, or `search(query, kind="page")` to find one.
- Links make the wiki navigable and show up as "linked from" on the target page.

## Bulk import with `sync_memories`

To import an assistant's local memory folder, for instance Claude Code's `~/.claude/projects/*/memory/*.md`, use `sync_memories(origin, items, supersede_missing)`.

- `origin` is `claude-code` or `codex`.
- Each item has `external_key`, `memory_type`, `name`, `description` and `content`. Take these from each file's frontmatter and body.
- Use `supersede_missing=true` only when the folder is the full source of truth, so that files the user has deleted are removed from the lake.
- The result lists `created`, `updated`, `unchanged`, `deleted` and `skipped`. Tell the user about skipped items and why. Items containing secrets are refused and not stored.

In Claude Code the plugin's hooks already run a sync at session end. Use `sync_memories` yourself only for a one-off import, or when the hooks are not installed. In other assistants, save notes with `remember` as you go.
