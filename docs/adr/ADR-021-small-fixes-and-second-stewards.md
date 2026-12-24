# ADR-021: Small fixes, and when a second steward decides

**Status:** accepted by the owner, 2026-12-23.

## Problem

A steward could not approve any edit their own assistant suggested to a page. Asking two people to check a typo teaches them to click without reading. At the same time one steward could approve what their own assistant wrote for the whole firm.

## Decision

This is about what a person's own assistant suggests, when that person is a steward of the record.

| What the assistant suggests | Who approves |
|---|---|
| A small fix to a page of a team or business unit | That steward alone. It is saved when they approve the proposal |
| Any other edit to an existing page: procedure steps, owners, sources, access, readers, wording | A second steward |
| Anything the whole firm reads, anything on the private side or above the wall, any figure that may be a contract term | A second steward |
| A gap or remark an assistant reports for the whole firm, because its person has no team | A steward of the firm, before it is saved |
| A new page, fact or rule for a team or business unit | That steward, as before |

A steward's own edits in the web app are not affected.

**Hosted agents follow the same split** ([ADR-020](ADR-020-hosted-agents.md)). The steward who made an agent's key counts as the person it works for: they approve its small fixes alone, and another steward approves everything else, including facts of a team. An agent cannot add pages, facts or rules, so the last row does not apply to it. A change whose key maker is unknown cannot be approved by anyone.

### What counts as a small fix

`small_fixes.py` compares the page before and after. Every field must be equal except for these:

- **Spelling.** A lower-case word in the text or summary that is in `misspellings.yaml`, replaced by the word listed for it. Only in a line of plain sentences that ends in a full stop: never in a list, heading, table, label, quotation, code, file name or path, where the exact letters matter, never beside words that often introduce one (type, search, folder, password and the like), and never in a procedure's steps. A word is on the list only if no other real word is one letter away, which a test checks against a dictionary. So "recieve" is not on it: it could be "relieve".
- **Dead links.** A `[[link|words]]` to a page that is not there, pointed at the one active page whose title is those words. The words stay the same, and everyone who reads this page can open the new one. A link without words never counts, nor does a web address, because the lake cannot tell whether it is right.
- **Last checked.** A later date on a data source that already has one, no later than today.

The page must be on the public side and read by exactly one team or business unit. Several items in one change need the strictest outcome of any of them. Anything not listed, and anything the code cannot parse, is not a small fix. No model is asked, and nothing the assistant says about its change is used. The check is made again at the moment the steward approves. A rules file cannot let a small fix save without a person.

**Other names do not count.** The owner's first list had them. Reviewers used free wording to write "Approved for external use" on a page as a name, shortened words to turn "without" into "with", and initials to spell PAID, CLEAR and WAIVED. A name also decides where links and data lookups go. No fixed rule tells a harmless name from these, so a second steward reads them.

There is no general test for a typo. "Now" for "not" is one letter, and so is "60" for "90". A list is narrower than people would like, and it is the only version that cannot change a meaning. Add words to it through code review.

## Internal only

The owner chose to keep the lake internal only for now. There is no marker for wording approved for external use. The web app's header, the rules every assistant loads, the MCP server's instructions, and every page, search result and data source an assistant reads say that nothing is cleared for use outside the firm.

## Consequences

- With one firm steward, nothing firm-wide can be approved from an assistant. That steward makes the change in the web app.
- A page the author cannot read counts as missing, so the outcome never shows that it exists. So a link to a hidden page counts as dead.
- A replacement rules file written before this keeps its own behaviour: without a rule that uses `small_fix`, no edit counts as one.
- A team with one steward must make a hosted agent's larger changes by hand. A second steward may make the agent's key instead, and then the first can approve.
- The person who made the key is kept with each change when it is proposed, so revoking the key or making a new one does not change who may approve it.
