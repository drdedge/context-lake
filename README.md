# Enterprise Context Lake

**A shared, governed memory for the firm, so that every analyst's and portfolio manager's AI assistant already knows how we do things, and nothing sensitive is shared by accident.**

> **New here?** Read the one-page interactive explainer, [**How the Context Lake works**](docs/explainer/index.html): the four layers, how a note moves up, and how the pieces fit together. Open the file in a browser, or choose **How it works** in the wiki's top bar.
>
> **Want to try it?** Open the [**demo wiki**](https://claude.ai/artifact/ReM1BHJ7X2CVQVEbUrBa7M): the real web app on an invented firm, with nothing to install. Its source is [apps/web/demo](apps/web/demo/README.md).

## The problem

What a firm knows is scattered across people's heads, inboxes and spreadsheets. Two teams report the same fund's figures in different ways. A lesson learned on one deal never reaches the next team. A new analyst re-discovers conventions that everyone else takes for granted.

AI assistants make this more pressing. Left alone they start every task cold, or lean on whatever notes someone pasted in, with no check on whether those are current, approved or even permitted to be shared.

## What it does

Each person already has a "second brain": their own notes, preferences and lessons, which is also what their assistant (Claude Code or Codex) remembers about them. The Context Lake puts that inside a ladder of wider layers:

```
  Firm              rules and facts for everyone
    |
  Business unit     e.g. Private Credit
    |
  Team / fund       e.g. Meridian Direct Lending
    |
  You               your notes and preferences, private to you
```

- **Rules flow down.** At the start of each session your assistant receives a short briefing: firm rules, then business unit, then team, then your own notes. The most specific layer wins, except mandatory rules, which always apply.
- **Knowledge flows up, one step at a time.** Your assistant tidies your own notes without asking. When a note is a durable fact or convention that would help colleagues, it rewrites it in general terms and asks you to approve it for your team. It never skips a layer.
- **People stay in control.** Every change is recorded and can be undone with one click. Anything at business-unit or firm level, and any mandatory rule, always waits for a steward (the person responsible for that layer) to approve it in the web app.
- **Assistants ask, you approve.** A skill can prepare changes and show them to you in the chat. Nothing is saved until you open the lake, signed in, and approve them. You can change the wording or leave items out. No assistant can press Approve for you.
- **Agents can keep it in order.** A firm can host agents that look for broken links, contradictions, gaps and outdated pages, and check waiting changes. They report and propose to stewards, and approve nothing. See [Hosted agents](docs/guides/hosted-agents.md).
- **You have to be let in.** People in the firm's organisation file have access. Anyone else is refused until a steward adds them as a viewer of a particular team or topic, and viewers can read but not change anything.
- **Information barriers still apply.** Private-side material is kept from public-side people and their assistants, and nothing crosses the barrier without compliance sign-off.

### How a note moves up

Once you have approved it, a team-level note can go live without a steward only if **all** of these hold: it is a fact (instructions for assistants always go to a steward), public-side, free of secrets and sensitive topics, durable rather than a personal preference, still says what the original notes say, and either two teammates independently hold a similar note or the person proposing it is a steward of that team. Stewards are told about every automatic move and can undo it. Everything else goes to a steward for review.

### Where the numbers live

Some figures change all the time: fund AUM, performance, attribution. The lake never holds them, because a copy is out of date the next day. It records **where the figure is, who owns it, how to get it and which procedures use it**. Ask your assistant for the latest AUM and it can tell you which pack to open and which date to use. Try to save the figure itself to a shared page and the lake says no and shows you the source instead.

Four kinds of page work together: **systems**, **data sources**, **procedures** (how a job is done, step by step) and **profiles** (what a team does and which teams it works with). They link to each other, so a data source shows every procedure that relies on it.

These start with you. Your own procedures and profile are private. A procedure can move up to your team, then your business unit, then the firm, and a steward approves each step. Your profile never moves. Shared pages name teams and roles, not people.

### What never moves

Your assistant will not promote, and the lake will not accept into shared layers, anything about: leavers, redundancies, HR and performance matters, individual pay, health, personal circumstances, legal matters about people, inside information (MNPI) or named-client confidential details. It keeps such things personal, or does not save them at all. Personal preferences and secrets (passwords, keys, tokens) never move either.

When teammates hold similar notes you see only a count ("3 teammates hold a similar note"), never who or what. This is checked only inside one team of three or more, on one side of the barrier.

## What you see: the wiki

You work with the lake through a wiki in your browser. If you have used Confluence or a DevOps wiki it will feel familiar: a list of pages on the left, the page in the middle, search at the top. It comes in a light and a dark theme.

![The home page: what needs your attention, your teams and every page you may read](docs/screenshots/wiki-light.png)

Every fund, company, topic and team has a page, grouped in the list on the left. The main facts sit in a table, blue links jump to related pages, and "Linked from" shows who mentions this page. If sources disagree, the page says so at the top. Press Ctrl+K (or Cmd+K) to search from anywhere.

**Your own structure.** The firm lists its topics in one file, along with any other way it likes to browse, such as regions or products. The wiki follows that file: browse each list, search it by any name people use, and combine them, for example covenants in Europe. The same file can explain the words your firm uses in its own way, so assistants understand them too. See [Your firm's hierarchies](docs/guides/hierarchies.md).

**Something missing?** Choose New page beside the list of pages. A steward approves it before anyone else sees it.

**Spotted something wrong?** Choose Edit on any page and suggest a new value with a reason. On a procedure, system, data source or profile you can change every part, including its steps. Nothing changes until a steward has read and approved it. History shows every change to a page, and any change can be undone.

**Has your assistant suggested something?** Follow the link it gives you, or open your Inbox. Tick what you agree with, correct the wording, and choose Approve. Your own notes are saved at once. Anything your team will read may still go to a steward.

![The approval page: each change your assistant asks for, who will read it and what happens next](docs/screenshots/approve-proposal.png)

![The graph: click any dot to open its page](docs/screenshots/graph-funds.png)

The Graph shows how pages connect, gathered into groups: by topic, by kind of page, or by which pages link to each other. Choose how much it shows, from one bubble per group to every page and every link. Click a dot to open its page.

![The Inbox: suggestions, approvals, disagreements and what was added automatically](docs/screenshots/inbox-triage.png)

The Inbox lists suggestions for you, changes waiting for your approval, what you sent and what became of it, sources that disagree, and what was added automatically. A steward can see exactly what a change does before approving it, says why when turning one down, and can undo it afterwards.

![The guided tour](docs/screenshots/tour-step.png)

The guided tour opens on your first visit and walks through each page in a few steps. The question mark in the top bar explains the page you are on and replays the tour.

## Getting started

1. **Open the wiki** at the address your team gives you and sign in as usual.
2. **Take the tour.** It opens by itself the first time. Replay it any time from the question mark in the top bar.
3. **Connect your assistant.** Create an access token with **Connect your assistant** in your account menu (your initials, top right) (it is shown once and lasts 90 days), then follow the [plugin guide](plugin/README.md) for Claude Code, Codex, OpenCode or Pi. Treat the token like a password.
4. **Read the plain-English guide** to what your assistant does with your notes: [Curation user guide](docs/guides/curation-user-guide.md).
5. **Create your baseline.** Tell your assistant "set up my baseline". It drafts how you work, asks about the gaps, and saves only what you approve: [Create your baseline](docs/guides/baseline-user-guide.md).

ChatGPT and claude.ai are not supported yet: they need a sign-in flow that has not been built.

6. **Keep it current.** Open **Contribute** in the wiki and paste the text into your assistant, or just ask it over MCP. It can look through your own work every week for new systems, teams and routines, take out names and figures, and leave the rest for you to approve. If you look after a topic or team, a second text makes your assistant its librarian: [Contribute](docs/guides/contribute.md).

## Status and what is next

This is a deliberately small first version, ready to deploy as one container behind the firm's single sign-on, with nightly backups. It runs today on invented demonstration data for a fictional firm, "Meridian". It includes the wiki, the four layers, agent-driven curation and the guardrails above.

Next, in rough order: smarter matching of similar notes, tuning of the sensitive-topic checks with compliance, organisation changes made through approvals in the app rather than a file, review dates on older items, off-site backups, and ChatGPT and claude.ai support. The full list is in [TODO.md](TODO.md). To keep the product simple, several investment-platform extras were removed; they can be restored from commit `d84b071` in the original development history, which published copies leave out if a real need appears.

## For technical readers

- [Your own copy](docs/guides/own-copy.md): move the code to your firm's Git host, build from your own mirrors, what leaves the network, and what a security review needs
- [Contributing](CONTRIBUTING.md): the checks to run before a merge and before a release
- [Technical overview](docs/technical-overview.md): architecture, data model, authentication, approval rules, tools and routes
- [Explainer page](docs/explainer/index.html): a standalone interactive walkthrough. The wiki serves it at `<base>/explainer.html` ("How it works" in the top bar); edit the copy in `docs/explainer/`, which the web build copies in
- [Plugin and skills](plugin/README.md): one folder for Claude Code, Codex, OpenCode and Pi, and how to move the skills to LangSmith
- [Hosted agents](agents/README.md): the package that runs them, always on or on a schedule
- Runbooks: [Claude Code](docs/runbooks/01-claude-code-mcp.md), [Codex](docs/runbooks/02-codex-mcp.md), [backup and restore](docs/runbooks/06-backup-restore.md), [deploy on Coolify](docs/runbooks/07-deploy-coolify.md), [curation operations for stewards](docs/runbooks/08-curation-operations.md), [use another database](docs/runbooks/09-change-database.md), [skills that propose changes](docs/runbooks/10-skills-that-propose.md)
- Design decisions: [ADR index](docs/adr/), in particular [ADR-011 layers and promotion](docs/adr/ADR-011-organisational-layers-and-promotion.md), [ADR-012 agent-driven curation](docs/adr/ADR-012-agent-driven-curation.md), [ADR-013 viewer access and sign-in modules](docs/adr/ADR-013-viewer-access-and-sign-in-modules.md) and [ADR-014 search and line references](docs/adr/ADR-014-search-and-line-references.md)

## Licence

Required Notice: Copyright (c) 2026 David Edgeley (https://github.com/drdedge)

Free for individuals and other noncommercial use, under the [PolyForm Noncommercial License 1.0.0](LICENSE). **A business needs a commercial licence from David Edgeley before it uses the lake, a trial included.** See [LICENSING.md](LICENSING.md).
