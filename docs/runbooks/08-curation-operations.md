# Runbook 08: Curation operations for stewards

For stewards (people who look after a team, business unit or the firm layer) and the operators who support them. It covers running curation, reviewing and reverting automatic merges, tuning the sensitive-topic checks and reading the approval rules. Background: [ADR-012](../adr/ADR-012-agent-driven-curation.md), the [technical overview](../technical-overview.md#curation) and the [user guide](../guides/curation-user-guide.md).

## What happens without you

- People's assistants keep each person's own layer tidy and ask them to approve durable facts and conventions for the team layer. The server runs deterministic checks. Once the person has approved, the approval rules decide: automatic merge, or wait for a steward. (`ECL_ASSISTANT_CHANGES=direct` leaves out the person's approval.)
- Suggestions are generated when the data changes (the first inbox read after a change refreshes them) and when you ask for a run. There is no scheduled nightly run yet ([TODO.md](../../TODO.md)).
- You see only items for the units you steward. Corroboration is never shown to you: owners see a count, and nobody sees other people's text or names.

## 1. Running curation

1. Open the **Inbox** in the web app. Stewards see their units' items alongside their own.
2. To force a refresh (for example after a bulk sync), call `POST /api/v1/curation/run` while signed in as a steward. It regenerates suggestions for everyone and returns counts by kind. Non-stewards get 403.
3. Assistants read the same data with `curation_inbox(role="steward")`. By default it cannot approve anything: `decide` hands back a link. With `ECL_ASSISTANT_CHANGES=direct` a steward's assistant can approve ordinary team-level items, but directives, mandatory rules, business-unit, firm and private-side items are approved **only in the web app**: the tool answers `refused` with a `web_url`. Set `ECL_PUBLIC_URL` so those links are complete.

### Suggestion kinds you will see

`roll_up` (the same statement sits in several teams of one business unit: consider a business-unit claim), `demote` (a layer claim reads as personal or names a single child unit), `conflict` (a narrower claim seems to contradict a wider one), `origin_retracted` (a promoted claim's source note was deleted or changed, or its origin claim was corrected), `shadowed` (a narrower claim repeats a wider one word for word). Each card has actions: accept (which runs the suggested promotion, correction or deletion; conflicts and auto-merge notices are just acknowledged), dismiss (stays dismissed) or snooze (7 days by default).

## 2. Approving and rejecting

- **Awaiting my approval** lists change sets you may approve. Approve or reject with one click. Each card shows the proposer, the source (an assistant or a person), the rule that routed it and the text.
- Business-unit and firm items, and mandatory directives, always arrive here. For a team or business unit, you may confirm your own assistant's new pages, facts and rules here.
- **A second steward decides** when your own assistant asks for something the whole firm reads, something on the private side, a figure that may be a contract term, or any edit to an existing page that is more than a small fix. The same goes for a hosted agent whose key you made. If you are the only steward, make the change yourself in the web app.
- **Small fixes to a page are yours alone:** a listed spelling slip, a dead link to a wiki page, or a later "last checked" date. They are saved when you approve your assistant's proposal. The lake decides what counts by fixed rules ([ADR-021](../adr/ADR-021-small-fixes-and-second-stewards.md)).
- Anything private-side or crossing the information barrier also needs compliance (`compliance-oversight`); it is never automatic.

## 3. Reviewing automatic merges and reverting

1. **Added automatically** in the Inbox lists what merged into your units without a human, each with its title and link. Check these regularly, especially in the first weeks.
2. Open the item. If it should not be there (wrong, too specific, a personal preference, or sensitive), click **Undo**. This creates a revert change set that restores the previous state; history is kept. The same is available from the page's history and as `POST /api/v1/change-sets/{id}/revert`. Reverting is itself a change set and follows the approval rules.
3. If the same kind of note keeps slipping through, tighten the checks (section 4) and tell the team to keep that kind of material personal. To retire or correct a live claim without a revert, use the page's actions or an assistant's `propose_correction` (`correct`, `retire`, `demote`, `personalise`).
4. Look at the provenance: every promoted claim records where it came from (`origin_ref`, the proposer and any suggestion), and the page shows it.

## Deciding what to look after

Open **Usage** in the sidebar about once a month. It covers the pages you look after.

- **Used most:** keep these right first. One marked "Check it is still right" has not changed for six months.
- **Hard to find:** no reads were counted, but the reason may be the page and not the need. Improve the title or summary, file the page under a topic, or link to it from another page. Look again a month later.
- **Probably not needed:** people could find these, and no reads were counted. Ask before you retire one. People you cannot see here may use it, and some pages are needed only once a year, so choose "Last 6 months" first.
- **What people search for:** topics from the organisation file. Many searches that came up short on a topic mean that it needs a page.
- **How searches end** and **Searches by team:** where a team's searches often come up short, ask what they were looking for, then add a page or put their words on the page that has the answer. The words of a search are never kept. Teams that you do not look after are one line, "Other teams". People can send them with **Ask for a page**: those requests are in your inbox under "Not yet verified". Write the page, then press **Done**.

Counts are by team, never by person, and run up to yesterday (added at 00:15 UTC). Counting starts on the day this version is deployed: wait about two weeks before you act on it.

## Hosted agents

If your firm hosts [agents](../guides/hosted-agents.md), what they find is in your Inbox under **Found by agents**, and what they propose is under **Waiting for approval**. Nothing they do takes effect without a steward. The **Agents** screen is where you make and revoke their keys and see what they did.

## 4. Tuning the sensitive-topic checks

The checks are keyword and pattern rules over nine categories (leaver, redundancy, hr_performance, compensation, health, personal_circumstances, legal_personal, mnpi, client_confidential). They are deliberately a floor: they miss some wording and flag some harmless text. The assistant's skill (`plugin/skills/ecl-curate`) carries the same list and adds judgement.

- **Where:** `packages/core/context_core/content_checks.py` (`_SENSITIVE_PATTERNS`, `SENSITIVE_CATEGORIES`). There is no runtime setting; a change is a code change, reviewed and redeployed. Add a test for each pattern you add or loosen.
- **What they affect:** promotion and correction text and rationale (a hit returns `outcome: rejected` with reasons such as `sensitive topic: compensation (...)`, and no change set is created), `flag` descriptions, the auto-merge decision (`content_clean`) and which notes are suggested at all. They do not stop a person saving a note to their own layer.
- **Review monthly with compliance:** list rejections and auto-merges, note false positives (harmless text refused) and misses (sensitive text that went through), then adjust. A false positive costs a rewrite; a miss costs a revert, so err towards flagging.
- **Skill wording** (`plugin/skills/ecl-curate/SKILL.md`) is also served as the MCP server's `curate` prompt. Changing it needs a redeploy (the image ships `plugin/`), or point `ECL_SKILL_PATH` at a mounted file.
- **Secrets** are checked separately (`find_secrets`); matches are reported by reason and never echoed.

## 5. Reading the approval rules

The rules are in `packages/core/context_core/approval_rules.yaml`, shown live at `GET /api/v1/approval-rules`, and replaceable by pointing `CONTEXT_LAKE_APPROVAL_RULES` at another file. Rules are tried top to bottom; the first match decides an item; a change set needs the strictest outcome of its items. The header of the file lists every match key.

Rules that matter for curation:

| Rule | Plain meaning |
|---|---|
| `harness-team-corroborated` | An assistant's team-layer **fact** (never a directive) merges automatically when it is public-side, not mandatory, clean of secrets and sensitive topics, a durable fact or convention (not a personal preference), and at least two teammates hold a similar note (counted against the source note, which the statement must still match; negation or number changes do not count). `grants_steward_authority: true` lets it apply with team steward authority |
| `harness-team-steward` | The same, when the proposer is a steward of that team (no corroboration needed) |
| `harness-team-steward-correction` | A team steward's assistant may correct or retire a team fact; a rule waits for the web inbox |
| `assistant-private-side`, `assistant-firm-wide`, `assistant-contract-term` | What an assistant asks for here needs a steward other than the person it works for |
| `assistant-small-fix` | You may approve a small fix to a page from your own assistant or a hosted agent whose key you made |
| `harness-upper-layer-review`, `harness-mandatory-review`, `harness-team-review` | Business-unit and mandatory proposals, and team directives or demote copies from assistants, wait for a steward in the web inbox (a steward may confirm their own) |
| `wall-crossing`, `private-side` | Compliance and steward review; never automatic |
| `new-page` | A page someone makes in the wiki waits for a steward of the team that will read it, in the web inbox. You may confirm your own |
| `steward-self` | A steward editing what they steward is automatic and recorded |

Only rules marked `grants_steward_authority` raise the author to steward rights when applying an automatic merge; every other automatic merge runs as the author. To stop all automatic team merges, change the two `harness-team-*` rules from `approval: auto` to `approval: review` (with `approvers: [steward]`) in an override file and redeploy; everything then waits for you. Test any rules change before it goes live, and record why.

## 6. Troubleshooting

| Symptom | Likely cause |
|---|---|
| Teammates never see a corroboration count | Team has fewer than three members, people are on different wall sides, or notes are too dissimilar (token overlap below the threshold) |
| A good note was `rejected` | A sensitive-topic or secret reason; read `reasons`, rewrite at a higher level, or keep it personal |
| Inbox empty after a bulk sync | Run `POST /api/v1/curation/run` |
| `decide` returns `refused` with a `web_url` | The item is a directive, mandatory, business-unit, firm or private-side change; approve in the web app |
| The assistant never uses the tools | Token missing or expired (90 days), or plugin and skills not installed ([runbook 01](01-claude-code-mcp.md), [runbook 02](02-codex-mcp.md)) |
