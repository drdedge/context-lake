# Contribute: share what you know, or look after an area

For anyone in the firm. Open **Contribute** in the wiki, copy a text, and paste it into your own assistant (Claude Code, Codex, or another that can run commands on your computer). If the wiki is connected over MCP, asking is enough: **"help me contribute to the Context Lake"**. In clients that show MCP prompts as commands, such as Claude Code, they are `contribute` and `librarian`.

| Text | For | Time |
|---|---|---|
| Share what you know | Everyone | 30 to 60 minutes the first time, then a few minutes a week |
| Look after a topic or team | People who know one area well. You need not be a steward | About ten minutes a round |

Connect your assistant to the wiki first, with **Connect your assistant** on the same page ([how](../../plugin/README.md)). Without that, the wiki refuses to show it the instructions.

## Share what you know

1. **You choose where it looks:** mail folders, Teams channels, shared folders, and your past Claude Code and Codex tasks. It looks nowhere else. With nothing chosen, it asks you questions instead.
2. **It lists before it reads.** Titles, senders and dates show what comes back every month and which teams write. It then opens a few items. From your past tasks it takes only the names of the connected apps they used.
3. **It keeps what a new joiner would need:** systems, where data lives, recurring work, which team asks for what.
4. **A check on your own machine** stops names of people, addresses, figures, private topics, code names and every capitalised name you have not confirmed.
5. **You approve** each line on a signed-in page. Then your team's steward decides about the parts you offered to the team.

### Every week, by itself

After the first time, your assistant asks once whether to repeat this every week or month. **If you say no, it does not ask again.** If you say yes, it shows you the task before it creates it. The task runs on your computer, so the computer must be on and the assistant's app open. Each run looks only for what is new and leaves a proposal in your Inbox. It asks nothing and confirms nothing: a record with a name you have never confirmed stays on your machine, for up to 30 days, until you next do a sweep together. While its last proposal waits for you, it does not send another. If one lapses unread after 14 days, what it held counts as new again.

Say **"stop my regular sweep"** to delete the settings and the schedule.

### What the checks cannot do

- What your assistant reads passes through that assistant before any check, under your firm's settings for it.
- The check does not know every client or deal. A single lower-case word can still give one away. Read before you approve.
- Reading lightly is an instruction to the assistant, not a lock.

### Without commands

An assistant that cannot run commands on your computer cannot run the check. It then looks at nothing, and only asks you questions.

## Look after a topic or team

Your assistant lists what the pages of that area leave open: missing details, entries that disagree, dead links, figures that go out of date, names with no page, and questions you left open yourself. It asks you up to five at a time and proposes your answers together. "I don't know" is fine. It also asks whether to repeat the small checks every week, such as dead links, and keeps your answer as a private note so that it does not ask again.

You see only what you may already read. The approval rules are the same as for any other change: small fixes need one steward, most others a second person ([who approves what](../adr/ADR-021-small-fixes-and-second-stewards.md)).

For a librarian that works around the clock and belongs to a team, not to you, a steward sets up [hosted agents](hosted-agents.md).

## For whoever runs the wiki

- **Before you offer it to staff,** ask your data protection lead. A mailbox holds other people's data too. This runs for the person themselves and tells no one what it saw, but in the UK an impact assessment is expected before mail is monitored, and you want the difference confirmed. Tell staff what it does.
- **Tools that record sessions,** such as Funes, copy what the lake answers. Read [the warning](../runbooks/01-claude-code-mcp.md#tools-that-record-sessions) before anyone uses one.
- **Private side:** people there should leave deal mailboxes and folders out. What they propose stays on their side.
- **Let three addresses through the sign-on proxy** ([runbook 07](../runbooks/07-deploy-coolify.md)).
- **Switch it off** by switching off `contribute_guide` ([tools](tools-for-assistants.md)). That removes the instructions and the skills' download, but not the plugin's copy. To stop all proposals from assistants, switch off `changes`.
- **Try it without an assistant:** `python scripts/try_contribute.py` runs two sweeps on invented mail and tasks.

The reasons are in [ADR-023](../adr/ADR-023-contributing-from-your-own-work.md).
