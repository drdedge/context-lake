# Tools for assistants: see them and control them

The lake has two MCP servers. People's assistants use `/mcp`, hosted agents use `/agent-mcp`. **Tools** in the wiki's sidebar lists every tool of both: what it does, whether it writes, its inputs and an example. Programs get the assistants' list as JSON from `GET /agent/v1/tools`, with a personal access token.

## What each tool can do

| Group | Tools | Effect |
|---|---|---|
| `read` | `get_context`, `search`, `read`, `read_wiki_structure`, `find_data`, `curation_inbox`, `domain_work`, `contribute_guide` | Changes nothing on a page |
| `notes` | `remember`, `sync_memories` | Saves, overwrites or deletes the person's own notes, which nobody else reads |
| `changes` | `propose`, `promote`, `propose_correction`, `flag`, `decide` | Asks for a change to a shared page, flags a problem, or settles an inbox item. The person and the approval rules decide what is saved |

No tool reaches anything outside the lake.

## Three places to control them

1. **In the lake, for everyone's assistants.** Nothing on a person's machine can get round this. In the organisation file:

   ```yaml
   assistants:
     switched_off: [changes]        # or [notes, changes], or single tools such as [decide, sync_memories]
   ```

   Check the file with `python -m context_api.hierarchies check config/org.yaml`, then restart the lake. A misspelt name stops it from starting. `[notes, changes]` leaves reading only, also after an upgrade that adds tools.
2. **In the assistant's own administration.** The labels let it tell reading from writing. Claude for organisations: **Organization settings > Connectors > (the connector) > Tools**, then Always allow, Always ask or Blocked. Codex: `enabled_tools` and `disabled_tools` for the server in `config.toml`. Other products have similar settings.
3. **For a hosted agent.** Its `may` list in the organisation file ([guide](hosted-agents.md)).

## A cautious start

- Switch off `changes` for the first weeks. People read through their assistants and edit in the wiki.
- Switch `changes` on once stewards are used to the Inbox. Assistants then propose, and nothing is saved until the person approves it on a signed-in page.
- Switch off `notes` if the firm does not want assistants to store anything from a conversation.

An assistant that calls a tool you switched off is told that the firm did so, and that people can still work in the web app.

The reasons are in [ADR-022](../adr/ADR-022-tool-labels-and-switches.md).
