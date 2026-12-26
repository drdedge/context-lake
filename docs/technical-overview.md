# Enterprise Context Lake: Technical Overview

For the non-technical summary, see the [README](../README.md). Deferred work is listed in [TODO.md](../TODO.md).

**Status:** active. Describes the system after phase 2 (2026-12-11): a wiki-first web app, four nested layers, agent-driven curation and single-container hosting. Anything removed in phase 2 is listed under [Removed components](#removed-components) and is recoverable from commit `d84b071` in the original development history, which published copies leave out.

A governed, bitemporal knowledge store for investment firms. Four nested layers (person, team or fund, business unit, firm) feed each person's assistant a layered briefing; assistants curate their own layer and propose durable facts upwards through deterministic server checks, approval rules and steward review. Fail-closed information barriers (wall sides) apply throughout. A React wiki and an MCP tool server sit on the same FastAPI process.

## Architecture

```mermaid
flowchart TB
    subgraph Clients["Clients"]
        UI["Wiki web app (React, served by the API)"]
        Agents["Claude Code / Codex / OpenCode / Pi: plugin skills, MCP, briefing"]
    end

    subgraph App["One FastAPI process (base path /ecl)"]
        SSO["/api/v1 : SSO surface (portal headers)"]
        Tok["/mcp, /agent/v1 : token surface (Bearer ecl_ tokens)"]
        Agt["/agent-mcp : hosted agents (Bearer ecla_ keys)"]
    end

    subgraph Core["Core (packages/core)"]
        Org["OrgDirectory (org.yaml)"]
        Layers["Layers: scope ranks, briefing renderer"]
        Cur["Curation: detectors, promotions, corrections, content checks"]
        Policy["Policy: wall_side, ACLs, receipts"]
        Change["Change sets and approval rules"]
    end

    subgraph Data["SQLite files on one volume"]
        Main["lake.sqlite3 (claims, memories, entities, suggestions)"]
        Ledger["lake.sqlite3.versions.sqlite3 (version ledger)"]
    end

    UI --> SSO
    Agents --> Tok
    SSO --> Policy
    Tok --> Policy
    Org --> Layers
    Policy --> Layers
    Policy --> Cur
    Cur --> Change
    Layers --> Change
    Change --> Main
    Change --> Ledger
```

- **One app.** FastAPI serves `/api/v1` (people, via single sign-on), `/mcp` and `/agent/v1` (assistants, via personal access tokens), the built React app from `apps/web/dist`, and `/healthz`.
- **Packages.** `packages/core` (domain: models, policy, layers, curation, promotions, change sets), `packages/storage` (databases: the store in `store_*.py`, one file per subject, version ledger, curation suggestions, and the move tool), `packages/query` (search, filters and neighbours over any database), `packages/api` (FastAPI routes, one `*_routes.py` file per subject), `packages/mcp` (MCP server and tools), `packages/demo` (invented demo data, loaded only when `CONTEXT_LAKE_SEED=demo`; the files are in `fixtures/`).
- **Base path.** `ECL_BASE_PATH` (for example `/ecl`) is handled by a small pure ASGI wrapper (`context_api/prefix.py`): it strips the prefix, redirects bare `/ecl` to `/ecl/`, passes `/healthz` through unprefixed and returns 404 for anything else. The web app is built with a matching Vite base (`VITE_BASE_PATH`).
- **Storage.** SQLite by default, through `SqliteBitemporalStore`; `ECL_STORAGE` names another database, and PostgreSQL is included as an optional extra ([ADR-015](adr/ADR-015-storage-and-querying.md), [runbook 09](runbooks/09-change-database.md)). On SQLite the version ledger is a sibling file, so back up both files together (`scripts/backup.sh`, [runbook 06](runbooks/06-backup-restore.md)). Schema changes are additive: `_ensure_columns` plus `PRAGMA user_version`; there is no Alembic.
- **One worker.** The in-process SSE bus, caches and the SQLite writer assume a single process.
- **No model on the server.** Detectors, sensitive-topic checks and wiki pages are deterministic. Judgement happens in the client assistant, guided by the `ecl-curate` skill.

## Data model

Everything a person can change goes through a change set. The main records:

| Record | What it is |
|---|---|
| **Entity** | A subject with a canonical key (a fund, company, topic or `unit:<id>` for a firm, business unit or team). Each entity has a wiki page. |
| **Claim** | A bitemporal statement about an entity: `predicate`, `object_value`, `scope_type` and `scope_id` (the layer), `channel` (`fact` or `directive`), `epistemic_status` (for example `approved_fact`, `convention`, `unverified_observation`), `is_mandatory`, ACL with `wall_side`, and provenance (`origin_ref`, `origin_scope`, `promoted_by`, `suggestion_id`). Superseded claims are kept. |
| **Memory** | A personal note (`user`, `feedback`, `project` or `reference` type) owned by one person, private until promoted. Synced from assistants by `origin` and `external_key`. |
| **Change set** | The unit of change: items, status (`proposed`, `merged`, `rejected`), author, source (`ui`, `api`, `harness`, ...), the rule ids that decided it, approvers and a link to any revert. Every item is versioned in the ledger, so history, diffs and revert work for any record. |
| **Suggestion** | A derived curation row (`curation_suggestions` table) with a kind, summary, reason codes, score, source references and a `next_call`. Regenerated idempotently by fingerprint; dismissals and snoozes persist. Also holds the `auto_merged` notices shown to stewards. |
| **Conflict set** | Competing claims for one slot, listed in the Inbox for a decision. |
| **Receipt** | A record of what a principal was shown on each read, with data and policy epochs. |

## Hierarchies

The organisation file can define the firm's topics and any other trees under `hierarchies:` ([guide](guides/hierarchies.md), [ADR-018](adr/ADR-018-firm-hierarchies.md)). Each node is a topic. `context_core/hierarchies.py` reads the file and plans the changes, and `bootstrap.py` applies them at start-up, stopping if a topic in use is missing. A page's topics are the list in `attributes.topics` on its entity, changed through change sets; the store copies the list into `topic_attachments`. `context_core/filing.py` answers what is under a topic for one caller.

## Authentication surfaces

| Surface | Paths | Credential |
|---|---|---|
| SSO | `/api/v1/*` | The portal's headers: a prefix set by the firm, then `User`, `Email`, `App`, `Roles` and `Launch-Id`. Personal access tokens are refused here, so a token cannot mint or revoke tokens. |
| Token | `/mcp/*`, `/agent/v1/*` | `Authorization: Bearer ecl_...` personal access token only. In portal mode a non-`ecl_` bearer is a 401 with no JWT fall-through. These routes are exempt from the portal's sign-in ([runbook 07](runbooks/07-deploy-coolify.md)). |
| Hosted agents | `/agent-mcp` | `Authorization: Bearer ecla_...` agent key only, in every mode, mock included. Also exempt from the portal's sign-in. |

**Sign-in only says who someone is.** `AUTH_MODE` picks how: `mock` (local dev and tests; the only mode with a default user), `portal` (production default, headers from the internal application that hosts the lake and signs people in), `entra_jwt` (the optional `packages/signin` module, installed with the `signin-entra` extra) or `module` (any function named by `ECL_SIGN_IN_MODULE`). A module implements one method, `sign_in(headers)`, and returns a `SignedIn` with a login; it cannot grant groups, stewardship or a wall side. Assistants use personal access tokens in every mode except `mock`. See [ADR-013](adr/ADR-013-viewer-access-and-sign-in-modules.md).

**Access is decided in one place** (`AuthService._admit`), the same for people and assistants. Someone named in the org file is a member. Someone who is not, but has been assigned as a viewer, gets read-only access to what was assigned. Anyone else gets a 403 with the code `no_access`, on every route except the health checks.

| Viewer of | Sees | Assigned by |
|---|---|---|
| A team or business unit | That unit's own public-side pages, not the units above or below it | A steward of that unit, or a firm steward |
| A topic | Firm-wide, public-side pages filed under the topic or anything nested in it. Pages limited to a team stay with the team | A firm steward |
| The firm | All firm-wide, public-side pages | A firm steward |

A colleague can also be made a viewer of a team they are not in. They gain reading only: no layer in their briefing, no vote and no edits. Viewer assignments never open private-side material, whoever holds them. `GET/POST/DELETE /api/v1/viewers` manages them; `GET /api/v1/me` reports `access` (`member` or `viewer`), `viewing`, `viewing_topics` and `can_assign_viewers`. An ended assignment stops working on the next request, tokens included, and stays on record. A colleague's assignments also stop when they leave the org file.

New read paths must use the store methods that take a `principal` (or `PolicyEngine`). `StoreBase._candidate_acl_sets_query` is deliberately wider than what a topic viewer may see and is only safe with the policy check after it. New REST routes and assistant tools are closed to outside viewers until added to `_VIEWER_READS` (`deps.py`) or `VIEWER_TOOLS` (`context_mcp/server.py`).

Tokens are stored hashed, expire after 90 days by default, record `last_used_at` and are managed through `POST/GET/DELETE /api/v1/tokens` and the key button in the web app's top bar. A token acts as its owner.

## Layer model ([ADR-011](adr/ADR-011-organisational-layers-and-promotion.md))

- **Org file as source of truth.** `ECL_ORG_CONFIG` points at a YAML file (see `config/org.example.yaml`) describing the firm, business units, teams (optionally labelled `fund`, `strategy` or `desk`), stewards, members and identities (aliases, optional groups, `wall_side`). It is loaded at start-up into an in-memory `OrgDirectory`; there are no org tables. Edits need a redeploy. Units are upserted as entities (`unit:<id>`) at start-up.
- **Scope ranks** (`bitemporal.SCOPE_RANK`): run 1, user-x-skill 2, user 3, skill 4, project 5, team 6, business unit 7, firm 8. The `convention` status ranks 3. Narrowest layer wins unless a mandatory directive applies above it.
- **Synthetic groups.** Every person receives `firm-all`, `unit:<id>` for each unit in their chain, and `unit:<id>:stewards` for units they steward. Firm stewards also receive `fund-stewards`, the legacy name used by steward checks.
- **One-subject rule.** Every team or business-unit claim, and every promoted firm claim, has the unit's mirrored entity as its subject. Unit entity ACLs are read `unit:<id>` (firm: `firm-all`) and write `unit:<id>:stewards`, so existing steward routing sends approvals to the right stewards. A scope-first guard in `change_service._steward_groups` handles team and BU claims.
- **Generated instructions file.** `GET /agent/v1/layers.md` (token) and `GET /api/v1/layers/me/claude.md` (SSO) render the person's directives with an ETag. Sections run Firm, business unit, Team(s), Personal under the header "Internal only: nothing in the lake is cleared for use outside the firm." and "Lower sections override higher ones, except [MANDATORY] lines, which always apply." Mandatory lines always render; the rest stops at about 6,000 characters with a pointer to `get_layer_context`. `GET /api/v1/layers/me` returns the same layers as JSON.
- **Whitelist.** Only directive claims with status `convention` or `approved_fact` render for firm, BU and team scopes, and only `personal_preference` or `convention` at the person's own user scope. Unverified, candidate, disputed and revoked directives never reach the file. The same rule closed an injection hole: a low-risk auto-merged firm directive that was `unverified_observation` used to resolve; the directive branch now skips unverified, candidate and disputed claims unless explicitly requested.
- **Promotion ladder.** `POST /api/v1/promotions` (and the MCP `promote` tool) moves an item one step: memory to one of the caller's teams, team claim to its business unit, business-unit claim to the firm. Rules: only `approved_fact` or `convention` claims; `user`-type memories never; only a steward of the source unit may promote a claim; one step at a time; text and rationale must pass the secret scan **and** the sensitive-topic check (a failure returns `outcome: rejected` with reasons and creates no change set). The result is a change set with `origin_ref`, `origin_scope`, `promoted_by` and optional `suggestion_id` provenance. Promoted directives become `convention`, facts become `approved_fact`. The wall side is the more restrictive of source and target. Whether it merges at once or waits for stewards is decided by the [approval rules](#approval-rules).
- **Personal memory sync.** `scripts/ecl_sync.py` (stdlib only, `ECL_URL` and `ECL_TOKEN`) pulls `layers.md` and pushes `~/.claude/projects/*/memory/*.md` to `POST /agent/v1/memory/sync` (the Claude Code plugin hooks run a copy in `plugin/scripts/`; the Codex hook only pulls, and the OpenCode and Pi wrappers in `plugin/clients/` fetch the briefing themselves); `GET /agent/v1/memory/state?origin=` returns key and SHA-256 pairs. Items are secret-scanned, `reference` notes are capped at 500 characters, and synced notes land in the person's private layer. See [runbook 01](runbooks/01-claude-code-mcp.md). The script writes the briefing to a file that `CLAUDE.md` or `AGENTS.md` includes; it does not edit those files.

## Configuration

Read by `context_api/settings.py` at start-up. Bad configuration exits with a `Configuration error:` line.

| Variable | Default (dev / production) | Notes |
|---|---|---|
| `ENVIRONMENT` | `dev` / `production` (set by the image) | `dev`, `test` or `production` |
| `CONTEXT_LAKE_DB` | `:memory:` / required | `:memory:` refused in production |
| `ECL_STORAGE` | unset (SQLite at `CONTEXT_LAKE_DB`) | `package.module:function`; reads its own settings, for example `ECL_POSTGRES_URL` |
| `CONTEXT_LAKE_RUNTIME_DIR` | unset | Where the ledger and other runtime files live (image: `/app/data`) |
| `CONTEXT_LAKE_SEED` | `demo` / `none` | `none` or `demo`; demo seeds only an empty store |
| `AUTH_MODE` | `mock` / `portal` | `mock`, `portal`, `entra_jwt`, `module`; `mock` refused in production |
| `ECL_SIGN_IN_MODULE` | unset | `package.module:function`; required when `AUTH_MODE=module` |
| `ECL_PROXY_LOGIN_HEADER`, `ECL_PROXY_SECRET` | unset | Only for the sign-in module `context_signin.proxy:create`: any single sign-on proxy ([runbook 07](runbooks/07-deploy-coolify.md#another-single-sign-on-proxy)) |
| `ECL_PORTAL_APP` | unset | Required when `AUTH_MODE=portal`: the name the portal gives this app |
| `ECL_PORTAL_HEADER_PREFIX` | unset | Required when `AUTH_MODE=portal`: how the portal's header names start, such as `X-Portal-`. No default, because the portal must replace these headers itself |
| `ECL_BASE_PATH` | empty | For example `/ecl` |
| `ECL_ORG_CONFIG` | unset / required | Path to the org YAML: who has access, and the layers |
| `ECL_FEATURES` | empty | Comma list of feature flags (none are currently defined) |
| `ECL_SKILL_PATH` | `plugin/skills/ecl-curate/SKILL.md` under the repository root | Overrides the file served as the MCP server's `curate` prompt. The image ships `plugin/`, so the default works |
| `ECL_ASSISTANT_CHANGES` | `confirm` | `confirm`: what an assistant asks for in a shared layer waits for its user's approval on a signed-in page, then meets the approval rules. `direct`: `promote`, `propose_correction` and `decide` go straight to the rules, without the user's approval |
| `ECL_PUBLIC_URL` | empty | Origin used to build the approval links an assistant shows (`review_url`, `web_url`), with `ECL_BASE_PATH`. Links do not open from a chat without it |
| `ECL_CURATION_MIN_INTERVAL_S` | `30` | Minimum seconds between full curation regenerations; requests in between get the last results. `POST /api/v1/curation/run` forces a run |
| `CONTEXT_LAKE_APPROVAL_RULES` | built-in `approval_rules.yaml` | Path to a replacement rules file (YAML or JSON) |
| `ENTRA_JWKS_URL`, `ENTRA_ISSUER`, `ENTRA_AUDIENCE` | unset | Only for `entra_jwt`; all three are needed or every sign-in is refused |

## Quick start (local development)

Prerequisites: Python 3.14+, Node.js 24+ and [ripgrep](https://github.com/BurntSushi/ripgrep#installation) (`rg`). Everything runs offline with no API keys.

```bash
pip install -c constraints.txt -e ".[dev]"  # or your virtualenv equivalent; see pyproject.toml
(cd apps/web && npm ci)
python scripts/dev.py                # FastAPI on :8000 and Vite on :5173
python scripts/dev.py --backend-only # API only
```

On Windows use `.\.venv\Scripts\python.exe scripts/dev.py` (or `scripts\dev.ps1`). With nothing set you get mock auth, an in-memory database and the demo fixtures. To try layers locally, set `ECL_ORG_CONFIG=config/org.example.yaml`. In mock mode, send `X-Mock-User` to act as a persona.

- UI: `http://127.0.0.1:5173`; API docs: `http://127.0.0.1:8000/docs`; MCP: `http://127.0.0.1:8000/mcp/`.
- Optional `.env` at the repository root (never committed) is loaded without overriding existing variables.

## Testing

- `pytest -q --ignore=tests/e2e`: Python suite (unit, integration, security red-team, layers, promotions, auth modes, migrations).
- `cd apps/web && npm test`: frontend unit tests (vitest).
- `python scripts/verify.py`: master offline runner (fixture integrity, LF line endings, the numbered oracles including the Playwright end-to-end and accessibility run). Writes `data/local/verify_summary.json`.
- Tests that need other auth modes build apps with explicit arguments, because the test configuration pins `AUTH_MODE=mock`.

## Approval rules

Every change set item is matched against `packages/core/context_core/approval_rules.yaml` (or the file named by `CONTEXT_LAKE_APPROVAL_RULES`) from top to bottom. The first matching rule decides the item, and a change set needs the strictest outcome of its items. `GET /api/v1/approval-rules` shows the live rules. Match keys include `kinds`, `record_types`, `ops`, `sources`, `wall_sides`, `epistemic_statuses`, `crosses_wall`, `author_is_owner`, `author_is_steward`, and the layer-aware keys added in phase 2: `scope_types`, `channels`, `mandatory`, `content_clean`, `lasting`, `small_fix`, `firm_wide`, `min_corroborators` and `source_memory_types`. The server works out `content_clean`, `lasting`, `small_fix`, `firm_wide` and `min_corroborators`; they are never taken from a request. A misspelt key stops the server from starting. An auto rule without `lasting` never takes a possibly moving figure from an assistant.

| Rule | Effect |
|---|---|
| `wall-crossing` | Compliance and a steward must both approve. Also applies to anything a private-side author changes on the public side; public-side people do not see the request until compliance approves it. Compliance approvers therefore need private-side or above-the-wall access |
| `assistant-private-side`, `assistant-firm-wide`, `assistant-contract-term` | Anything an assistant asks for that is on the private side, that the whole firm reads, or that holds a figure which may be a contract term: a steward other than the person it works for ([ADR-021](adr/ADR-021-small-fixes-and-second-stewards.md)) |
| `assistant-small-fix` | A small fix to a page of a team or business unit (a listed spelling slip, a dead wiki link, a later "last checked" date): the steward whose assistant suggested it may approve it alone, and it is saved when they do. The same goes for the steward who made a hosted agent's key; another steward approves everything else that agent proposes |
| `new-page` | A new page always waits for a steward of the unit that will read it, in the web inbox. A steward may confirm their own |
| `personal-owner` | People edit their own memory and watchlist freely (automatic) |
| `agent-proposal-low-risk` | Assistants may add public-side, non-mandatory observations, candidate SOPs and disputes as facts, unless the whole firm reads them (automatic) |
| `harness-team-corroborated` | **Auto-merge**: assistant **fact** (channel `fact`; directives never auto-merge) at team layer, public side, not mandatory, `content_clean`, status `approved_fact` or `convention`, from a `feedback`, `project`, `reference` or `note` memory, with at least 2 server-verified corroborators, counted against the source memory, which the statement must still match. Marked `grants_steward_authority` |
| `harness-team-steward` | **Auto-merge**: the same, when the author is a steward of the target team |
| `harness-team-steward-correction` | A team steward's assistant may correct or retire a public-side team fact (automatic). A changed or retired rule waits for the web inbox |
| `harness-upper-layer-review` | Assistant statements at business-unit level: one steward, decided in the web inbox, self-approval allowed |
| `harness-mandatory-review` | Mandatory directives from an assistant: one steward, web inbox |
| `harness-team-review` | Other team-layer assistant proposals (directives, demote copies): one steward, web inbox, self-approval allowed, never grants authority |
| `agent-privileged`, `vocabulary`, `private-side` | Steward review |
| `steward-self` | A steward editing what they steward is automatic and recorded |
| `low-risk-claim`, `default-review` | Unverified observations are automatic; everything else needs one steward |

**Who counts as a steward of a record** is read from the record as it stands, never from the groups named in the change. A new page or note belongs to the stewards of the one unit that will read it, or to the firm's stewards. Changing a record's readers or owners goes to the firm's stewards, unless it stays with the same unit. Pages for teams, business units and sign-ins come from the organisation file only. A layer claim must name a unit of its own kind. A firm-wide fact needs a firm steward, or a writer of its page who is not a team or business-unit steward. Settling a disagreement needs a steward of the layer the facts belong to. Assistants cannot approve pages, notes, topics or terms; that happens in the web inbox. Stewards are looked up again when a change is approved. A team or business-unit claim that people outside the unit can read needs a firm steward.

**Ids.** The server names every new record: it adds an ending to the id and key a request gives, and ignores a `claim_id`. So a request can never land on a record its author cannot read, and gives the same answer whether one exists or not. A claim supersedes only claims with the same readers, and a disagreement is reported only against claims the writer can read. A claim with other readers than is usual for its layer has a history of its own. Opening a database made by an earlier version moves such histories, and changes still waiting on them, to that key; nothing is deleted. A page or note keeps its key for good. A private-side approver cannot leave a comment on a change the public side can read, because a comment is not reviewed.

### Auto-merge policy and `grants_steward_authority`

The policy ([ADR-012](adr/ADR-012-agent-driven-curation.md)): the user layer is automatic. A team-layer proposal from an assistant, once its user has approved it, merges without a steward only through the two `harness-team-*` rules above. Business unit, firm and mandatory items always wait for a steward. Private-side or wall-crossing changes follow the existing compliance rules and are never automatic. Every auto-merge writes an `auto_merged` notice for the unit's stewards (shown under "Recent auto-merges") and can be reverted.

An auto-approved change set is normally applied as its author. `ChangeSetService` lifts the author to the record's steward groups only when every deciding rule is marked `grants_steward_authority` (only `harness-team-corroborated`) or the author already holds that authority through the rule (`author_is_steward` or `author_is_owner`). This is how a corroborated note from a non-steward can be written to a team layer without giving that person steward rights anywhere else. A rule that is not marked never raises authority.

## Curation

`context_core/curation.py` reads every personal memory and every current team, business unit and firm claim server-side and produces suggestions. Detectors (similarity is token-set overlap, no model):

| Kind | Meaning | Goes to |
|---|---|---|
| `promote_corroborated` | At least two teammates (same team, same wall side, team of three or more) hold a similar note. The owner sees the count only | The note's owner |
| `promote_feedback` | A `feedback`, `project` or `reference` note that reads as a durable fact or convention | The note's owner |
| `already_covered` | A note repeats a claim already in an upper layer | The note's owner |
| `roll_up` | The same statement is a claim in two or more teams of one business unit | Stewards of those teams |
| `demote` | A layer claim that reads as personal or names a single child unit | Stewards |
| `conflict` | A narrower claim seems to contradict a wider one | Stewards |
| `origin_retracted` | A promoted claim whose origin note was deleted or changed, or whose origin claim was corrected | Stewards of the target |
| `shadowed` | A narrower claim with exactly the text of a wider claim | Stewards |

Suggestions are regenerated when the data epoch changes (on inbox reads) or on demand by a steward (`POST /api/v1/curation/run`). Text that fails the secret scan or the sensitive-topic check is never suggested, and nothing private-side is suggested for a public-side layer.

**Sensitive-topic check** (`content_checks.find_sensitive`): case-insensitive keyword and pattern matching with word boundaries over nine categories: `leaver`, `redundancy`, `hr_performance`, `compensation`, `health`, `personal_circumstances`, `legal_personal`, `mnpi`, `client_confidential`. It returns category names and never echoes the text. It runs on promotion and correction text and rationale, on `flag` descriptions, and before auto-merge (`content_clean`). The secret scan (`find_secrets`) covers cloud and AI-provider keys, tokens, JWTs, private keys, password assignments, credentials in URLs and `ecl_` tokens. Both are code, not configuration: changing a category means editing `content_checks.py` ([runbook 08](runbooks/08-curation-operations.md)).

**Corrections** (`promotions.propose_correction`): `correct` replaces the text, `retire` revokes the claim, `demote` creates the claim one layer down (firm to a business unit, business unit to one of its teams, team to the proposer's personal memory) and retires the original, `personalise` copies it to the proposer's personal memory and retires it. `demote` and `personalise` open **two** change sets (the new copy and the retirement); the result carries the retirement as the main change set plus `related_change_set_ids`, and is `auto_merged` only when both merged.

## Usage counts ([ADR-019](adr/ADR-019-usage-counts.md))

`context_core/usage.py` counts page reads and searches in memory and saves daily totals by team in the `usage_pages` and `usage_searches` tables, and searches that name one of the firm's own topics by week in `usage_topics`. No person and no search words are recorded, nothing leaves the lake's database, and totals are removed after 180 days. `usage_report.py` turns them into the stewards' report, up to yesterday. Groups of fewer than three people, stewards aside, are counted with the unit above, or not at all. Activity beyond the public side stays with its own team.

## Tools and switches ([ADR-022](adr/ADR-022-tool-labels-and-switches.md))

`context_core/assistant_tools.py` is the one list of tools for both servers: title, group and the standard MCP labels. A tool that is not in it cannot be registered. `assistants.switched_off` in the organisation file turns groups or single tools off. The MCP middleware and `token_principal` (through `ASSISTANT_ROUTES` in `deps.py`) refuse them, and `tools/list` leaves them out. The Tools screen is drawn from the running servers.

## Hosted agents ([ADR-020](adr/ADR-020-hosted-agents.md))

Agents listed in the organisation file work for one unit on one side, let in by a key its steward made. `context_core/agents.py` holds the two rules (they write only where the readers are exactly their own, and never decide), which `ChangeSetService` checks on every change. `agent_work.py` finds what there is to look at by fixed rules, and `agent_service.py` does the keys, findings, limits and log (tables `agent_keys`, `agent_findings`, `agent_log`). The tools at `/agent-mcp` are `list_work`, `search`, `read`, `report`, `propose_fix` and `review_change`. The runner in [`agents/`](../agents/README.md) is a separate package outside the image.

## MCP tools

Served at `{base}/mcp/` with a personal access token. The server's instructions are a short text (how to find things, and what never to promote), because clients load them into every session. The full guidance, `plugin/skills/ecl-curate/SKILL.md`, is the `curate` prompt. Every answer comes as structured data and as plain text, for clients that show only text. Writes carry source `harness`.

| Tool | Purpose |
|---|---|
| `get_context(task?)` | Layered briefing as markdown, `etag`, the caller's units and `pending` counts (suggestions, awaiting approval, conflicts). |
| `search(query, layer?, kind?, limit?, match?, ignore_case?, topics?)` | Search claims, the caller's own memories and pages. `match` is `words` (default), `exact` or `regex`. Results carry id, kind, title, url and `ref` (for `read`), and where there is something to say `snippet` (cut around the words that matched), `passage` (the line of a page's record that matched), `layer`, `also_called` and `topics`; `more` says whether anything was left out, and `complete` that every page with all the words is shown. The `topics` of the answer explain the firm's terms in the query: `about`, `also_called` and `path`. With `words`, the words can be in different statements on a page or name a topic it is filed under. Pages with every word come first; then pages the query names; for partial matches `matched` lists the words the page has. Without a `limit`, few partial matches are listed. A statement carries its page's `matched`, because the other words may be in the next statement. `topics` keeps to pages and guides under those topics |
| `read(id, lines?)` | Whole item, or just the lines of a `ref` or a range such as `20-60`. Pages, topics, teams, guides (playbooks and procedures), claims, notes, change sets and suggestions, and `glossary` for the firm's terms. Markdown plus `lines`, `contents`, `version`, `ref` (the lines shown, to quote), `links`, `backlinks` and provenance for a claim, memory, change set (`cs-...`), suggestion (`sug-...`; only the owner or a steward of the target), or a page by entity id or canonical key |
| `remember(key, content, memory_type, description?, delete?)` | Save, update or delete a personal memory (automatic). |
| `sync_memories(origin, items, supersede_missing?)` | Mirror local memory files into the personal layer |
| `curation_inbox(role, limit)` | Suggestions, change sets awaiting the caller, conflicts and recent auto-merges. `role` is `mine` or `steward` |
| `promote(source_id, target_unit, channel, statement, rationale, suggestion_id?)` | Propose a one-step promotion. Returns `outcome` `waiting_for_you` with `proposal_id` and `review_url`, or `rejected` with `reasons`. Items gather in one waiting proposal. With `ECL_ASSISTANT_CHANGES=direct`: `auto_merged` or `awaiting`, `change_set_id` and `approvers` |
| `propose(title, items, reason?, skill?)` | The one call for skills: 1 to 50 items the user then approves on a signed-in page ([ADR-017](adr/ADR-017-proposals-from-assistants.md)). Item: `key`, `kind` (`note`, `fact`, `rule`, `page`, `correct`, `retire`, `gap`, `promote`, or a record: `system`, `data_source`, `sop`, `profile`), `to`, `title`, `text`, `page`, `claim_id`, `based_on`, `reason`, `quote` with `quote_from` (words on a lake page, which the server checks) or `evidence` (one line, shown as not checked), `fields`. Returns `proposal_id`, `review_url` and a status per item; `read(proposal_id)` gives the results. Chat clients that support MCP Apps draw a card (`ui://context-lake/proposal.html`) that shows the items and opens the page; others show the link |
| `propose_correction(claim_id, action, rationale, new_statement?, target_unit?)` | `correct`, `retire`, `demote` or `personalise`; same result shape. In `direct` mode, plus `related_change_set_ids` for demote and personalise |
| `flag(subject, kind, description)` | Record a `gap`, `stale`, `wrong` or `contradiction` as a quarantined team observation. Returns `{id, kind, scope}`, or `{outcome: "rejected", reasons}` when the text holds a secret or sensitive topic |
| `decide(id, decision, note?)` | Approve, reject, dismiss or snooze a suggestion (`sug-...`), or reject a change set (`cs-...`). Approving a suggestion that changes a shared layer makes a proposal for the user. Approving a change set returns `refused` and a `web_url`; in `direct` mode, ordinary public-side team facts by someone else can be approved here |
| `find_data(what)` | Where a figure or data set lives, who owns it, how to get it and which procedures use it ([ADR-016](adr/ADR-016-pointers-procedures-and-profiles.md)). Never the figure |
| `domain_work(about, limit?)` | What the pages of one of the caller's teams, or of a topic, leave open, get wrong or contradict: the rules of the hosted agents on what the caller may read, plus the open questions in their own records ([ADR-023](adr/ADR-023-contributing-from-your-own-work.md)). Changes nothing |
| `contribute_guide(role?, area?, scheduled?)` | The steps for sharing what a person knows, or for being the librarian of an area. The same texts and skills as the pasted line. Also as the prompts `contribute` and `librarian`. Changes nothing |
| `read_wiki_structure(side?, entity_types?, topic_slug?, topics?, hierarchy?, limit?, offset?)` | Browse the pages the caller may read, by entity type. Starts with the topics. A large lake answers with page counts by type first |

These fifteen are the whole surface. The resource `context://memory/me` returns the caller's personal notes.

### Records: systems, data sources, procedures and profiles ([ADR-016](adr/ADR-016-pointers-procedures-and-profiles.md))

- **Shape.** `context_core/records.py` defines four kinds of structured record. A shared one is an ordinary page with the record in `attributes["record"]`; a personal one is a private note with the record as front matter. Links hold `{ref, name}` and are resolved as the reader, so nobody learns of a page they cannot open. "Used by" is worked out on each read.
- **Saving.** `record_service.plan_record` checks a record and returns the change without writing; `save_record` files it through the usual approval rules. Without an id, a unit's existing profile, system or data source is added to; with an id it is rewritten.
- **Moving figures.** `moving_numbers.py` spots a measure joined to a value. Every change to a shared layer is refused if it holds one, and the answer points to sources on file. Undo is exempt.
- **Moving up.** One step at a time. Inbox suggestions tell a person when teammates hold a similar procedure (a count only), and stewards when sister teams do.

### Finding things ([ADR-014](adr/ADR-014-search-and-line-references.md))

An assistant opens as little as it needs: the briefing, then a search or the page counts, then the exact lines.

- **References.** `issuer:harbourline@3f9c21ab#L24` is line 24 of that version of a page; `read` says so if the page has changed since. `issuer:harbourline#clm-0123` is wherever that claim sits now, and is what search results and links between pages use. `read` returns the first form for the lines it shows. A reference is read with three lines either side, and lists only the links on those lines.
- **Contents.** `read` gives every page a contents list: each section with its lines, how many entries it has and the first few things in it. Topics (`read("topic:financial")`), teams and business units (`read("unit:team-a1")`) have one too: the topics or teams directly inside, guides, then pages by type with one line each. It goes one level down and names at most ten pages of a type, then says how to list the rest. `read_wiki_structure` starts with the top-level topics. The web app gets the same lists from `contents` on `GET /api/v1/wiki/pages/{key}` and from `GET /api/v1/topics/{slug}/contents`. They are built from what the caller may read, counts included.
- **Long items.** `read` returns at most 200 lines at a time.
- **Search.** `context_query/text_search.py` pipes text to ripgrep. Text is grouped by the access needed to read it, only groups the caller holds are searched, and every match is read again from the store as the caller. Shared text is held in memory, never on disk, and rebuilt on the first search after a change. Personal notes are read for their owner on each search and are not in the shared text.
- **Speed.** `python scripts/bench_navigation.py` times it on 5,000 invented pages, and `scripts/load_test.py agents` with many assistants at once.
- **Do agents find their way?** `evals/navigation` has an invented firm, questions with known answers, and `agent.py`, which lets any agent answer them through the assistant tools and marks the calls it made.

## REST routes (SSO surface unless noted)

| Area | Routes |
|---|---|
| Records | `GET/POST /api/v1/records` (`kind`, `layer`, `query`), `GET /api/v1/records/{id}`, `GET /api/v1/find-data?what=` |
| Identity and tokens | `GET /api/v1/me`; `POST/GET /api/v1/tokens`, `DELETE /api/v1/tokens/{id}` |
| Wiki | `GET /api/v1/wiki/pages`, `GET /api/v1/wiki/pages/{key}` (`?format=markdown`, `as_of`, `side`), `POST /api/v1/wiki/ask`, `GET/PUT /api/v1/wiki/templates` |
| Hierarchies and filing | `GET /api/v1/hierarchies` (trees with counts), `PUT /api/v1/filing/{key}` with `{"topics": [...]}`; `topics=a,b` on `/api/v1/wiki/pages` and `/api/v1/search` |
| Entities, topics, graph, search | `/api/v1/entities`, `/api/v1/topics` (and `/{slug}/items`), `/api/v1/graph`, `/api/v1/map/impact/{id}`, `/api/v1/search`, `/api/v1/vocabularies` |
| Layers | `GET /api/v1/layers/me`, `GET /api/v1/layers/me/claude.md`; token surface: `GET /agent/v1/layers.md` |
| Promotion and curation | `POST /api/v1/promotions`; `GET /api/v1/curation/inbox?role=`; `POST /api/v1/curation/suggestions/{id}/{accept\|dismiss\|snooze}`; `POST /api/v1/curation/run` (stewards); `POST /api/v1/corrections` |
| Tools of both MCP servers | Signed in: `GET /api/v1/tools`. Token: `GET /agent/v1/tools`. Labels, inputs and what is switched off ([guide](guides/tools-for-assistants.md)) |
| Usage | `GET /api/v1/usage?days=30\|90\|180` (stewards); `POST /api/v1/page-requests` (public-side members) |
| Hosted agents (stewards) | `GET /api/v1/agents`, `/agents/log`, `/agents/findings`; `POST /api/v1/agents/findings/{id}/{done\|dismiss}`; `POST /api/v1/agents/keys`, `DELETE /api/v1/agents/keys/{id}`. For the agents: MCP at `/agent-mcp` |
| Proposals from assistants | Signed in: `GET /api/v1/proposals`, `GET /api/v1/proposals/{id}`, `POST .../approve`, `POST .../decline`. Token: `POST/GET /agent/v1/proposals`, `GET /agent/v1/proposals/{id}`, `POST .../withdraw`. No token route approves |
| Change sets and history | `/api/v1/change-sets` (`/{id}/approve`, `/reject`, `/revert`), `/api/v1/approval-rules`, `/api/v1/history/...` |
| Claims, conflicts, inbox | `/api/v1/claims`, `/api/v1/conflicts` (`/resolve`), `/api/v1/inbox` (quarantined observations: approve or reject) |
| Personal context | `/api/v1/memory/me`, `/api/v1/memory/notes`, `/api/v1/memory/watchlist` |
| Reading and notes over plain HTTP (token) | `GET /agent/v1/context`, `/search`, `/read`, `/find-data`, `/inbox`, `/domain-work`; `POST /agent/v1/notes`, `/flags`. The same functions as the MCP tools, for agents without MCP ([runbook 10](runbooks/10-skills-that-propose.md)). Viewers may use the first three |
| Contributing (token) | `GET /agent/v1/contribute.txt`, `/librarian.txt` and `/skills.zip` ([guide](guides/contribute.md)) |
| Assistant sync (token) | `POST /agent/v1/memory/sync`, `GET /agent/v1/memory/state?origin=`, MCP at `/mcp/` |
| Operations | `GET /healthz` (unprefixed), `/api/v1/health`, `/api/v1/events` and `/api/v1/stream` (live updates) |

## Web app

`apps/web` (React, Vite, light and dark themes with a header toggle; the theme is applied before first paint). A sidebar holds the main sections and a page tree; the tree's groups come from the parents in the entity-type vocabulary (`utils/pageTree.ts`). Screens: **Home** (inbox count, your teams, a filterable page table), a **page** per entity (facts table, disagreement banner, related pages, "Linked from", sources, contents list), **Inbox**, **My notes** (route `context`), **Rules** (route `layers`: which layers apply and the briefing preview), **Topics**, **Graph** and search on Ctrl+K or Cmd+K. **Edit** opens the facts in a side panel; on a page with no facts, and on a procedure, system, data source or profile, it opens the page's own fields (`PageEditDialog.tsx`, sent as an entity change set). **History** opens the side panel. Guides open as pages from `GET /api/v1/guides/{id}`. The Inbox's **Sent by you** list uses `GET /api/v1/change-sets?mine=true`. A reader who is not a steward suggests a new value there; it is sent as a `claim_update` change set through `POST /api/v1/change-sets`, so the approval rules decide what happens, as they do for every other change. **New page** (beside the page tree) takes a title, a short text, a kind and one of the reader's own units. `GET /api/v1/new-page` lists the choices and `POST /api/v1/new-page` files the change set; the server sets readers, stewards and wall side (`context_core/new_pages.py`). A unit is offered only if one of its stewards could read the page. Viewers get no new page, edit, history, inbox, notes or rules screens (`utils/access.ts`), and the change-set service refuses a suggestion on anything a person can read only as a viewer. The help menu explains the current page and replays the guided tour, which also opens once on first visit. **Topics** shows the hierarchies as trees with one search box (`TopicsIndex.tsx`); a topic page can be narrowed by another hierarchy, and **Edit topics** on a page files it. Topic pages show the contents route's sections, and `components/ContentsRows.tsx` turns the assistant-facing lines into links. Stewards also get a **Viewers** panel in the account menu, over `/api/v1/viewers`. Stewards see **Usage** in the sidebar (`UsageView.tsx`): the pages they look after that are used most, those that are hard to find, those probably not needed, and how searches end. They also see **Agents** (`AgentsView.tsx`): the hosted agents for their units, their keys and what they did. The account menu manages access tokens and shows the wiki on an earlier date. Status codes and field names are put into plain words in `utils/labels.ts`. Pages are cut by wall side, so a public-side page never carries private-side material ([ADR-009](adr/ADR-009-entity-pages.md)).

## Removed components

Phase 2 simplification (2026-12-11): the Code Mode sandbox, the snapshot compiler and `context_sdk`, the DeepAgents harness and viewport agent, skill subscriptions, push and SEP-3415 events with the event log, wall-aware tracing (LangSmith, OpenTelemetry), the old curator and knowledge factory, uploads and PDF triage, the table view, and releases and channels. Change sets, history and revert stay. Everything is recoverable from commit `d84b071` in the original development history, which published copies leave out; the ADRs for these carry a superseded note.

Earlier removals: the OKF Markdown vault store and runtime adapter hot-swap, and the LangSmith Context Hub export and import ([ADR-008 second](adr/ADR-008-context-hub-export-import.md), superseded). ADR-002 still describes the OKF store as originally designed; read it as history.

Simplification (2026-12-22): ten older assistant tools (including `lookup`, `resolve_context` and `ask_wiki_question`), the second search engine, the leftover release and channel code, the unused endpoints `/llms.txt`, `/agents`, `/api/v1/config/adapters`, `/api/v1/map/graph`, `/api/v1/context/bundle` and `/api/v1/context/resolve`, and the direct memory-promotion endpoint. Read a page with `as_of` and `recorded_as_of` to replay history.

## Deployment

One container (see `Dockerfile`): the web app is built in a Node stage, then the Python image installs the packages editable at `/app`, copies `fixtures/` and `plugin/` (the MCP server reads the curate skill from there), and runs a single `uvicorn` worker as an unprivileged user with data under `/app/data`. It sits behind the firm's SSO proxy at `/ecl`; the token routes are exempt from the proxy and enforce `Bearer ecl_` tokens themselves. See [runbook 07](runbooks/07-deploy-coolify.md) for settings and the acceptance checklist, [runbook 06](runbooks/06-backup-restore.md) for backups, and [runbook 08](runbooks/08-curation-operations.md) for steward operations.

## Quick start (local development)

Prerequisites: Python 3.14+, Node.js 24+ and [ripgrep](https://github.com/BurntSushi/ripgrep#installation) (`rg`). Everything runs offline with no API keys.

```bash
pip install -c constraints.txt -e ".[dev]"  # or your virtualenv equivalent; see pyproject.toml
(cd apps/web && npm ci)
python scripts/dev.py                # FastAPI on :8000 and Vite on :5173
python scripts/dev.py --backend-only # API only
```

On Windows use `.\.venv\Scripts\python.exe scripts/dev.py` (or `scripts\dev.ps1`). With nothing set you get mock auth, an in-memory database and the demo fixtures. To try layers locally, set `ECL_ORG_CONFIG=config/org.example.yaml`. In mock mode, send `X-Mock-User` to act as a persona.

- Web app: `http://127.0.0.1:5173`; API docs: `http://127.0.0.1:8000/docs`; MCP: `http://127.0.0.1:8000/mcp/`.
- Optional `.env` at the repository root (never committed) is loaded without overriding existing variables.

## Testing

- `pytest -q --ignore=tests/e2e`: Python suite (unit, integration, security, layers, promotions, curation, auth modes, migrations).
- `cd apps/web && npm test`: frontend unit tests (vitest).
- `python scripts/verify.py`: master offline runner (fixture integrity, LF line endings, the numbered oracles including the Playwright end-to-end and accessibility run, which also regenerates `docs/screenshots/`). Writes `data/local/verify_summary.json`.
- Tests that need other auth modes build apps with explicit arguments, because the test configuration pins `AUTH_MODE=mock`.

## Documentation

- Start with the [README](../README.md); the standalone [explainer](explainer/index.html) walks through the same ideas visually.
- Taking the code into a firm's own Git host and network: [Your own copy](guides/own-copy.md); packages and licences: [Third-party packages](third-party.md).
- Guides: [Curation user guide](guides/curation-user-guide.md); [Create your baseline](guides/baseline-user-guide.md) (the `ecl-baseline` skill; try it on invented data with `python scripts/try_baseline.py`); [plugin and skills](../plugin/README.md); research note [LLM Wiki and layered context](research/llm-wiki-and-layered-context.md).
- Deferred work: [TODO.md](../TODO.md).

### Architecture Decision Records
- [ADR-001: Four-Plane Ontology, Bitemporal Model & Stratified Precedence](adr/ADR-001-ontology-and-bitemporal-model.md)
- [ADR-002: Hexagonal Ports & Adapters](adr/ADR-002-hexagonal-ports-and-adapters.md) (the OKF store and hot-swap parts are removed)
- [ADR-003: Security, MNPI Walls, Split Claim/Evidence ACLs, Identity & Receipts](adr/ADR-003-security-mnpi-acls-and-identity.md)
- [ADR-004: Dual FastMCP Surface, Server-Side Code Mode & DeepAgents Harness](adr/ADR-004-dual-mcp-codemode-and-agents.md) (superseded)
- [ADR-005: Minimalist UX, Diagnostic Graph & Shared `/api/v1` Contract](adr/ADR-005-minimalist-ux-and-diagnostic-graph.md)
- [ADR-006: Wall-Aware OpenTelemetry Tracing & LangSmith Export](adr/ADR-006-wall-aware-tracing-and-langsmith.md) (superseded)
- [ADR-007: Git-like Version Control for Context](adr/ADR-007-context-version-control.md)
- [ADR-008: Editable Taxonomy and Access Checks in the Query](adr/ADR-008-editable-taxonomy-and-acl-sets.md)
- [ADR-008 (second): LangSmith Context Hub Export, Import and Migration](adr/ADR-008-context-hub-export-import.md) (superseded)
- [ADR-009: Entity Pages Built from Claims](adr/ADR-009-entity-pages.md)
- [ADR-010: Skill Subscriptions, Push and FastMCP 4.2](adr/ADR-010-skill-subscriptions-push-and-fastmcp-4-2.md) (superseded)
- [ADR-011: Organisational Layers and the Promotion Ladder](adr/ADR-011-organisational-layers-and-promotion.md)
- [ADR-012: Agent-Driven Curation](adr/ADR-012-agent-driven-curation.md)
- [ADR-013: Viewer Access and Sign-in Modules](adr/ADR-013-viewer-access-and-sign-in-modules.md)
- [ADR-014: Search and Line References for Assistants](adr/ADR-014-search-and-line-references.md)
- [ADR-016: Pointers, Procedures and Profiles](adr/ADR-016-pointers-procedures-and-profiles.md)
- [ADR-017: Proposals from Assistants](adr/ADR-017-proposals-from-assistants.md)
- [ADR-018: The Firm Defines Its Hierarchies in the Organisation File](adr/ADR-018-firm-hierarchies.md)
- [ADR-019: Count What Is Used, by Team](adr/ADR-019-usage-counts.md)
- [ADR-020: Hosted Agents Report and Propose, People Decide](adr/ADR-020-hosted-agents.md)
- [ADR-022: Every Tool Is Labelled, and a Firm Can Switch Tools Off](adr/ADR-022-tool-labels-and-switches.md)
- [ADR-023: Contributing From Your Own Work](adr/ADR-023-contributing-from-your-own-work.md)
- [ADR-024: Evidence That Can Be Checked](adr/ADR-024-evidence-that-can-be-checked.md)

### Operational Runbooks
- [01: Claude Code: plugin, MCP and memory sync](runbooks/01-claude-code-mcp.md)
- [02: Codex: skills, MCP and layers](runbooks/02-codex-mcp.md)
- [06: Backup and restore](runbooks/06-backup-restore.md)
- [07: Deploy on Coolify](runbooks/07-deploy-coolify.md)
- [08: Curation operations for stewards](runbooks/08-curation-operations.md)

## Screenshots

Captured by the end-to-end run at 1440x900.

![Home](screenshots/wiki-light.png)
![Graph: fund hierarchy](screenshots/graph-funds.png)
![Graph: topic lens](screenshots/graph-reverse-topic.png)
![Inbox](screenshots/inbox-triage.png)
![Guided tour](screenshots/tour-step.png)
![Search](screenshots/search-cmdk.png)
![Conflict inspector with redacted evidence](screenshots/inspector-conflict-redacted.png)
![My notes](screenshots/personal-memory.png)
