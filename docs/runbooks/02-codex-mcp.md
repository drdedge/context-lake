# Runbook 02: OpenAI Codex CLI: plugin, MCP and layers

Connect Codex to the Enterprise Context Lake. Codex installs the same `plugin/` folder as Claude Code ([runbook 01](01-claude-code-mcp.md)), with the same two skills and personal access token. Checked with Codex CLI 0.179.0. Examples use the synthetic host `https://lake.example/ecl`.

---

## 1. Deployed lake

1. Create a personal access token and export `ECL_URL` and `ECL_TOKEN` (runbook 01, sections 1 and 2). Never put the token in `config.toml`, `AGENTS.md` or a note.
2. Install the plugin and register the server:

```bash
codex plugin marketplace add https://git.example.com/your-team/enterprise-context-lake.git
codex plugin add ecl@context-lake
codex mcp add ecl --url "$ECL_URL/mcp/" --bearer-token-env-var ECL_TOKEN
```

   The server is a separate command because Codex does not read a server address from an environment variable. It stores the address and the *name* of the token variable in `config.toml`, never the token.
3. Start Codex, open `/hooks` and trust the plugin's session-start hook. Codex skips plugin hooks until you do, and asks again when the hook changes.

At each session start the hook (`plugin/hooks/codex.json`) pulls your layered briefing into the plugin's data folder and adds it to the session. It needs `python3`, and it never blocks a session. The same briefing is available at any time from the `get_context` tool.

**Notes.** Codex saves notes with the `remember` tool as it works. If you keep notes as `<root>/<project>/memory/*.md` files with `name`, `description` and `type` frontmatter, you can also push them. The rules in runbook 01, section 6 apply:

```bash
python3 plugin/scripts/ecl_sync.py push --root ~/.codex/projects --origin codex --quiet
```

**Without the plugin.** Copy the folders in `plugin/skills` to `~/.agents/skills/`, and run the `codex mcp add` line above.

---

## 2. Local development (mock auth)

Start the local server (`AUTH_MODE=mock uvicorn context_api.main:app --host 127.0.0.1 --port 8000`) and configure the MCP endpoint:

```toml
[mcp_servers.context_lake]
url = "http://127.0.0.1:8000/mcp/"
http_headers = { "X-Mock-User" = "user:public-analyst", "X-Mock-Actor-Mode" = "obo", "X-Mock-Channel-Mode" = "direct" }
```

Mock headers and `Bearer mock:*` tokens are rejected with `401` in production and in every mode except `mock`.

---

## 3. Stdio transport

Use stdio when running Codex offline without a persistent HTTP server:

```toml
[mcp_servers.context_lake_stdio]
command = "/path/to/.venv/bin/python"
args = ["-m", "context_mcp", "--user", "user:fund-steward", "--channel-mode", "direct"]
```

---

## 4. Verifying tools

1. List the tools. In direct mode you should see the ten curation tools: `get_context`, `search`, `read`, `remember`, `sync_memories`, `curation_inbox`, `promote`, `propose_correction`, `flag` and `decide`, plus `propose` for skills, `find_data` for where figures live, `domain_work` for people who look after an area, `read_wiki_structure` for browsing pages and `contribute_guide` for the steps of contributing, fifteen in all. In `shared` channel mode the memory-writing tools are hidden.
2. Call `get_context`: it returns your layers as markdown, an `etag`, your units and `pending` counts.
3. Ask Codex "anything in my curation inbox?": it should call `curation_inbox` and report suggestions, approvals and recent automatic merges.
4. Ask it to `read` a page by its key, for example `unit:team-a1`: you should get markdown with links and numbered sources.
