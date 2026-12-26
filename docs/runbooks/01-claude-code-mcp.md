# Runbook 01: Claude Code: plugin, MCP and memory sync

Connect Claude Code to the Enterprise Context Lake. The recommended route is the **plugin** in `plugin/`, which bundles three things:

1. **MCP** (`{ECL_URL}/mcp/`): ten curation tools (`get_context`, `search`, `read`, `remember`, `sync_memories`, `curation_inbox`, `promote`, `propose_correction`, `flag`, `decide`).
2. **Skills** `ecl-curate` and `ecl-capture`: they tell Claude when and how to use the tools, keep your own notes tidy without asking, promote only durable facts and conventions, and keep sensitive topics out of shared layers.
3. **Hooks**: at session start the layered briefing is pulled to `~/.claude/ecl/layers.md` and printed into the session; at session end your memory files are pushed (privately) to your personal layer.

Plain-English guide for users: [curation user guide](../guides/curation-user-guide.md). Plugin details: [plugin/README.md](../../plugin/README.md). Examples use the synthetic host `https://lake.example/ecl`.

---

## 1. Create a Personal Access Token

1. Open the lake in a browser (you arrive through the normal SSO) and choose **Connect your assistant** in the account menu (your initials, top right).
2. Create a token (name it after the machine, for example `work-laptop`). Default expiry is 90 days; the maximum is 365.
3. Copy the `ecl_...` value now. It is shown once and only its hash is stored. Revoke and re-create if you lose it.

Tokens work on `/mcp/*` and `/agent/v1/*` only. They cannot call `/api/v1/*` and cannot create or revoke tokens. A token acts as you: it sees what you can see, and its writes are marked as coming from an assistant (source `harness`), which the approval rules treat more strictly than your own edits in the web app.

## 2. Export `ECL_URL` and `ECL_TOKEN`

Set both in your shell profile (`~/.zshrc`, `~/.bashrc`) or load them from the OS keychain:

```bash
export ECL_URL="https://lake.example/ecl"
# Preferably read from the keychain instead of writing the literal token:
export ECL_TOKEN="$(security find-generic-password -s ecl-token -w)"   # macOS
# export ECL_TOKEN="$(secret-tool lookup service ecl-token)"            # Linux (libsecret)
```

**Never** put the token in a memory file, `CLAUDE.md`, `.mcp.json` or any file under `~/.claude`. The sync script scans memory files for `ecl_` tokens and refuses to upload any that contain one, but the safe rule is not to write it there at all.

## 3. Install the plugin

```bash
claude plugin marketplace add https://git.example.com/your-team/enterprise-context-lake.git
claude plugin install ecl@context-lake
```

The repository is its own plugin marketplace (`.claude-plugin/marketplace.json`). To try a local copy for one session, use `claude --plugin-dir /path/to/enterprise-context-lake/plugin`. The plugin registers the MCP server from its `.mcp.json`, which expands `${ECL_URL}` and `${ECL_TOKEN}` from your environment, so no secret lands in a file:

```json
{
  "mcpServers": {
    "ecl": {
      "type": "http",
      "url": "${ECL_URL}/mcp/",
      "headers": { "Authorization": "Bearer ${ECL_TOKEN}" }
    }
  }
}
```

Without the plugin you can register the server by hand with `claude mcp add --transport http ecl "$ECL_URL/mcp/" --header "Authorization: Bearer $ECL_TOKEN"` and copy the folders in `plugin/skills` into `~/.claude/skills/`. The MCP server also offers the curate skill as its `curate` prompt, and gives every connected client a short version of the same limits.

## 4. The briefing

At session start the plugin's hook runs `plugin/scripts/ecl_sync.py pull --quiet` and prints `~/.claude/ecl/layers.md` into the session: firm, business unit, team and personal directives. Lower layers override higher ones, except `[MANDATORY]` lines, which always apply. Claude can also call `get_context(task)` at any time for the same briefing plus counts of what is waiting in your curation inbox. If you do not use the plugin, add one line to `~/.claude/CLAUDE.md` and run the pull yourself:

```markdown
@~/.claude/ecl/layers.md
```

## 5. Hooks

`plugin/hooks/hooks.json` defines both hooks and calls the copy of the sync script inside the plugin (`${CLAUDE_PLUGIN_ROOT}/scripts/ecl_sync.py`; a test keeps it identical to `scripts/ecl_sync.py`). Behaviour you can rely on:

- Network timeout is 5 seconds. Any network or HTTP error, or a missing `ECL_URL` / `ECL_TOKEN`, prints a warning to stderr and exits 0. A hook never blocks or fails a session.
- If `pull` fails and there is a saved briefing, one line in front of it tells the assistant why, and when the briefing was last checked (kept in `layers.md.checked`).
- `pull` sends `If-None-Match` using the stored `layers.md.etag`; on `304` nothing is rewritten, otherwise the file is replaced atomically.
- Run manually to check: `python3 plugin/scripts/ecl_sync.py push --dry-run` (no network) and `python3 plugin/scripts/ecl_sync.py pull`.

### Tools that record sessions

Some tools keep a searchable copy of every assistant session, such as [Funes](https://github.com/huggingface/funes). They copy what the lake answered too, into a store that has none of the lake's access rules and that keeps it after someone loses access. Some can also publish that store: Funes uploads to Hugging Face once a memory is bound to it.

- People on the private side should not use such a tool on a computer where their assistant reaches the lake.
- Anyone else should ask their security team first, keep the store on their own computer, and never bind or push it.

## 6. What gets synced

`push` reads `~/.claude/projects/*/memory/*.md` (never `MEMORY.md`), parses the `name`, `description` and `type` frontmatter (`user`, `feedback`, `project`, `reference`) and sends each file with the key `<project-folder>/<name>`.

- **Only changes are sent.** The script records what this machine last sent in `~/.claude/ecl/synced-claude-code.json` (names and SHA-256 values, plus each note's one-line description, never its text) and skips notes that have not changed. It records a note only once the lake confirms it, so anything that fails is sent again next time. `--resend` sends everything again.
- **Secrets**: any file matching a credential pattern (cloud keys, tokens, private keys, passwords, connection strings with credentials, `ecl_` tokens) is skipped locally and again on the server. Nothing from it is stored, and only the reason is reported.
- **`reference` memories** must be short pointers (about 500 characters). Longer ones are skipped; keep a link, not copied content.
- **Deletions**: a note you delete on this machine is removed from the lake on the next push, but only if this machine sent it and nobody has rewritten it since. An empty folder, such as on a new machine, never removes anything. Use `--no-supersede` to turn removal off, and `--types feedback,project` to limit what is sent.
- **Several machines**: each one sends and removes only its own changes, so they can share your account. If you change the same note (same project folder and name) on two machines, the last push wins. Update the plugin on **every** machine: version 1.1.0 and earlier still removes other machines' notes. The first sync after updating sends every note on that machine once.

**Privacy.** Synced memories are personal: visible only to you, never rendered into anyone else's layers, and treated as background rather than instructions. They leave your personal scope only when promoted: by Claude through the `promote` tool under the `ecl-curate` skill, or by you in the web app (`POST /api/v1/promotions`). A promotion is a change set; whether it merges at once or waits for a steward depends on the [approval rules](../technical-overview.md#approval-rules). `user`-type memories can never be promoted, and text on a sensitive topic (leavers, redundancies, HR, pay, health and so on) is refused. Once Claude holds the skill it also tidies your personal layer itself, with the `remember` tool, and tells you in a line what it changed.

## 7. Verify

1. `curl -s -H "Authorization: Bearer $ECL_TOKEN" -o /dev/null -w "%{http_code}\n" "$ECL_URL/agent/v1/layers.md"` returns `200`.
2. Start Claude Code; `/mcp` lists `ecl` as connected, `/skills` lists `ecl-curate`, `ecl-capture` and `ecl-baseline`, and `~/.claude/ecl/layers.md` exists. Ask \"anything in my curation inbox?\" to exercise `curation_inbox`.
3. After a session, `curl -s -H "Authorization: Bearer $ECL_TOKEN" "$ECL_URL/agent/v1/memory/state?origin=claude-code"` lists your synced keys with their SHA-256.

---

## Local development (mock auth)

Run the server locally (`uvicorn context_api.main:app --host 127.0.0.1 --port 8000`, `AUTH_MODE=mock`). In mock mode identity headers replace the token:

```json
{
  "mcpServers": {
    "context-lake": {
      "type": "http",
      "url": "http://127.0.0.1:8000/mcp/",
      "headers": {
        "X-Mock-User": "user:public-analyst",
        "X-Mock-Actor-Mode": "obo",
        "X-Mock-Channel-Mode": "direct"
      }
    }
  }
}
```

Mock headers are rejected in production and in `entra_jwt` / `portal` modes.

### Surface-aware channel gating

- `"X-Mock-Channel-Mode": "shared"` models group chats and shared agent sessions.
- The server then omits the memory-writing tools (`remember`, `sync_memories`) from `tools/list`, blocks direct calls with `403 surface_policy_blocked`, hides `user` and `user_x_skill` claims, and returns `{ "memory_enabled": false, "notes": [], "watchlist": null, "alerts": [] }` from `context://memory/me`.

### Stdio transport (single-user process)

```json
{
  "mcpServers": {
    "context-lake-stdio": {
      "command": "/path/to/.venv/bin/python",
      "args": ["-m", "context_mcp", "--user", "user:pm-credit"]
    }
  }
}
```

---

## Flagging gaps and corrections

When Claude meets a stale, wrong or missing item it calls `flag(subject, kind, description)` with `kind` `gap`, `stale`, `wrong` or `contradiction`. The flag is stored as a quarantined team observation, never as a rule, and stewards review it in the Inbox. Text containing a secret or a sensitive topic is refused (`{outcome: "rejected", reasons}`). To fix an existing team, business-unit or firm claim, Claude uses `propose_correction` (`correct`, `retire`, `demote` or `personalise`); it never edits approved facts directly.
