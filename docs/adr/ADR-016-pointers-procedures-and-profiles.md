# ADR-016: Pointers, Procedures and Profiles

- **Status:** Accepted (2026-12-22)
- **Builds on:** ADR-007 (change sets), ADR-009 (pages), ADR-011 (layers), ADR-012 (curation)
- **Scope:** `context_core/{records,record_service,moving_numbers}.py`, `context_api/record_routes.py`, the `find_data` tool

## Context

Figures such as fund AUM, performance and attribution change all the time. A wiki that stores them is wrong by the next run. What lasts is where the figure lives, who owns it, how to get it and which procedures use it. The product owner asked for that, and for each person's procedures to build up into their team's, then the business unit's, then the firm's.

## Decision

### 1. Four kinds of record, one shape in every layer

| Kind | Answers |
|---|---|
| `system` | What it is for, who looks after it, how to get access |
| `data_source` | Where it is, the system, owner, how to get it, which date to ask for, the figures it holds by name |
| `sop` | What starts it, the data it needs and how each is used, steps, outputs, exceptions, who approves |
| `profile` | Role, responsibilities, requests that come in, systems, data sources, teams worked with |

Only `name` is required. Unknown fields are refused. Missing answers come back as `gaps`, plain questions an assistant can ask.

A shared record is an ordinary page with the fields in `attributes.record`, so approval, history, undo, search, access and the graph work as they do for any page, and the database does not change. A personal record is a private note with the fields as YAML at the top.

### 2. Links are kept as a key and a name

A writer may send either. A name with no page yet is kept, and links up when the page is made. Links are looked up among the pages the reader may open, so a reader who cannot open one sees the words the author wrote and nothing more. Sharing to a wider layer drops the key of any page its readers could not all open. "Used by" is worked out from those pages and never stored.

Team names in links are checked against the organisation file, so an author can find out that a team of that name exists. The file's unit names are treated as known inside the firm.

### 3. A figure that keeps changing is refused

`find_moving_numbers` spots a measure joined to a value ("Fund AUM is $…"). It runs on every change to a shared layer, whichever route it came by, and on every record. The answer names the measure and the sources on file that hold it, among those the writer may read. It never repeats the value.

Limits and rules pass ("leverage must stay below 6x"), as do dates, formats and shares of NAV ("a fee of 1.25% of NAV"). A value beside a condition or contract term ("4.5x at close per the credit agreement") may be lasting, so it is not refused: the change carries a note for the steward, and no assistant change of that kind merges by itself (`lasting: true` in the approval rules). A plain personal note is saved with a warning, because it mirrors the person's own files, but can never be shared. It is a word check: a figure in unusual wording can get through to the steward. Undo is exempt, so older pages can be restored. Issuer financials with a stated period, such as guidance, are not treated as moving figures.

### 4. Procedures climb one step at a time

- A person's own procedure goes to one of their teams. A team's goes to its business unit, proposed by one of the team's stewards, and so on. The steward of the receiving layer approves every step.
- A person's profile never moves. A team writes its own, and its page adds the systems, sources and teams its procedures already name.
- Shared records name teams and roles. Names and addresses of people in the organisation file are refused.
- Systems and data sources are a register, so anyone may propose one to any unit they belong to.
- A second entry for the same unit's profile, or for a system or data source of the same name, is added to the page on file: lists grow and empty fields are filled, and nothing is replaced. Sending the page's id rewrites it. Procedures are never merged. If two people each propose the first one, the second is asked to send it again once the first is approved.
- Open questions stay with the person.

Two suggestions help. When at least two teammates keep a similar procedure (same team, same side, team of three or more) the owner sees the count and nothing else. When sister units have a similar shared procedure, their stewards are told how many. Two procedures are the same when their steps match in order and they use the same systems and sources, averaged, at 0.6 or more. No model is involved.

### 5. Edits by an assistant keep the existing approval rule

An assistant's edit to a page that is already shared needs a steward other than the person it works for (`agent-privileged`). A team with one steward therefore needs a second steward, or that steward makes the edit in the web app or through the API while signed in. The owner has since allowed one exception, small fixes: see [ADR-021](ADR-021-small-fixes-and-second-stewards.md).

## What we looked at and did not adopt

DataHub, OpenMetadata, Amundsen, Backstage and dbt exposures all model owners and consumers of data, but each is a platform larger than the lake. We borrowed ideas: Backstage's systems and owners, OpenMetadata's metric definitions, the Open Data Contract Standard's access and refresh fields, and dbt's exposures for "what uses this". Procedure steps follow the layout of agent procedure files such as Strands Agent SOPs. Process-model matching by step similarity comes from published work by Dijkman and Dumas.

Claude Fable, asked for a second opinion, moved the design from plain text links to key plus name, removed a stored list of teams, and simplified the matching score.
