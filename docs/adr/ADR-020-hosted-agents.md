# ADR-020: Hosted Agents Report and Propose, People Decide

- **Status:** Proposed (2026-12-23)
- **Builds on:** ADR-003 (the barrier), ADR-007 (change sets), ADR-012 (curation), ADR-015 (storage ports), ADR-017 (proposals), ADR-019 (usage)
- **Scope:** `context_core/agents.py`, `agent_service.py`, `agent_work.py`; `context_storage/agent_store.py`; `context_mcp/agent_server.py`; `context_api/agents_routes.py`; the Agents screen and Inbox in `apps/web`; the runner in `agents/`

## Context

The product owner asked for two connections to the lake: the one people's assistants use to read, work and propose, and a second for always-on agents that manage, curate and review. With it, a package of agents that a firm can host on always-on or scheduled infrastructure and that no person runs.

Until now every caller was a person or their assistant, with that person's access. An agent that works at night for a whole team is neither. Lending it a steward's token would let it read as that steward, on every side they may see, and approve as them.

## Decision

1. **An agent has its own identity.** It is listed under `agents` in the organisation file: which units it may work in, on which side of the barrier, what it may do (`report`, `fix`, `review`) and how much it may leave waiting. A mistake in that list stops the lake from starting. Nobody can sign in under an agent's name.
2. **A steward lets it in.** A key is for one agent in one unit. Only a steward of exactly that unit makes one, signed in, and only if they may see the agent's side themselves. It lasts 90 days, or up to 365. It stops working when the agent leaves the file, when the key is revoked, and when whoever made it is no longer a steward there or may no longer see that side.
3. **It has its own door.** `/agent-mcp` accepts agent keys only, and agent keys work nowhere else. What the caller says about its agent or run in headers is ignored there.
4. **It writes only where its readers are exactly its own.** An agent for a team also reads the business unit and the firm, as any member does. But what it reports, proposes or notes is only ever about pages and facts read by exactly its unit, on exactly its side. So nothing it read elsewhere can surface in front of someone who could not read it there.
5. **It never decides.** A steward approves every change in the web app, whatever the change is. The change is applied with that steward's authority, so when a rule asks for a second approver as well, the steward must still be one when the last approval arrives. An agent may correct or retire a fact and edit a page's text. It cannot add or delete, or touch rules, readers, owners, names, topics or anything else about a record. A steward's assistant cannot approve an agent's change for them.
6. **Its review is a note.** It stands beside a waiting change for whoever decides, and counts as nothing. It is not left on a change that crosses the barrier, or on another agent's change. "Found nothing to question" is hidden when the lake's own checks have a warning, and refused when the agent was not shown the whole change: a long text is cut, only the first ten items are listed, and what changes besides the text is named but not shown.
7. **The lake picks the work.** `list_work` finds candidates by fixed rules: links that lead nowhere, figures that go out of date, pages left alone for 180 days (most read first), entries that contradict or repeat each other, names and terms with no page. What is waiting or was decided is left out. An agent does not have to be told by a page what to do next.
8. **It cannot flood anyone.** There is a limit on what may wait (10 by default), one open change for each page, and 120 calls a minute. A dismissed finding comes back only once the page has changed and 30 days have passed. After five declines in a row an agent pauses for seven days.
9. **Everything is logged, without words.** The log holds the agent, unit, run, action, record id and outcome for 180 days. It never holds what was searched for or read, or anything an agent wrote. The unit's stewards read it.
10. **The runner is a separate package.** `agents/` needs only Python and reaches the lake over HTTPS. The model is the firm's choice, with the firm's key: none, Claude, or any function. The lake still holds no model key.

## Text on a page can try to steer an agent

Nothing detects such text reliably, so the design does not depend on detecting it. In the runner the model has no tools. It is shown one candidate as data and may only answer about that one, in a fixed form, with quotes that must be on the page. The lake then checks everything again: the run, the reach, the quotes, and that the text holds no secret, sensitive topic, person's name, moving figure, hidden text or web address that was not on the page. What is left is a poor finding, and a person reads it.

An agent hosted in another framework has the lake's tools itself, so only the lake's own checks apply to it.

## Findings

A finding is not a change set, because it changes nothing. It holds the ids of the records, a stamp of each as it was, a summary and short quotes. A quote with a secret, a sensitive topic or a moving figure is not kept. A steward sees a finding only if they can open every record it is about. Once one of those records has changed the words are no longer shown, and they are removed the next time an agent of that unit runs. When a finding is decided, only the fact that it was is kept.

## Consequences

- **The steward who made a key does not approve what that agent proposes, apart from small fixes.** Another steward does, as with a person's own assistant ([ADR-021](ADR-021-small-fixes-and-second-stewards.md)). The first version let the maker approve everything, because many teams have one steward. One rule for all assistants is easier to explain, and a sole steward can turn the proposal down and make the change by hand.
- A unit needs a second agent, listed as `private_side`, for its private-side pages. No agent works above the wall.
- On the private side unexplained terms are not suggested for the glossary, because everyone can read the glossary and the term could be the name of a deal.
- The runner refuses private-side work while a LangSmith tracing setting is on, and with a model until the firm has said that the model may see such text.
- `list_work` reads everything the unit may read. That takes longer on a large lake, so run agents hourly rather than every minute.
- Findings appear in the web app only. Assistants do not see them in `curation_inbox`.
- A database added by someone else (runbook 09) may leave out the `agents` port. The lake then runs without hosted agents.
- The lock that keeps two agents from filing the same thing, and the limit on calls, work within one process, like the rest of the lake.
