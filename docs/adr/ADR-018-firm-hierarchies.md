# ADR-018: The Firm Defines Its Hierarchies in the Organisation File

- **Status:** Proposed (2026-12-22)
- **Builds on:** ADR-007 (change sets), ADR-013 (viewers), ADR-014 (contents and search)
- **Scope:** `context_core/hierarchies.py`, `context_core/filing.py`, `context_api/bootstrap.py`, `apps/web` topic screens
- **How to use it:** [Your firm's hierarchies](../guides/hierarchies.md)

## Context

The product owner asked for a wiki that any enterprise can fit to itself: a firm defines its topic hierarchy, and any others it wants, in a config file, deploys, and has searchable topics. Topics existed, but people made them one at a time in the app, there was one tree, and nobody could file a page under a topic from the app.

Existing tools were compared first. Backstage and MkDocs keep structure in a file under review, which suits a firm that deploys from one. SKOS and enterprise term stores separate a permanent id from a label and keep synonyms and replaced terms, and that is what makes renaming safe. None fits inside one container with this lake's access rules, so the ideas are copied and not the software.

## Decision

1. **One file.** Hierarchies are a section of the organisation file, not a second setting. Without the section, topics are made in the app as before.
2. **A node is a topic.** Search, contents lists, viewers and links already work on topics. A topic gains a description, a hierarchy, a position and a mark that the file manages it (schema version 7).
3. **The id is permanent and the label is not.** `former_ids` and `replaced_by` keep old links working. A new id for the same topic carries viewer access with it. Merging into a different topic does not, because that would widen what someone outside the firm can read: when an old id joins a topic that already exists, or several join one, access to it ends.
4. **The file is the only editor of its topics.** At start-up the lake writes the differences, each recorded in history. The app refuses to edit these topics or make new ones.
5. **A topic in use cannot vanish.** If one with pages or viewers is missing from the file, the lake does not start and says what to add.
6. **Filing is an edit to the page.** The page's record lists its topics, so filing goes through change sets, approval, history and undo. The store copies the list into its topic links, on the page's own side of the barrier and with its own readers. The redline an approver reads shows the topics.
7. **Filing a firm-wide page needs a firm steward**, even when a team owns the page. A topic can be shared with people outside the firm, and only firm stewards may do that (ADR-013). Taking a page out of a topic needs only the page's own steward.
8. **Filters: any within a hierarchy, all across hierarchies.** `europe, asia, loans` means loans in Europe or Asia. A topic includes everything inside it.

9. **The hierarchies are also the glossary** (added 23 December 2026). A term is a node: its description is what it means and its synonyms are its other names. A page's own name, other names and description serve the same way. There is no second list to keep in step. Assistants see a term explained in the search that uses it, with where it sits, even if no page is filed under it, and `read("glossary")` lists every term. In a test with four invented house words, agents without a glossary answered three, partly by guessing, and missed one, taking 5 calls each. With one they answered all four in 2 calls each.

## Access

- The glossary shows a topic by the rules below and a page only to people who can open it. A term from the file reads the same to someone whether it is empty or holds pages they may not see. Viewers from outside see only terms that lead to something they can open.
- Names in the file are open to every member, on both sides of the barrier. The example files, guide, runbook and check command warn against naming a topic after a private-side deal, and the file is checked for secrets. The software cannot tell that a name is confidential, so this relies on whoever edits the file.
- Viewers see only the topics given to them. The topic list on a page's record is removed from what they read, history included.
- Counts cover only what the caller may read.
- A topic made in the app is listed for someone only if it leads to a page or guide they may read. This is decided once, in `VersionedStore.list_topics`, so lists, search, the graph, filing, refusals and history all agree. To everyone else it looks like an unknown topic, empty ones included: if empty ones showed, a topic would vanish at the moment a hidden page was filed there. Its stewards, whoever made it, and any steward on the maker's side of the barrier always see it, for the same reason. Asking for an id that is in use does not count as making it. If the maker's side is not on record, only its own stewards see it.
- Archiving a topic, in the file or in the app, ends the viewer access given through it. Bringing it back does not restore that.

## Consequences

- Changing a hierarchy needs a restart, like every other change to the organisation file.
- `python -m context_api.hierarchies check FILE --lake` shows the effect first. It reads SQLite only.
- Private-side topics are not supported. The side would have to be enforced in lists, search, counts, contents, viewers, history and error messages, on every database, and that needs its own review.
- Left out until someone needs them: importing from a spreadsheet or SKOS, topics with two parents, and editing the file from the app.
