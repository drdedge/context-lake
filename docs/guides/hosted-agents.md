# Hosted agents

Four agents look after the wiki while nobody is watching. They read, report and propose. A steward decides everything they raise.

| Agent | Looks for | What the steward gets |
|---|---|---|
| Page keeper | Links that lead nowhere, figures that go out of date, pages nobody has touched for 180 days (most read first) | Findings |
| Consistency checker | Entries that contradict or repeat each other | Findings, or a proposed correction |
| Gap finder | Names and terms with no page, details people will ask about | Findings |
| Proposal checker | Waiting changes that disagree with what is on file | A note beside the change |

## Two connections

| | For | Address | Key |
|---|---|---|---|
| User MCP | A person's assistant: read, work, propose | `/mcp` | The person's own token (`ecl_...`) |
| Agent MCP | Hosted agents: curate and review | `/agent-mcp` | A key for one agent in one unit (`ecla_...`) |

Neither key works at the other address.

## Set them up

1. **List them** under `agents` in the organisation file. [The example file](../../config/org.example.yaml) has all four. Restart the lake.
2. **Let them through the sign-on proxy.** Exempt `POST /agent-mcp` and `POST /agent-mcp/` ([runbook 07](../runbooks/07-deploy-coolify.md)).
3. **Make the keys.** A steward opens **Agents** in the wiki and chooses **Make a key for each**. The keys are shown once, as lines for the runner's key file.
4. **Host the runner** as described in [agents/README.md](../../agents/README.md): always on in a container, or from cron or Airflow.
5. **Check it** with `ecl-agents check`. Then do one run and look in the Inbox.

Start with one team and no model. The rules alone find broken links, contradictions and missing pages. Add a model once the stewards like what they get.

## Settings in the organisation file

| Setting | Meaning |
|---|---|
| `id` | Lower-case letters, digits and hyphens. Appears in the history, so do not reuse it for something else |
| `name` | What stewards see |
| `units` | A list of unit ids, or `all` |
| `wall_side` | `public_side` (default) or `private_side`. An agent looks after one side. List a second one for the other |
| `may` | `report`, `fix`, `review`. Default: `report` |
| `open_limit` | How much it may leave waiting in one unit, 1 to 50. Default: 10 |

## For stewards

- **Inbox, Found by agents.** *Dealt with* means that you fixed it. *Not a problem* means that you do not want to hear of it. It comes back only if the page changes and a month has passed.
- **Inbox, Waiting for approval.** An agent's proposal says "(hosted agent)" after its name. Read it like any other. If you made the agent's key, you can approve only its small fixes (a listed spelling slip or a dead wiki link); another steward approves the rest. You can always turn it down, and undo it after it is approved. With one steward, make the larger changes by hand.
- **Agents.** Which agents may work for you, when each last ran, their keys, and everything they did. Revoke a key to stop an agent at once.
- **An agent paused itself.** Its last five were declined. If they were poor, change its model or instructions, or take it off the list.
- **A key says Stopped.** Whoever made it is no longer a steward of the unit, or the agent is no longer in the organisation file. Make a new key.

The reasons behind these rules are in [ADR-020](../adr/ADR-020-hosted-agents.md).
