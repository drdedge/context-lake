# ADR-014: Search and Line References for Assistants

- **Status:** Proposed (2026-12-22)
- **Builds on:** ADR-003 (information barrier), ADR-008 (access sets), ADR-009 (entity pages), ADR-013 (viewers)
- **Scope:** `context_query/text_search.py`, `context_storage/store_search.py`, `context_core/page_refs.py`, `context_mcp/{curation_tools,plain_text,server}.py`

## Context

The product owner asked for fast reads, search with ripgrep, disclosure in steps, and references that give the exact lines in another file, so an assistant need not search that file too. They also asked what to use if not SQLite.

## Decision

### 1. Stay on SQLite

Measured on 5,000 pages and 50,000 statements (9 MB of text, 4 cores). Median milliseconds, tested directly against each engine:

| | SQLite | DuckDB | ripgrep |
|---|---|---|---|
| Open one page | 0.02 | 1.2 | |
| Save one edit | 0.01 | 1.2 | |
| Find an exact code | 0.01 (word index) | 9.8 (scan) | 5 to 14 |
| Find a pattern | | 7.6 (scan) | 10 to 17 |
| Page reads a second, 16 readers in one process | 1,223 | 2,217 | |

DuckDB served more page reads a second with 16 readers. Both rates are far above what 400 people need, and SQLite is quicker for each page and each edit, which is most of the work. DuckDB's full-text extension could not be downloaded in the test environment, so it was not measured. DuckDB also allows either one process that writes or several that only read. The storage engine was not the slow part: before this change the lake's own code took seconds per search or page at this size.

S3 was not measured. It suits backups and copies. Litestream's documentation puts reads of SQLite straight from S3 at about 5 to 50 ms over local disk, for moderate loads.

### 2. ripgrep over text in memory, not a Markdown copy on disk

A copy on disk would be a second place holding private-side text, with its own permissions, clean-up and backups. Piping the text to ripgrep costs about 3 ms more than reading a file and avoids all of that. ripgrep also runs patterns in linear time, so a caller's pattern cannot stall the server.

### 3. The access rules hold twice

- **Before:** text is grouped by every access set a reader needs: the page's, the claim's and, for a relationship, the other page's. Only groups the caller holds in full are searched. For someone viewing a topic, only that topic's records are added.
- **After:** each match is read again from the store as the caller, and the text shown comes from that read.

No total is returned, only whether there is more, counted after the second check. Line numbers, lengths and versions come from the page as the caller sees it, so a hidden statement leaves no gap.

### 4. References and steps

- `page@version#L24-L26` for search results, and `page#claim-id` for links between pages. A link by claim stays right when the other page changes.
- The steps: briefing, search or contents, exact lines. This follows current guidance for skills ([Anthropic](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)): keep the first text short, show the contents of anything longer than 100 lines, and keep references one step away.
- `search` gained `match` rather than a separate grep tool, so there are still eleven tools.
- The server's instructions are now about 200 words instead of the whole curation skill.

### 5. A contents list on every page, topic and team

The product owner asked for contents that show an agent where to read, without going too deep or too fine.

- **One level.** Skill guidance keeps references one step from the page that names them, because agents read only part of a file reached through another file. A topic lists the topics directly inside it and pages from its whole subtree, so nothing is more than one step away.
- **Sections, not statements.** A page's contents name its sections, their lines, how many entries each has and up to four labels.
- **Ten of each type.** After that the list gives a count and the call that lists the rest.
- **Built when read**, from what the caller may read. Nothing is stored, so a list cannot go stale or show a hidden page or count. A topic with nothing the caller may read answers as if it did not exist.

Assistants could not open playbooks and procedures before. `read` now opens the ones the caller may read.

### 6. Team and business-unit statements appear on pages

They were left off pages by an older list of scopes written before those layers existed. Each is still shown only to people who may read it.

### 7. What changed at 5,000 pages

Median milliseconds through the assistant's own tools, same machine and data, the code before this change (three runs of each) against after:

| | Before | After |
|---|---|---|
| Search, one match | 14,745 | 30 |
| Search, common words | 18,931 | 83 |
| Read a page | 14,479 | 30 |
| First search after a change | 13,367 | 437 |

Reading the exact lines of a match returns 669 characters instead of the page's 5,279.

### 8. Several words are matched by page (added 23 December 2026)

"covenants United Kingdom" found nothing. The search box wanted every word in one statement, assistants' search wanted half of them there, and a topic a page is filed under did not count at all.

- **The page is the unit.** A page matches a word if any statement on it that the caller may read has it, if its title, description or record has it, or if the word names a topic it is filed under. A page in Leeds counts for "United Kingdom" when the firm's hierarchy puts Leeds inside it.
- **Every word first, then partial matches.** Among pages with every word, those with the words close together come first. A partial match needs half the query, or a third if nothing has half. It says which words it has (`matched`), so nobody takes it for a full answer.
- **A topic's name counts as one thing.** So covenants and United Kingdom weigh the same, and United States does not count for "United Kingdom".
- **Three statements from each page at a time**, so one long page cannot fill the list.
- **Written as one, found as one.** `a_b_c` or `SOFR+575` matches only whole. Three and four letter words match few endings, so "cents" does not find "center".
- **Access is unchanged.** Topics and filings are read as the caller. The words that make a page match are counted again from what the store returns for the caller, so a hidden statement cannot raise a page or change the words it is said to have.

### 9. Measured with real agents and many at once (added 23 December 2026)

The product owner asked how the lake holds up when many agents use it, and whether agents search too much or too little. `evals/navigation` builds an invented firm of 2,100 pages with names that are easy to mix up, asks real agents questions with known answers through the assistant tools, and logs each call. `scripts/load_test.py agents` puts many simulated assistants to work at once on 30,000 pages.

The agents found every answer to the first 24 questions before this change too, and never gave up too early. The cost was in what they read, and in waiting:

| | Before | After |
|---|---|---|
| Text read per question, a mid-sized model (24 questions) | 10,500 characters | 5,000 |
| Text read per question, a small model (the same 24) | 20,000 characters | 10,000 |
| Calls per question, mid-sized / small model | 2.4 / 3.9 | 2.0 / 3.1 |
| Middle wait for a search, 25 agents at once | 4.9 s | 0.1 s |
| Middle wait for a search, 50 agents at once | 9.1 s | 1.4 s |
| Middle wait for a search, 100 agents at once | 20.4 s | 4.9 s |

Each question was asked once of each model, so read small differences as noise. The mid-sized model ran before two last changes to ranking. Simulated agents think for two to four seconds between calls, which is quick, on four processor cores shared with the test itself.

- **A search refers to a statement by its id on the page** (`issuer:harbourline#clm-0123`). Before, it built every page in the results to work out line numbers, which was most of its time. `read` finds the lines and returns them as a reference to quote.
- **Results say less.** Empty fields are gone, a statement is titled with its page's name, and partial matches are few: four after full ones, ten when nothing has every word, all of them if a limit is given.
- **`complete`** says that no other page has every word, so there is no need to go on checking.
- **A page the query names comes first** among partial matches: "Alpha Credit payment cut-off" leads with Alpha Credit.
- **A whole page leaves out the diagram**, which repeats the relationships, and the list of sources, which a note says how to open.
- **A cut section says so.** A page shows at most 25 facts, and used to look as if that was all. A fact with no room on its page opens by itself.
- **The text of `get_context` and `find_data` says everything.** It held only counts, so a client that shows text alone learned nothing.
- **The server's instructions** say to put every word into one search, to stop when a result answers the question, and to say so when two searches find nothing.

Left alone: a small model still opened ten pages to check an answer it already had in one question of 24.

## Consequences

- The server needs `rg`. The image installs it; without it, search returns a clear error for people and assistants, and everything else works.
- The first search after a change rebuilds the text: about half a second at 50,000 statements.
- The shared text is held in memory, a few times its own size.
- The web search box and wiki questions use the same search (about 55 ms at 5,000 pages). They match part of a word, because people are still typing. A search with filters or a past date still reads everything the caller could see then, which takes seconds at that size.
- Claims can also be found by their source or evidence excerpt from the search box. Evidence can have its own access groups, so it stays out of the shared text and is matched only after it has been redacted for the reader.
- Team and business-unit statements can now reach the model that writes a public page's overview, if a firm sets one up. The default writer uses no model. Private-side pages still go only to an internal one.
