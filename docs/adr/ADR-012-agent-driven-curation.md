# ADR-012: Agent-Driven Curation

- **Status:** Accepted (2026-12-11)
- **Builds on:** ADR-007 (change sets and approval rules), ADR-011 (layers and promotion ladder)
- **Research:** [LLM Wiki and layered context](../research/llm-wiki-and-layered-context.md)
- **Scope:** `plugin/`, `docs/guides/curation-user-guide.md`; server side in `context_core/{curation,content_checks,promotions}.py` and `context_mcp/server.py`

---

## Context

ADR-011 gave the lake layers and a promotion ladder, but every move up needed a person to notice a note, decide it was worth sharing and click through. In practice nobody does that. The people who know what is useful are already working with an assistant that sees their notes. The assistant can do most of the curation, provided it follows clear rules.

## Decision

### 1. Split detection from judgement

- **The server detects, deterministically.** Detectors for corroborated notes, repeated feedback, already-covered claims, roll-ups, demotion, conflicts, retracted origins and exactly shadowed rules produce suggestions. Secret and sensitive-topic checks are keyword and pattern based and return reasons. No model runs on the server.
- **The client judges.** Two agent skills (`ecl-curate`, `ecl-capture`) tell the assistant how to read the inbox, rewrite a note at a high level and decide whether it is worth promoting. `ecl-curate` is also served by the MCP server as its `curate` prompt. (Until 2026-12-22 it was the server's instructions; those are now a short text with the same limits on what to promote, because clients load them into every session.)

### 2. Auto-merge policy

- **User layer:** automatic. The assistant manages it without asking.
- **Team layer, proposed by an assistant:** merges automatically only if all hold: public side, not mandatory, passes the secret scan and the sensitive-topic check, is not a personal preference (`memory_type` is not `user`; status `approved_fact` or `convention`), and either at least two server-verified corroborators exist or the proposer is a steward of the target team. Otherwise the team's stewards review it.
- Every auto-merge is recorded, creates an inbox item for the unit's stewards, and can be reverted.
- The rules are in `approval_rules.yaml` (`harness-team-corroborated`, `harness-team-steward`, `harness-team-steward-correction`, `harness-upper-layer-review`, `harness-mandatory-review`) using the match keys `scope_types`, `channels`, `mandatory`, `content_clean`, `min_corroborators` and `source_memory_types`. `content_clean` and `min_corroborators` are set by the server, never from a request.
- **Steward authority is explicit.** An auto-merge is applied as its author. It is applied with the target unit's steward authority only when the deciding rule is marked `grants_steward_authority` (only `harness-team-corroborated`), so a corroborated note from a non-steward can be written to the team layer without granting that person steward rights elsewhere.
- **BU and firm:** always steward review. **Mandatory directives:** always steward review, in the web app only. **Private-side or wall-crossing:** existing compliance rules, never automatic.
- A steward's own promotion into their own layer may still auto-merge, as in ADR-011.

### 3. Sensitive topics

Nine categories are never promoted and never suggested: leaver, redundancy, hr_performance, compensation, health, personal_circumstances, legal_personal, mnpi, client_confidential. The server check and the skill share the list. The skill tells the assistant to keep such material personal or out of the lake, and, where a durable non-sensitive fact can be separated, to promote only that. When in doubt, keep personal or ask. This follows how Claude is instructed to treat memory.

### 4. Counts-only corroboration

Notes are compared only within the same team and wall side, and only in teams of at least three. The owner sees "N teammates hold a similar note". Nobody sees teammates' text or names, and stewards do not see corroboration at all. The skill forbids the assistant from revealing or guessing.

### 5. One step at a time, high level

Promotion moves one rung only. Above the user layer only substantive, durable facts and conventions go up, written team-neutral. Personal preferences never do.

### 6. No OAuth yet

The plugin targets clients that work with per-user personal access tokens: Claude Code and Codex. ChatGPT needs OAuth. claude.ai custom connectors take a static header, but it is shared across the organisation, so it cannot identify individuals. Both are deferred until an OAuth authorisation server is justified.

### 7. Plugin shape

One `skills/` folder, using only the portable agentskills.io frontmatter fields. A thin Claude Code wrapper (manifest, `.mcp.json` using `${ECL_URL}` and `${ECL_TOKEN}`, hooks). Codex gets manual install notes. The hooks call a copy of `scripts/ecl_sync.py` in `plugin/scripts/`, because a plugin cannot reach files outside its folder once installed. A test keeps the copy identical.

### 8. As built: tools and behaviour

The ten MCP tools are `get_context`, `search`, `read`, `remember`, `sync_memories`, `curation_inbox`, `promote`, `propose_correction`, `flag` and `decide`. Points where the build refines the design above:

- **`flag`** records a `gap`, `stale`, `wrong` or `contradiction` as a quarantined team observation and returns `{id, kind, scope}`. Text containing a secret or a sensitive topic returns `{outcome: "rejected", reasons}` and nothing is stored.
- **`read`** accepts a claim id, memory id, change set id (`cs-...`), suggestion id (`sug-...`, only for its owner or a steward of the target unit), or a page by entity id or canonical key, and returns markdown with `links` and `backlinks`.
- **`demote` and `personalise`** create **two** change sets: the new lower-layer or personal copy, and the retirement of the original. The result is the retirement plus `related_change_set_ids`, and is `auto_merged` only if both merged.
- **`promote` and `propose_correction`** return `rejected` with `reasons` for ladder breaches as well as content-check failures when called through MCP, instead of raising an error.
- **`decide`** approves or rejects a change set or accepts, dismisses or snoozes a suggestion; for directives, mandatory, business-unit, firm and private-side change sets it returns `refused` with a `web_url` and changes nothing. Suggestion `accept` runs the suggestion's `next_call`.
- **Older tools** were removed on 2026-12-22. The surface is these ten plus `read_wiki_structure` and, from ADR-016, `find_data`; the REST API still serves search, the graph and page questions to the web app.
- **Shadowing** detects exact-text matches only. Model-assisted similarity and a scheduled run are deferred.
- **REST:** `GET /api/v1/curation/inbox`, `POST /api/v1/curation/suggestions/{id}/{accept|dismiss|snooze}`, `POST /api/v1/curation/run` (stewards), `POST /api/v1/corrections`; approve, reject and revert reuse `/api/v1/change-sets/{id}/...`.

## What was cut in phase 2

To keep the product a simple wiki with layers, these were removed: Code Mode sandbox, the snapshot SDK and compiler, DeepAgents backends and the viewport agent, skill subscriptions and push notifications with the SEP-3415 event log, tracing (LangSmith, OpenTelemetry), the old curator and knowledge factory, uploads and PDF triage, the table view, and releases and channels. Change sets, history and revert stay. Everything cut is recoverable from commit `d84b071` in the original development history, which published copies leave out.

## Consequences

- Most curation happens inside normal work, with no new screens to visit.
- Judgement quality depends on the client model. The server checks are a floor, not a ceiling, and stewards remain the gate for anything above the team.
- Corroboration works only in teams of three or more. Smaller teams use steward review.
- Keyword checks for sensitive topics will miss some wording and flag some harmless text. They are one layer of defence beside the skill and review.

## Deferred

OAuth and ChatGPT or claude.ai support; a Codex plugin package and marketplace distribution (both added on 2026-12-22, with OpenCode and Pi, see the [plugin guide](../../plugin/README.md)); model-assisted detectors on the server.
