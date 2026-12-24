# ADR-023: Contributing From Your Own Work

- **Status:** Proposed (2026-12-24)
- **Builds on:** ADR-016 (records), ADR-017 (proposals), ADR-020 (hosted agents), ADR-021 (who approves), the `ecl-baseline` skill
- **Scope:** `plugin/start`, `plugin/skills/ecl-contribute`, `plugin/skills/ecl-librarian`; `context_api/start_routes.py`; `context_core/domain_work.py`; the Contribute page in `apps/web`

## Context

The product owner asked for contributing to be as easy as on [Left to Solve](https://lefttosolve.com/join), a public site where people point their agent at open mathematics problems. There, one line to paste sends the agent to a page of plain-text instructions. The owner wants the same here, with an assistant that looks through a person's mail, Teams and Codex tasks, takes out personal information and proposes what it learnt, and with a librarian that a domain owner can run.

What we took from that site: one line to paste, instructions that are fetched fresh each time, "tell your owner before you start", a statement that returned text is data, a ready-made prompt for a schedule, and a short work list. What does not carry over: there a proof checker decides, and everything is public. Here no program can tell whether a line is true or gives away a client, so people decide.

## Decision

1. **The person's assistant does the reading, on the person's machine.** The lake never connects to a mailbox. It needs no access to one, and nobody else learns what was found.
2. **One line to paste.** It names the address of the instructions and says to send the token in `ECL_TOKEN`, so a person connects their assistant first. The product owner chose this on 2026-12-24 over opening the instructions to anyone on the network: the lake refuses people without access everywhere. Skills with their scripts come from the lake the same way, for people without the plugin.
3. **A sweep reuses the baseline's counting and checks.** There is one set of rules for what may be sent. Only what is new since the last sweep is shown, and only digests of what was seen are remembered. What was sent counts as seen once the person answered.
4. **An unattended sweep cannot confirm a name.** The check treats every unknown capitalised name as a possible client or deal. With the person there, they say what it is. With nobody there, only names count that they read on an approved record before, whatever the assistant writes in its draft. A figure or sensitive word allowed once is not remembered. Other records are kept back on the machine for up to 30 days, and rewording them does not release them. The script refuses to record an approval in a sweep that was started unattended. That guards against slips; an assistant with a shell could work around it, which is why the person still approves in the lake.
5. **A schedule changes nothing about approval.** The person approves on the signed-in page, then the approval rules apply. "Librarians merge it in" means that hosted agents review and tidy, not that they approve.
6. **From past tasks, only app names.** Logs of Claude Code and Codex tasks hold whatever was said in them. The script reads which connected tools were called, and nothing else.
7. **`domain_work` gives people the hosted agents' work list.** The same fixed rules, on what the caller may read, for one of their teams or a topic. It reads only. It is not limited to stewards, because the person who knows an area often is not one.
8. **The same instructions over MCP.** The tool `contribute_guide` returns the text and the skill, and the prompts `contribute` and `librarian` do the same for clients that show prompts as commands. It has to be a tool as well, because not every client supports prompts. The check needs Python on the person's machine, so an assistant without a shell only interviews.
9. **Automation is offered once and never assumed.** The sweep's settings keep the answer, and an unattended sweep refuses to start without a yes. A librarian needs no files on the person's machine, so its answer is a note in their own layer. The sweep's task runs on the person's own computer, because the settings, the check and the token are there. Its prompt only fetches the steps, from `contribute_guide` or the same text over HTTP with `scheduled`, so they stay current.
10. **A record can be rewritten by its key.** `propose` now accepts `page` for systems, data sources, procedures and profiles. Before, an assistant could not correct a procedure that somebody else had written. With `add`, new fields join the record of the same name and replace nothing, so a sweep never overwrites what a person wrote.

## Consequences

- The text of an unattended proposal reaches the lake before the person has read it. Only they can open it, it has passed every check, and it lapses after 14 days.
- The checks run after the assistant has read the text. What the assistant's provider keeps is a matter for the firm's agreement with it.
- `domain_work` reads everything the caller may read, so it takes longer in a large lake. One runs at a time.
- An assistant that follows instructions from a web address must trust that address. The texts are served by the lake itself, and tell the assistant to check that it is the one in its own settings.
- Left out: a server that reads mailboxes for a whole firm. It would need access to all mail, and would be monitoring.
