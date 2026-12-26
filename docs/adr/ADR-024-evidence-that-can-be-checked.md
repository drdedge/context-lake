# ADR-024: Evidence That Can Be Checked

- **Status:** Accepted (2026-12-26)
- **Builds on:** ADR-007 (history), ADR-014 (search), ADR-016 (records), ADR-017 (proposals), ADR-020 (hosted agents)
- **Scope:** `context_core/evidence.py`, `quotes.py`, `proposals.py`, `records.py`, `content_checks.py`; `context_query/text_search.py`; `plugin/scripts/ecl_sync.py`

## Context

We compared the lake with two public projects. [Funes](https://github.com/huggingface/funes) keeps the exact words of past agent sessions, so an answer can be traced to its source. [ontology-anything](https://github.com/gogoymh/ontology-anything) turns files into facts and looks for each fact's quotation in the source. No code comes from either.

The comparison showed that the lake was weaker than it looked in five places:

- A corrected fact kept the evidence of its old words.
- An assistant's own sentence, or even its reason, was stored as if it were a quotation.
- A session could start from an old briefing without being told.
- The secret check missed most kinds of modern key.
- A link in a record could go to the wrong kind of page, or silently to one of two pages with the same name.

## Decision

1. **New words need new evidence.** When a fact is reworded, its old excerpt, link and fingerprint are set aside, and its source reads "correction". Who first proposed it stays. A changed capital, a full stop or a listed spelling slip is not a rewording. Going back to earlier words, as an undo does, brings back the evidence those words had. The same holds when a steward settles a conflict with new words. Evidence can be given without changing the words. Earlier versions keep theirs in history.
2. **A quote is checked, a sentence is not, and the difference shows.** A proposal item can carry `quote` and `quote_from`. The server looks for the words on that page or fact, as the person can read it, when the item is filed and again when it is approved. The person sees the quote with a link. `evidence` still takes one free line, and is shown and stored as the assistant's words, not checked. The assistant's reason is never stored as evidence.
3. **A quote may not carry words to people who could not open them.** It is refused if members who will read the change could not open the page it is from, on either side of the barrier. Someone who only views a team holds neither its business unit's nor the firm's access, so a quote from a wider page is shown to the person who approves it, and only the fact that it was checked is kept. A quote must come from something other than what the item changes, and from a page or a fact that was approved, so an assistant cannot quote its own unapproved words. The usual checks for secrets, sensitive topics and moving figures apply.
4. **A checked quote is not an approval.** It shows that the words are there, not that they support the change. No approval rule looks at it.
5. **A link goes to one page of the right kind, or stays a plain name.** This holds for keys as well as names. A page's own title counts before another page's other name. Then a page of the same unit counts before one of a wider unit, because sharing a record upwards leaves a page of that name in each. If several still fit, the answer names them and nothing is linked. A new page that shares a name with one on file gets a note, and is never merged.
6. **The start hook says when the briefing was not checked.** One line goes in front of the saved copy, with the reason and the date it was last checked. The hook prints it because that is all the assistant sees. The session still starts, and mandatory rules still apply.
7. **Exact forms of more secrets.** The added patterns match what a key looks like, not words such as "token" near a name. A false alarm on the server would stop a true fact from being saved. The trace skill keeps its looser list, where a false alarm costs nothing.
8. **Search shows the words that matched.** Snippets are cut around them. When only a page's record matched, `passage` gives that line. Both come from text read again as the caller, so nothing hidden can appear.

## Consequences

- A fact corrected without evidence shows none. That is meant: before, it showed evidence for something else.
- A record that linked to one of two pages by name alone no longer links to either until someone gives the key.
- A quote is compared letter by letter, apart from spaces and line breaks.
- A corrected fact no longer counts as coming from its old source system, so lists that watch that system stop showing it.

## Left out

- **Storing raw sessions.** They hold personal and private-side material.
- **Search by meaning and re-ranking.** A test of search on its own comes first, once a pilot shows what is missed.
- **Merging similar names without a person**, and taking people's names out of files.
