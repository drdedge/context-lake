# ADR-022: Every Tool Is Labelled, and a Firm Can Switch Tools Off

- **Status:** Proposed (2026-12-23)
- **Builds on:** ADR-013 (viewers), ADR-017 (proposals), ADR-020 (hosted agents)
- **Scope:** `context_core/assistant_tools.py`; `context_mcp/server.py`, `agent_server.py`, `catalogue.py`; `context_api/deps.py`, `tools_routes.py`; the Tools screen in `apps/web`

## Context

The product owner asked for a page like an OpenAPI reference for the MCP servers, and for tools to be shown in the way enterprises expect, so that a client can discover all of them and an administrator can allow or stop them. Write access is what enterprises worry about.

Until now no tool said whether it reads or writes. A client had to assume the worst of each one, or trust its name.

What we found (December 2026):

- The [MCP specification](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) has labels for this: a title, read-only, destructive, idempotent and open-world. Clients must treat them as hints. A server lists the tools available to whoever asks, and that list may differ by sign-in.
- [Claude for organisations](https://support.claude.com/en/articles/11176164-use-connectors-to-extend-claude-s-capabilities) groups a connector's tools into read-only and write or delete, and an owner sets each to always allow, always ask or blocked. Its [checklist for connectors](https://claude.com/docs/connectors/building/review-criteria) asks for a title and labels on every tool.
- [ChatGPT and Codex](https://developers.openai.com/plugins/reference) expect the read-only, destructive and open-world labels. [VS Code](https://code.visualstudio.com/api/extension-guides/ai/mcp) skips its question for tools labelled read-only.
- [GitHub's server](https://github.com/github/github-mcp-server/blob/main/docs/server-configuration.md) has a read-only mode that outranks every other setting. [Atlassian's](https://support.atlassian.com/security-and-access-policies/docs/configure-atlassian-mcp-server-permissions/) lets an administrator block reading, writing or searching, and tells the user that the organisation did so.

## Decision

1. **Everything is on and labelled by default.** Each tool on both servers has a title and all four labels, worked out from what it really does. An administrator's own console can then sort and restrict them.
2. **A firm can switch tools off in the lake.** `assistants.switched_off` in the organisation file takes `notes`, `changes` or single tools. A group also covers tools added in later versions, so a firm that wants no writing does not have to read release notes.
3. **The lake enforces the switch.** It holds for MCP, for the same tool over plain HTTP, and for a tool reached through another: an item in `propose`, or a suggestion accepted with `decide`. A name or a route that is not on the list is refused.
4. **A switched-off tool is not offered, but it is not a secret.** It is left out of `tools/list`, because the specification says that list holds what is available, and a model wastes calls on tools that always refuse. A client that calls it anyway is told that the firm switched it off. The Tools screen and `GET /agent/v1/tools` list everything with its state.
5. **The organisation file holds the switches, not a screen.** That file already says who has access and what hosted agents may do. A change to it is reviewed and has a history, and nothing in a browser can turn writing back on. The price is a restart. A mistake in these lines, a misspelt heading included, stops the lake from starting.
6. **Hosted agents keep the control they have.** The `may` list of an agent decides. Its tool list now shows only what it may do.
7. **The page is drawn from the running servers**, so it cannot go out of date.

## Consequences

- `remember` and `sync_memories` are labelled as able to remove, which is true of a person's own notes. Some clients will ask before each one. An administrator can allow them.
- `curation_inbox` is labelled read-only although it refreshes the list of suggestions. `list_work` is not: it starts a run, closes findings and withdraws agents' proposals that have gone out of date.
- With `ECL_ASSISTANT_CHANGES=direct`, `propose_correction` can take effect without the person's page, so it is then labelled destructive.
- A switch does not limit the person, who can still do the same in the web app.
- Clients learn of a change when they next ask for the list. Switches change at a restart, and the lake refuses a call from an old list.
- Not included: access tokens that can only read. The check has one place where that can be added.
