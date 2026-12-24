# ADR-017: Proposals from assistants

**Status:** accepted, 2026-12-22.

## Problem

Skills need one easy call to suggest changes to the lake, and the person whose assistant is running must agree before anything goes further. A model must not be able to agree for them.

A server cannot tell a click inside a chat client from the model's own tool call: both arrive on the same connection with the same token. The MCP Apps extension lets a tool be marked "for the app only", but that only asks the client not to show it to the model. Answers to MCP's own questions (elicitation) are reported by the client, and some clients let a hook or a script answer them. A coding agent also has a shell and can read the token.

## Decision

1. **One call.** `propose` (MCP) and `POST /agent/v1/proposals` take 1 to 50 items. Each is checked with the rules a real change meets and kept in a `proposals` table. Nothing else is written.
2. **Approval is a signed-in act.** Only `POST /api/v1/proposals/{id}/approve` approves. That route takes the firm's sign-in and never a token. No tool and no `/agent/v1` route approves, hidden or otherwise. The chat shows the proposal and a button that opens this page.
3. **What you see is what you approve.** The page shows the final text, who will be able to read it and what happens next. The approval names the version that was on the screen. If the assistant or anyone else changed something since, it is refused and shown again. Text a reader could miss or misread is refused when it is proposed: invisible characters, long blank gaps, hidden comments, and links whose words name another address.
4. **Approving is agreeing to ask.** Each approved item becomes a change of its own, still marked as coming from an assistant. Rules (new, reworded or retired), new pages, business-unit, firm, mandatory and private-side changes then wait for a steward as before. A team steward's own public-side fact is saved at once, as before, and so is a small fix to a page (ADR-021).
5. **Stable keys.** Proposing the same key again changes the waiting item, or later updates the record it became. The id of each change is fixed in advance, so a restart in the middle of an approval files nothing twice. The same text is not put to the person twice, whether they said yes or no.
6. **Little is kept.** After a decision a proposal keeps a short label for each item, not its text. Undecided proposals lapse after 14 days, and at most 10 wait at once.

7. **The older tools ask too.** `promote`, `propose_correction` and accepting a suggestion file a proposal, gathered in one list, and `decide` no longer approves a change set. The approval rules then apply as they did, with the count of teammates taken when the person approves. `ECL_ASSISTANT_CHANGES=direct` brings back the earlier behaviour, where a corroborated fact or a steward's own fact was saved with nobody looking.

A person approves their own personal notes this way too when a skill proposes them. The `remember` and `sync_memories` tools still save personal notes directly, and `flag` still leaves a quarantined remark for stewards.

## Considered and left out

- **An approve button inside the chat card.** It could not be told from the model pressing it.
- **A PIN typed into the card.** The number would pass through the chat client, and an assistant that saw it once could use it again.
- **FastMCP's approval component.** Its documentation calls it advisory: it posts a message and enforces nothing.

The shape borrows from CourtListener's MCP wiki tools (propose, then confirm against a fixed revision) and from Notion's suggested edits (a link and a pending status).

## What remains

Software that controls the person's signed-in browser can click Approve. The single sign-on proxy must be the only way to reach `/api/v1`. Asking for a passkey at approval would narrow the first of these.
