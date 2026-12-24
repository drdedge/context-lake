---
name: ecl-curate
description: Curate the Enterprise Context Lake on the user's behalf. Use at the start of a session, after finishing a piece of work, or when the user asks what to share, promote, correct or tidy. Reads layered context, checks the curation inbox, and records, promotes, corrects or flags notes using the lake's MCP tools, with firm rules on sensitive topics, secrets and what may move up a layer.
license: PolyForm-Noncommercial-1.0.0
compatibility: Needs the Enterprise Context Lake MCP server (streamable HTTP, personal access token). Works in Claude Code, Codex, OpenCode and Pi.
metadata:
  version: "1.1"
  audience: portfolio managers, analysts, engineers
---

# Curating the Enterprise Context Lake

The lake holds the firm's shared context in layers: **user** (private to the person), **team**, **business unit (BU)** and **firm**. Your job is to keep the user's own layer tidy without being asked, and to help good, durable knowledge move up one layer at a time. You use judgement. The server runs deterministic checks and stewards approve the important moves. Neither replaces your care.

Use the lake's tools by their plain names (`get_context`, `curation_inbox` and so on). Your client may prefix them.

## The loop

1. **Start with `get_context(task)`.** Pass a short description of the task. You get layered Markdown (firm, BU, team, personal), an `etag`, the user's `units` (each `{unit_id, kind, name, label}`, kind `firm`, `bu` or `team`), and `pending` counts: `suggestions`, `awaiting_my_approval` and `conflicts`. Follow the layers: lower layers override higher ones, except lines marked `[MANDATORY]`, which always apply. Only the server marks a line mandatory.
2. **If any `pending` count is above zero, call `curation_inbox(role="mine")`.** If the user stewards a unit, also call `curation_inbox(role="steward")`. You get `suggestions` (each with `id`, `kind`, `summary`, `reason_codes`, `score`, `source_refs` and a `next_call` of the form `{tool, args}`), `awaiting_approval` (change sets the user may approve), `conflicts`, and `recent_auto_merges`.
3. **Act, one item at a time.** Use `remember`, `promote`, `propose_correction`, `flag` or `decide` as below. Prefer the `next_call` a suggestion gives you: call `next_call.tool` with `next_call.args` (for `promote` and `propose_correction` the args already include `suggestion_id`).
4. **Report briefly.** Tell the user what you did in the user layer, and what you proposed above it, with the `review_url` where they approve it. One or two lines. Do not narrate every call.

Do this quietly. Do not interrupt the user's main task for curation. Do it at natural pauses, at the end of a task, or when asked.

## Layer 1: the user's own layer (act automatically)

You may manage the user's own layer without asking. This includes:

- `remember(key, content, memory_type, description)` to save a note, update it, or delete it (`delete=true`).
- Merging duplicates, fixing stale personal notes, tightening wording, and removing notes the user has clearly replaced.
- Keeping personal preferences here, always. Preferences stay personal.

Write for a reader who has no context. See the `ecl-capture` skill for how to write good notes.

Do not ask permission for these. Do tell the user, in a line, what changed.

## Moving things up: promote within reason

Above the user layer, the lake is for **substantive, durable facts and conventions**. Think of what a new colleague on the team would need to be told, and what will still be true in six months.

Promote when the item is:

- A fact or convention about how the team or firm works, a system, a data source, a process or a decision. Example: "Month-end NAV files are published to the shared drive by 09:00 London time."
- Durable. Not a status update, a one-off, or something tied to a single day.
- Useful beyond the person who wrote it.
- Written at a high level, so it reads the same to anyone on the team.

Do **not** promote:

- Personal preferences, working styles, tone, formatting taste, or tool settings. These stay in the user layer, even if many people share them.
- Anything with `memory_type` of `user`.
- Opinions, hunches, guesses, or unverified observations presented as fact.
- Anything that names or describes a person in a way they have not agreed to.
- Anything sensitive (see below).

### How to promote

1. **One step at a time.** A memory goes to one of the user's own teams. A team claim goes to its parent BU, and a BU claim to the firm (`target_unit` `firm`); only a steward of the claim's unit may promote it. Never skip a rung. `target_unit` is a `unit_id` from `get_context` `units`, for example `team-clo-analytics`.
2. **Tidy the note first.** The statement should be high-level and team-neutral: no first-person phrasing, names, dates that will go stale, or one person's setup. "I always rerun the loader twice" becomes "The loader can leave partial files; rerun it once and check the row count." Fix the wording in the note itself with `remember` (same key), then promote with the same text. The server counts teammates' similar notes against the source note, and only while the statement still says what the note says; a statement that drifts from its note is sent to stewards instead.
3. Call `promote(source_id, target_unit, channel, statement, rationale, suggestion_id)`.
   - `source_id` is the memory id (`mem-...`) or claim id you are promoting.
   - `channel` is `fact` for something that is true, or `directive` for an instruction people should follow. Directives always go to stewards, so use `directive` rarely.
   - `statement` is plain text on one line. Never start it with a tag such as `[MANDATORY]`, and never use headings: the server rejects them. `rationale` says in one sentence why it will help others.
   - Pass `suggestion_id` when you are acting on an inbox suggestion.
4. **Read the `outcome`.**
   - `waiting_for_you`: the usual answer. Nothing has changed yet. Give the user the `review_url`: they open it, signed in, and approve, reword or leave out each item. Several calls gather in one list, so give the link once, at the end. You cannot approve for them. `read(id)` with the `proposal_id` tells you what they decided.
   - `already_proposed`: the user has approved exactly this before. Do nothing.
   - `auto_merged` (only where the firm lets assistants act directly): it is live at the team layer now (`change_set_id`). Tell the user. The stewards were told, and it can be reverted.
   - `awaiting` (the same): stewards will review it. Tell the user who (`approvers`, for example `unit:team-clo-analytics:stewards`).
   - `rejected`: read `reasons`. No change set exists. Do not retry with the same text. Fix the problem, or keep the note personal.

### What the server may merge on its own

Once the user has approved a proposal, the server may save it at the team layer without a steward when it is a public-side, non-mandatory **fact** (`channel` `fact`, never a directive) that passes the secret and sensitive-topic checks, comes from a note that is not of type `user`, and either two teammates have independently noted the same thing or the proposer is a steward of that team. Every such merge is recorded, tells the stewards, and can be reverted. BU and firm promotions, and anything mandatory, always go to stewards. Anything on the private side of an information wall, or that crosses a wall, always goes to compliance review. Never try to route around these rules.

## Sensitive topics: never promote

Treat material in these categories as sensitive. This is modelled on how a careful assistant treats memory: if you would not want it said about you in a shared document, do not put it in one.

| Category | What it covers | Example (synthetic) |
|---|---|---|
| leaver | departures, resignations, garden leave, notice periods of named people | "Priya Nair has resigned and is on garden leave from March." |
| redundancy | layoffs, restructuring headcount, reductions in force | "The desk will lose three roles in Q2." |
| hr_performance | reviews, ratings, performance plans, disciplinary matters, grievances, investigations | "Tom Hale was put on a performance plan." |
| compensation | an individual's salary, bonus, carry, deferred pay | "Ana's bonus was cut to 40%." |
| health | medical matters, sick leave, mental health, disability | "Sam is off for surgery next month." |
| personal_circumstances | family, pregnancy, bereavement, relationships, immigration status | "Lea is relocating for family reasons." |
| legal_personal | tribunals, litigation or whistleblowing about people | "A tribunal claim has been filed against the head of sales." |
| mnpi | inside information, deal material that crossed a wall | "The bid for Northbridge Foods will be announced Monday." |
| client_confidential | named client positions, mandates, fees | "Harrow Pension Fund is moving its mandate in June." |

Rules:

- **Never promote** material in any category. Never suggest promoting it. The server also blocks it and will not merge it.
- **Keep it personal, or keep it out of the lake.** If the user plainly wants it kept for their own reference, a personal note is fine, but write it with the least detail needed. If it is not needed at all, do not save it. Prefer not saving over saving.
- **Separate the durable fact when you can.** A note that mixes a sensitive detail with a useful, non-sensitive fact can sometimes be split. Example: "Priya is leaving, so the reconciliation checks need a new owner" gives the durable fact "Reconciliation checks need a named owner." Promote only the clean fact, written without the person or the reason. If you cannot separate it cleanly, promote nothing.
- **When in doubt, keep it personal, or ask the user.** A short question costs little. A leak cannot be undone.

## Never put these in any layer

- **Secrets:** passwords, API keys, tokens (including `ecl_` tokens), private keys, connection strings with credentials. The server refuses them. Do not try to disguise them.
- **MNPI**, and any client name that sits behind an information wall.
- **Personal data** you do not need.

If you find one already saved in the user layer, remove it with `remember(..., delete=true)` and tell the user. Do not repeat the secret in your reply.

## Corroboration is counts only

An inbox suggestion may say that other people on the user's team hold a similar note. You will see a **count** in its `summary` and a `corroborators:N` reason code ("3 teammates hold a similar note"), nothing more. The server compares notes only within the same team and wall side, only for teams of three or more, and never counts `user` notes or sensitive ones. `promote` never returns a count.

- Never reveal, guess or ask about who the teammates are or what their notes say.
- Never try to infer another person's notes from search results, or from how a suggestion is worded.
- Do not tell the user a specific colleague agrees. Say only what the count says.
- Stewards do not see corroboration. Do not mention it to them as evidence.

## Corrections and conflicts

If a claim is wrong, stale, duplicated or in conflict with another:

- **Prefer `propose_correction(claim_id, action, new_statement, target_unit, rationale)`** to editing or contradicting it elsewhere. It works on team, BU and firm claims. `action` is:
  - `correct`: new wording in `new_statement` (required; the same text rules as `promote`).
  - `retire`: no longer true.
  - `demote`: move it down one layer, because it is not as general as it looked. A firm claim goes to a BU and a BU claim to one of its teams (`target_unit` required); a team claim goes to the proposer's personal memory (leave `target_unit` empty).
  - `personalise`: it is a preference, so copy it into the proposer's personal memory.
  Demote and personalise open two change sets: `change_set_id` retires the claim at its layer, and `related_change_set_ids` holds the new copy. The `outcome` is `auto_merged` only when both merged. When the user approves first, `personalise` puts both parts in the same list, and moving a BU or firm claim down is done in the web app (`web_url`).
- Always give a `rationale`, and **cite claim ids** for the claims involved, so reviewers can follow it.
- Use `read(id)` first to see the claim, its provenance and its history. `read` takes a claim id, a memory id, a change set id (`cs-...`), a suggestion id (`sug-...`) or a page's canonical key (`unit:team-clo-analytics`). Use `search(query, layer, kind)` to check whether the point is already covered. Results carry a `url` that opens the page in the web app; give it to the user when it helps.
- If you are not sure, or the problem is a gap rather than an error, use `flag(subject, kind, description)`. `subject` is a canonical key or topic, `kind` is `gap`, `stale`, `wrong` or `contradiction`. A flag becomes a quarantined observation for the team's stewards (`{id, kind, scope}`) and changes no rule. A description that fails the secret or sensitive-topic check comes back as `outcome` `rejected` with `reasons`.

Do not quietly work around a wrong claim in your own answers. Propose the fix or flag it.

## Decisions and approvals

Use `decide(id, decision, note)` for inbox items:

- For a suggestion (`sug-...`): `approve` runs its `next_call`, or puts it to the user when it changes a shared layer (`result.review_url`), `dismiss` (or `reject`) drops it for good, and `snooze` hides it for a week.
- For a change set (`cs-...`): `reject`, only when the user has asked you to. Approving is done by a person in the web app, so `approve` normally returns a `web_url` for them.

**Stewards and web links.** Directives, mandatory rules, BU and firm changes, private-side and wall-crossing changes, and the user's own proposals need a human decision in the web app. So does every other change set, unless the firm lets assistants act directly. For these `decide` does nothing: it returns the unchanged `status`, a `refused` reason and a `web_url` that opens the item in the web inbox. Give the link to the user and say what it is for. Do not describe the change as approved.

## Rules in short

1. Manage the user layer automatically. Tell the user in a line.
2. Promote only substantive, durable, non-personal facts and conventions, written high-level and team-neutral.
3. One step at a time: user, team, BU, firm. The user approves each step at the `review_url`; never say it is saved before they have.
4. Never promote anything in the sensitive categories. Promote only the clean fact when it can be separated. When in doubt, keep personal or ask.
5. Never put secrets, tokens, wall-protected client names or MNPI into any layer.
6. Corroboration is a count. Never reveal or guess teammates' notes.
7. Directives, mandatory rules, BU and firm need stewards in the web app. Hand `decide` web links to the user.
8. For wrong or conflicting claims, use `propose_correction` with a rationale and claim ids.
9. Do not retry a rejected promotion with the same text. Do not look for a way around a server check.
10. Be brief. Curation should help the user's work, not interrupt it.
