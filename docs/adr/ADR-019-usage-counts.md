# ADR-019: Count What Is Used, by Team

- **Status:** Proposed (2026-12-23)
- **Builds on:** ADR-003 (the barrier), ADR-013 (stewards), ADR-014 (search), ADR-015 (storage ports)
- **Scope:** `context_core/usage.py`, `context_core/usage_report.py`, `context_storage/usage_store.py`, `context_api/usage_routes.py`, `apps/web` Usage screen

## Context

The product owner asked to know which pages are used and what people search for, so that stewards look after the most useful pages and can tell a page that is hard to find from one nobody needs.

The old tracing feature (ADR-006) was removed to keep the lake simple. This is not that feature. Nothing leaves the lake's own database, there is no new service or setting, and no record of a request is kept.

## Decision

1. **Daily totals by team.** The tables (schema versions 8 and 9) hold reads and appearances in search results by page, and searches by how they ended. Who did it, and the words of a search, are held in memory for up to 30 minutes, only to count correctly (for topics, who has been counted is held for up to two weeks).
2. **People and assistants are counted apart.** A read is counted when a page is opened in the web app or by an assistant's `read`. `find_data` counts as a search and as a read of each source it returns. The same person opening a page again within 30 minutes is one read. `ask` in the web app is a search and not a read. Someone who looks after a page and opens it in the web app is not counted, or checking an unused page would make it look used.
3. **A search ends in one of four ways:** it found nothing, it found pages with only some of the words, nobody opened a result, or a result was opened within 10 minutes. Typing in the search box is one search.
4. **Counting does not slow or break a read.** It happens in memory, and an error in it is logged by type and goes no further. Totals are saved in the background about a minute later, and at shutdown. A crash loses what was not saved, which includes searches of the last 10 minutes.
5. **Unread pages are split.** Hard to find means that it came up among the first ten results and nobody opened it, or that it has no topic and no page links to it. The others are probably not needed. Pages less than two weeks old are not judged.
6. **Stewards see it:** pages for those they look after, and search totals for the firm. `GET /api/v1/usage` refuses everyone else.
7. **Subjects come from the firm's own list.** A search that names a topic of the organisation file, or a synonym of one, is also counted under that topic. ADR-018 already treats those names as open to everyone. Whatever else was typed is dropped, so a search for "Acme covenants" counts for Covenants only.
8. **Anyone on the public side can say what was missing.** When a search comes up short, the search box offers **Ask for a page**. The person sees and edits the words, picks one of their own units, is told that everyone who can read that unit's page can read them, and sends them or not. It becomes a gap on that unit's page, and its stewards close it in the inbox.
9. **Totals are removed after 180 days.**

## Access

- **Counts, never content.** The words of a search are never saved or shown. An earlier version kept words that three people had used. An independent review showed why not: in a team of three that is everyone, a steward could make the third search to learn whether two others had made it, and no word list catches every sentence about a deal or a colleague.
- **A group is at least three people, not counting stewards.** Stewards read the report and their own visits are left out of it, so a team of two stewards and one other person would show that one person. Smaller teams are counted with the unit above. What must reach three is the number of people who end up under that name, not the number in the unit: where the other teams have names of their own, "Elsewhere in Credit" could otherwise be one person. If even the firm's remainder is under three, those people are not counted.
- **A page needs three possible readers too.** If fewer than three of the people counted may read a page, its reads are not saved, because a count would be about one or two known people. This is checked when counts are saved, so that sharing a page more widely later does not uncover old reads (only those of the last minute or so, which are not saved yet), and again in the report. Such pages are left out of every list and total, and the screen says how many. Access given by a group that is only in the sign-in system, and not in the organisation file, is unknown here and does not help a page reach three.
- **Topics are for the whole firm, by week.** Only public-side searches count, and not those of stewards, who could otherwise push a topic to the number that is shown. No team is stored. The numbers are people, not searches: one person counts once a week for a topic, under how their first search for it ended. Who has been counted is held in memory for that week or the next, and never saved, so each restart of the lake lets someone count once more that week: with five restarts, five could be one person. A week appears once it is over (at 00:15 UTC on Monday) and only with at least five people for the topic; smaller weeks are never added in later. How many came up short is left out when that number, or the number who did find something, is one to four. Topics made in the app do not count, because anyone could make one to find out who searches for a word. Someone who can edit the organisation file could still add a name as a probe, but everyone would see it, and it would show only a weekly total for the firm.
- **Requests for pages stay on the public side.** People on the private side or above the wall cannot send one. Even a cleared request would tell the public side what they are looking for. A request can only be sent through **Ask for a page** and only be closed: every other way to write, edit or approve one is refused. Links are taken out of it, and one person can have ten waiting in a unit.
- **Whole days only, up to yesterday.** Today's numbers would let a steward watch them move while one colleague reads. Yesterday is added at 00:15 UTC, when the last searches of the evening have been counted.
- **No split by team on a page.** The report gives each page one total, and gives teams totals for searches only. A team's reads next to a page's reads would give the split back on a quiet day. Which team reads which company's page can say what the team is working on. A team can be named after a project, so a steward sees the names of the units they look after and those below them. The rest are one line, "Other teams".
- **Beyond the public side,** activity is counted only for a team with at least three such people on that same side. Only that team's own stewards see it, and only if their side may see that side. It is never added to a wider unit. Pages beyond the public side whose reads the steward would not see are left out in the same way, because they would always look unused. A deal team opening one company's public page all day would otherwise tell someone that there is a deal.

## Consequences

- The report shows which of the firm's topics people look for. For anything else it shows how many searches found nothing and in which teams, but not what they were for. Requests for pages, `flag` from assistants, and asking the team fill that gap.
- A page can look unused to its steward because the people who use it are not counted for them: private-side teams, people above the wall, small groups. The screen says so for everyone, whatever the truth is for that page, and asks the steward to check before retiring it.
- What an assistant is given at the start of a session (`get_context`), guides and lists are not counted as reads.
- The totals are a guide to where to look, not an audit log. The change history remains the record of who changed what.
- A unit id used again for a different team brings its old totals with it, for up to 180 days. Give a new team a new id.
- A database added by someone else (runbook 09) may leave out the `usage` port. The lake then runs without counts.
- Left out until someone needs them: an assistant tool for this report, and charts over time.
