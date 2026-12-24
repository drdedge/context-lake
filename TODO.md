# To-do: after the first deployable version

The first version (v1) is deliberately small: one container, one data volume, layered context (person → team/fund → business unit → firm), rules flowing down as a generated CLAUDE.md fragment, and knowledge flowing up one step at a time with steward approval. This file lists what was **deliberately left out** of v1, why, and what should trigger picking it up. Work-package numbers (WPx.y) refer to the implementation plan.

## Decisions taken for v1 that the owner should confirm

| Decision | v1 behaviour | Alternative |
|---|---|---|
| Steward self-promotion (**confirmed by owner 2026-12-11**) | A team steward's own promotion to their team merges automatically (existing `steward-self` rule) | Require a second steward for every promotion |
| Mandatory directives | One steward can create a mandatory directive for their own layer | Require two stewards, or a compliance sign-off at firm level |
| Firm promotions | One firm-steward approval (two would deadlock with a single firm steward) | Two approvals once there are at least two firm stewards (plan decision D6) |
| Fund / strategy level | A fund or strategy is a `team`-kind unit with a `label: fund\|strategy\|desk`, not a separate rung | A distinct `fund` rung between team and BU |
| Organisation structure | `org.yaml` (mounted at deploy time) is the source of truth, loaded at start-up; edits need a redeploy | Org units, memberships and identities as tables edited through change sets (WP3.1 full) |
| Firm layer vs governed firm-wide agent rules | Not imported; reference governed sources by `evidence_uri` when adding firm directives | Seed them as firm mandatory directives (plan D11) |

## Direction set by the owner (2026-12-11, after v1)

- **Keep it simple, wiki-first.** The UI is a wiki: a page per entry, hyperlinked to related pages, navigable by topic, with a graph showing how pages relate. Investment-platform extras that don't serve that or the layers are removed (code sandbox, snapshot SDK, in-app agent, skill subscriptions, tracing, uploads, table view, old curator); recoverable from commit `d84b071` in the original development history, which published copies leave out.
- **Curation by agents.** Skills plus MCP tools let each person's assistant (Claude Code, Codex) manage their own layer automatically and promote with judgement. Above the person level only substantive, durable facts and conventions go up, never preferences. Sensitive topics (leavers, redundancies, HR and performance, pay, health, personal circumstances, MNPI, client confidential) are never promoted.
- **Auto-merge.** Team-level promotions from an assistant merge automatically when they are public-side, not mandatory, pass the secret and sensitive-topic checks, and are corroborated by two or more teammates or proposed by a team steward. BU, firm, mandatory and private-side changes always go to stewards.
- **Corroboration.** Memories are compared only within the same team and wall side (team of three or more). Owners see counts only, never text or names, and stewards don't see it.

## Deferred work

### Platform and operations
- [ ] **One database file (WP1.3).** Move the version ledger and event log into the main SQLite engine so a change set writes data, history and event in one transaction (both files already use a write-ahead log). *Trigger:* first backup/restore drill, or any ledger/data mismatch. Until then, back up all three files together (`scripts/backup.sh`).
- [ ] **Alembic or equivalent (WP0.4 full).** v1 uses additive `ALTER TABLE ADD COLUMN` plus `PRAGMA user_version`. *Trigger:* the first non-additive schema change.
- [ ] **Remove the `parents[3]` repo-root assumption (WP0.1 item 5).** The image installs editable with source at `/app`, so it works; fix before publishing a wheel.
- [ ] **Off-box backups to sanctioned object storage (WP2.6)** and one structured JSON log line per request.
- [ ] **Trusted-proxy CIDR check (WP2.3 `ProxyTrust`).**
- [ ] **EC2 slot alternative (WP2.7)** if Coolify is unavailable.
- [ ] **Try the proxy sign-in module on a real proxy.** `context_signin.proxy` was tested with made-up requests only ([runbook 07](docs/runbooks/07-deploy-coolify.md#another-single-sign-on-proxy)).
- [ ] **Token scopes** (`mcp:read` / `mcp:write`) on personal access tokens (WP2.4 full).
- [x] **PostgreSQL store** (ADR-015), as an optional extra.
- [ ] **More than one worker** (Phase 5). Needs the in-memory reads, live events and vocabulary shared between processes. *Trigger:* need for replicas.
- [ ] **One access check in core.** Every database applies the access rules inside its own store. Move the check into a wrapper in core, so a new database cannot get it wrong (ADR-015).
- [ ] **Bring back Code Mode** (Phase 5; removed in phase 2, recoverable from commit `d84b071` in the original development history, which published copies leave out). *Trigger:* outbound traffic blocked at the container/network level and a security review of the Node sandbox.

- [ ] **More than about 50 busy assistants at once.** One process answers about 12 assistant calls a second at 30,000 pages. Past that, searches queue for seconds but do not fail (ADR-014, section 9). *Trigger:* people report slow answers at busy times. Then: more than one worker, above.
- [ ] **A glossary page in the web app.** Assistants can read the glossary (ADR-018); people see terms on the Topics page.
- [ ] **Faster filtered search.** Plain searches use ripgrep (ADR-014). `GET /api/v1/search` with filters or a past date still loads everything the caller may read, which takes seconds at 5,000 pages.
- [x] **Topic list names.** A topic made in the app whose pages are all hidden from someone is hidden too, in every route and assistant tool (2026-12-22). Its stewards, whoever made it and stewards on the maker's side always see it, so nothing tells them when a hidden page is filed there.
- [ ] **Private-side topics.** Names in the organisation file are readable on both sides of the barrier. Let a topic be marked private-side, hidden from the public side in lists, search, counts and refusals. *Trigger:* a firm that needs deal names as topics.
- [x] **Hierarchies in the organisation file** (ADR-018). Left out: import from a spreadsheet or SKOS, and editing the file from the app. *Trigger:* a firm with an existing term store.
- [ ] **Forms for records** (ADR-016). Systems, data sources, procedures and profiles are written through an assistant or the API; the web app shows them but has no form to fill in. *Trigger:* people who don't use an assistant want to add them.
- [ ] **Old figures.** The check for moving figures applies to new changes. Claims saved earlier that hold a NAV or return stay until someone replaces them. *Trigger:* before loading a firm's existing notes.

### Layers and governance
- [ ] **Org structure as governed data (WP3.1 full):** `identities`, `org_units`, `unit_memberships` tables; org edits as change sets approved by firm stewards; wall-side changes need compliance.
- [x] **Layer-aware approval rule keys (WP3.5 full)** — done in phase 2 (curation auto-merge policy). Still open: `scope_types` and `promotion` match keys; two firm approvals.
- [ ] **Shadowed directives (WP3.2)** (phase 2 detects exact-match shadowing only): flag a lower-layer directive that contradicts a mandatory one above it.
- [ ] **Cross-layer lint (WP3.6):** fact conflicts between layers as conflict sets, shadowed directives, stale promotions, orphaned unit directives; per-unit lint report.
- [x] **Origin retraction (WP3.4 rule 8)** — done in phase 2 curation detector: when a source memory or claim is superseded, flag derived promotions `origin_retracted` for the target stewards.
- [ ] **Promotion to project scope, client-name deny-list** (WP3.4).
- [x] **Curator roll-up suggestions (WP3.7)** — done in phase 2 curation detectors (counts-only corroboration): when two or more people in a team hold matching notes, suggest a team candidate (corroboration).
- [ ] **Review windows (WP3.9):** `review_after` per claim with defaults per layer; curator flags `review_due`.
- [ ] **Per-unit L0 briefs and an AGENTS.md variant (WP3.8 full).**
- [ ] **Gap queue (WP3.10 full):** `GET /gaps?unit=` ranked by demand.

### User layer (second brain)
- [ ] **`ecl` CLI package (WP4.2 full):** login with OS keyring, `whoami`, `promote`, `gaps`, `export markdown`. v1 ships a single stdlib script, `scripts/ecl_sync.py`.
- [ ] **Separate Why / How-to-apply fields on memories (WP4.1 full).** (`[[links]]` render as hyperlinks from phase 2.) v1 keeps them inside the note body.
- [ ] **Soft-delete memories (`status=superseded`)** instead of delete-plus-ledger-history.
- [ ] **Session capture (WP4.4):** extract confirmed decisions and corrections from a session. *Trigger:* a month of sync use.
- [ ] **Codex memory paths** in the sync script.

### Housekeeping found during the v1 push
- [x] **Fixture names.** Renamed demo entities that resembled real companies to invented names (phase 2). Screenshots regenerated with the final e2e run.
- [ ] **CI Playwright version.** The e2e oracle needs the Chromium build that matches `tests/e2e/package-lock.json`; pin the browser install in CI.
- [ ] **ADR-002 / ADR-004** still describe the removed OKF store and adapter hot-swap as current; add superseded notes.
- [x] **Unknown SSO users** are refused unless a steward assigned them as a viewer (2026-12-22, ADR-013).
- [ ] **Topic viewers and team pages.** A topic viewer sees only firm-wide pages under the topic. Decide whether a team's steward should be able to include that team's pages.
- [ ] **Network isolation.** The app trusts the portal's headers on people-facing routes; the container port must only be reachable through the portal (see "Security notes" in runbook 07; verify on the container host).

### Clients
- [ ] **LangSmith agents that read the lake live.** Today only the skills move there (`plugin/langsmith/push_skills.py`). A live connection needs two things first: per-user sign-in (a static header in LangSmith Fleet is one shared identity) and tokens limited to public-side content, because whatever an agent reads ends up in its LangSmith traces and private-side material must never go there.
- [ ] **ChatGPT and claude.ai connectors.** Both need OAuth in front of `/mcp` (claude.ai's org-level request headers would make everyone one identity). Sign-in for people is already a bolt-on module (ADR-013); this item is the separate login for assistants on `/mcp`. Plan: FastMCP `OAuthProxy` with the Entra provider wrapped in `MultiAuth` so personal access tokens keep working; `/.well-known/*` and OAuth endpoints exempt from the SSO proxy; cap external-cloud clients at public-side material; compliance sign-off before exposing `/mcp` to vendor clouds. Spike against a real workspace first.

- [ ] **Try trace reading on real accounts.** `ecl-traces` was tested against stand-in servers only ([guide](docs/guides/learning-from-traces.md)). Check LangSmith's version 2 address and Tempo's answer on a real project first.

- [ ] **Try the regular sweep on real accounts.** `ecl-contribute` was tested on invented mail, listings and task logs only ([guide](docs/guides/contribute.md)). Try a Microsoft 365 connector, a Codex task log and a schedule in each assistant first.

### Curation (phase 2 follow-ups)
- [ ] **Hosted agents: a digest for stewards.** The agents run on a schedule (ADR-020) and stewards see results in the Inbox. Nothing is sent to them. *Trigger:* findings wait for weeks unseen.
- [ ] **Hosted agents: add missing pages.** An agent can report that a page is missing but not draft it. *Trigger:* stewards ask for drafts.
- [ ] **Model-assisted detectors.** Phase 2 detectors are deterministic (token similarity, keyword sensitive-topic checks); the client skill exercises judgement. Add semantic similarity once usage shows misses.
- [ ] **Sensitive-topic checks tuning.** Keyword categories will both miss and over-flag; review false positives monthly with compliance.
- [ ] **Scheduled curation run.** Suggestions regenerate on demand, throttled by `ECL_CURATION_MIN_INTERVAL_S` (default 30s); add a background/nightly run and a digest to stewards.
- [ ] **Team facts in the briefing.** The layered briefing (CLAUDE.md/AGENTS.md) carries directives only; auto-merged team facts are found through search/read and the wiki. Decide whether a short, sanitised "team facts" section is worth the budget.
- [ ] **Who may click Undo.** A revert is a new change set and follows the approval rules; confirm stewards are happy with that.
- [ ] **Bring back cut features only on demand** (commit `d84b071` in the original development history, which published copies leave out): snapshot SDK, skill subscriptions/events, tracing, uploads/PDF triage, table view, releases/channels.

### Later (Phase 5)
- [ ] Investment domain as an extension package rather than core.
- [x] Replace the custom graph physics with a library (d3-force).
- [x] Teams and Outlook, by each person's own assistant and with their approval (ADR-023). Left out: a server that reads mailboxes.
- [ ] Hooks generated from mandatory directives (enforcement, not just instruction).
