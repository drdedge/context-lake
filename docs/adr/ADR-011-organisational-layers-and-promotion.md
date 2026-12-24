# ADR-011: Organisational Layers, Generated Instructions and the Promotion Ladder

- **Status:** Accepted (2026-12-11)
- **Builds on:** ADR-001 (bitemporal model and stratified precedence), ADR-003 (MNPI walls, ACLs, identity), ADR-004 (MCP surfaces), ADR-007 (change sets and approval rules)
- **Research:** [LLM Wiki and layered context](../research/llm-wiki-and-layered-context.md)
- **Scope:** `context_core/{org,layers,layer_service,promotions,content_checks,bitemporal,change_service,models}.py`, `context_api/{settings,prefix,main,auth,layers_routes,tokens_routes,agent_routes}.py`, `config/org.example.yaml`, `scripts/ecl_sync.py`

---

## Context

Each person already keeps a "second brain": the notes their assistant (Claude Code or Codex) remembers. The firm wants that wrapped in wider layers (team or fund, business unit, firm) so that rules flow down into every assistant and useful knowledge flows up, one step at a time, with steward approval. The research note sets out the model.

Before this work the lake had user, project and firm scopes only, no organisational structure, and two weaknesses that layering would have made worse:

1. A low-risk approval rule auto-merged a firm-scope directive carrying `unverified_observation`, and the directive branch of stratified resolution only filtered unverified claims on the fact branch. Anything that wrote such a claim could therefore plant an instruction that reached every assistant.
2. Identity relied on development headers or a bearer JWT, with a hard-coded signing secret, and there was no way for a command-line assistant to authenticate behind single sign-on.

The first deployable version also had to be small: one container, one volume, one worker.

## Decision

### 1. Layers and precedence

Add `team` and `bu` scope types and a `convention` epistemic status. Scope ranks are run 1, user-x-skill 2, user 3, skill 4, project 5, team 6, business unit 7, firm 8, with `convention` at rank 3. The narrowest layer wins, except mandatory directives, which always apply. Mandatory is allowed at team and BU scope. A fund or strategy is a `team` unit with a `label` (`fund`, `strategy` or `desk`), not a separate rung. Firm applicability is unchanged (firm directives apply to everyone); `unit_ids` on the principal drives applicability for team and BU only.

### 2. `org.yaml` is the source of truth

The organisation (units, parents, stewards, members, identities, aliases, optional groups such as `compliance-oversight`, and `wall_side` per identity) lives in a YAML file named by `ECL_ORG_CONFIG`. It is validated and loaded at start-up into an in-memory `OrgDirectory`. There are no organisation tables. Each unit is upserted as an entity `unit:<id>` at start-up. Changing the organisation means redeploying the file. With no file configured, existing fixtures and personas behave as before.

### 3. Synthetic groups

`OrgDirectory.decorate` gives each principal `firm-all`, `unit:<id>` for each unit in their chain (teams, then business units, then firm) and `unit:<id>:stewards` for units they steward. Firm stewards also receive `fund-stewards`, the legacy group read by steward checks, entity ACLs and release managers. Everyone not in the file resolves to `firm-all` on the public side. Existing ACL, wall and receipt machinery works unchanged.

### 4. One-subject rule

Every team or BU claim, and every promoted firm claim, has the unit's mirrored entity as its subject. Unit entities carry read ACL `unit:<id>` (firm: `firm-all`) and write ACL `unit:<id>:stewards`. Existing default-review and `authorize_write` logic then routes approvals to the unit's stewards. `change_service._steward_groups` gains only a small scope-first guard for team and BU claims. Default read ACL for team and BU claims is `unit:<scope_id>` when the ACL is still the `firm-all` default.

### 5. Directive whitelist and injection fix

- Resolution of the directive channel now skips `unverified_observation`, `candidate_sop` and `disputed` claims unless `include_unverified` is set, as the fact channel already did.
- The generated instructions file renders only `convention` and `approved_fact` directives for firm, BU and team scopes, and only `personal_preference` or `convention` at the person's own user scope. Facts are not rendered.
- Format: header "Lower sections override higher ones, except [MANDATORY] lines, which always apply." Sections Firm, BU, Team(s), Personal. Mandatory lines always render; the rest stops at about 6,000 characters with a pointer to `get_layer_context`. The ETag hashes the body, so it is stable across renders.

### 6. Promotion ladder through change sets

`POST /api/v1/promotions` moves an item one step: memory to one of the caller's own teams, team claim to its BU, BU claim to the firm. Rules:

- The source must be an `approved_fact` or `convention` claim, or a memory of type other than `user`.
- Only a steward of the source unit may promote its claims; the caller owns the source memory.
- One step at a time; the target must be the next rung.
- The text and rationale pass a deterministic secret scan (`content_checks.find_secrets`: cloud keys, tokens, JWTs, private keys, password assignments, credentials in URLs, `ecl_` tokens). Matches are reported by reason, never echoed.
- The result is a change set (never a direct write) routed to the target unit's stewards, with `origin_ref`, `origin_scope` and `promoted_by` provenance. Promoted directives become `convention`; facts become `approved_fact`. The wall side is the more restrictive of source and target.

The same secret scan guards personal memory sync. The older `/memory/notes/{id}/promote` endpoint is left in place for now.

### 7. Token surface split

- `/api/v1/*` is the SSO surface: portal identity headers, never tokens. `GET /api/v1/me` reports units and steward units.
- `/mcp/*` and `/agent/v1/*` are the token surface and accept only `ecl_` personal access tokens (stored hashed, 90-day default expiry, `last_used_at`, no scopes in v1). Tokens are created, listed and revoked on the SSO surface only. A token acts as its owner.
- The routes exempt from the portal's sign-in are exactly `POST /mcp`, `POST /mcp/`, `GET /agent/v1/layers.md`, `POST /agent/v1/memory/sync` and `GET /agent/v1/memory/state`.
- (Updated by [ADR-013](ADR-013-viewer-access-and-sign-in-modules.md): sign-in is a bolt-on, and people outside the file are refused unless assigned as viewers.) Auth modes are `mock`, `portal` and `entra_jwt`. A default user exists only in mock mode, the hard-coded signing secret is removed, and in portal mode a non-`ecl_` bearer is a 401.

### 8. Hosting and simplification that came with it

Settings are read once from the environment (`settings.py`) and fail fast; production refuses `:memory:` and `mock`. The sub-path is a pure ASGI prefix-strip wrapper (not a mount, which would bypass the MCP gate middleware). Demo seeding runs only on an empty store. The image is a single container with one worker. Schema changes are additive columns plus `PRAGMA user_version`. The OKF Markdown store, adapter hot-swap and Context Hub export and import were removed ([ADR-008 second](ADR-008-context-hub-export-import.md) is superseded).

## Consequences

- Rules reach every assistant at the start of its next session, with no circulation by hand. Knowledge moves up only with steward approval and keeps a link to its source.
- Personal assistant notes are private until promoted; the secret scan blocks the commonest leak routes.
- The injection hole is closed in both resolution and rendering, and the existing firm-directive tests still hold because firm applicability did not change.
- Organisation changes need a redeploy, and wall-side changes depend on whoever edits the file; this is acceptable at the current size.
- A team steward's own promotion to their team auto-merges (`steward-self`), one steward can set a mandatory directive for their own layer, and firm promotion needs a single approval. These three are owner decisions to confirm (see TODO.md).
- Three SQLite files must be backed up together until the ledger and event log move into the main engine.

## Phase 2 update (2026-12-11)

Agent-driven curation ([ADR-012](ADR-012-agent-driven-curation.md)) builds on this ladder without changing its one-step rule.

- **Promotion rules.** Promotion text and rationale must now pass the sensitive-topic check as well as the secret scan; a failure returns `outcome: rejected` with reasons and creates no change set. The result carries an `outcome` (`auto_merged`, `awaiting` or `rejected`) and an optional `suggestion_id` links it to the curation suggestion that prompted it. Promotions also come through the MCP `promote` tool, with source `harness`.
- **Auto-merge.** The `steward-self` rule still applies, but assistant proposals now follow layer-aware rules: team-layer proposals auto-merge only when corroborated by two or more teammates or proposed by a team steward; business-unit, firm and mandatory proposals always wait for a steward in the web inbox. An auto-merge applies with steward authority only through rules marked `grants_steward_authority`.
- **Corrections.** Claims can be corrected, retired, demoted one layer or personalised through change sets (`POST /api/v1/corrections`, MCP `propose_correction`).
- **Removed.** Code Mode (so the "mounted outside production" note in section 8 no longer applies), the snapshot SDK, skill subscriptions and the event log, tracing, uploads and releases were removed; the token surface is `/mcp/*` and `/agent/v1/*` as before. Recoverable from commit `d84b071` in the original development history, which published copies leave out.
- **Web app.** A wiki-first interface with an Inbox, light and dark themes and a guided tour replaces the earlier workspace.
- The older `/memory/notes/{id}/promote` endpoint still exists. The "curator roll-up suggestions" and "origin retraction" items below are now implemented as deterministic detectors; shadowed-directive detection covers exact matches only.

## Deferred

Listed with triggers in [TODO.md](../../TODO.md): org structure as governed data edited through change sets; layer-aware approval rule keys and two firm approvals; shadowed-directive detection; cross-layer lint and conflict sets; origin retraction flags; curator roll-up suggestions when several people record the same lesson; review windows (`review_after`); per-unit briefs and an AGENTS.md variant; gap queue by unit; token scopes; an `ecl` CLI; session capture; hooks generated from mandatory directives; project-scope promotion and a client-name deny-list; migration of `project_convention` and `skill_convention` to `convention`.
