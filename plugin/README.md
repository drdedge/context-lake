# Enterprise Context Lake plugin

One folder that connects a coding assistant to the lake. The assistant then starts each session knowing your firm, business unit, team and personal context, keeps your own notes tidy, and suggests what could help your team. Plain-English guide: [docs/guides/curation-user-guide.md](../docs/guides/curation-user-guide.md).

| Assistant | Skills | Lake tools | Briefing at session start | Sends local memory files |
|---|---|---|---|---|
| Claude Code | yes | yes | yes | yes, at session end |
| Codex | yes | one extra command | yes, once you trust the hook | by hand |
| OpenCode (version 1) | yes | yes | yes | no, it saves notes with `remember` |
| Pi | yes | yes | yes | no, it saves notes with `remember` |
| Other clients | yes | add the server yourself | ask it to call `get_context` | no |

The first four were checked on 22 December 2026 with Claude Code 2.1.356, Codex 0.179.0, OpenCode 1.19.6 and Pi 1.11.0.

Writing a skill of your own that suggests changes to the wiki? See [skills that propose changes](../docs/runbooks/10-skills-that-propose.md).

## Before you start

1. Open the lake in your browser, open your account menu (your initials, top right), choose **Connect your assistant** and create a token. Copy it once.
2. Put these in your shell profile (or load the token from your keychain):

```bash
export ECL_URL="https://lake.example/ecl"
export ECL_TOKEN="ecl_..."
```

Every assistant below uses these two settings. Never write the token into a file in a repository or a note. If either is missing, or the lake cannot be reached, the assistant still starts, without the lake.

## Claude Code

```bash
claude plugin marketplace add https://git.example.com/your-team/enterprise-context-lake.git
claude plugin install ecl@context-lake
```

Check with `/mcp` (server `ecl` connected) and `/skills`. Details: [runbook 01](../docs/runbooks/01-claude-code-mcp.md).

## Codex

```bash
codex plugin marketplace add https://git.example.com/your-team/enterprise-context-lake.git
codex plugin add ecl@context-lake
codex mcp add ecl --url "$ECL_URL/mcp/" --bearer-token-env-var ECL_TOKEN
```

Then open `/hooks` in Codex and trust the session-start hook. Details: [runbook 02](../docs/runbooks/02-codex-mcp.md).

## OpenCode

Add the folder to `~/.config/opencode/opencode.json`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "plugin": ["/path/to/enterprise-context-lake/plugin"]
}
```

Check with `opencode mcp list`. The briefing is kept in `~/.cache/ecl/`, readable only by you. `opencode debug config` prints the token, so do not share its output. OpenCode version 2 changes the plugin and server settings and has not been tried.

## Pi

```bash
pi install /path/to/enterprise-context-lake/plugin
```

Check with `/mcp` inside Pi.

## Other clients

The folder follows the open [Agent Plugins](https://vercel.com/kb/guide/agent-plugins) format (`plugin.json` and `skills/`), so clients that support it can load the skills. Otherwise copy the folders in `skills/` to `~/.agents/skills/`. That format has no safe place for a token, so add the server in the client's own settings: streamable HTTP, address `$ECL_URL/mcp/`, header `Authorization: Bearer <token>`. The server also sends the curation rules itself. These clients have not been tried.

## Start with a baseline

Ask your assistant to **"set up my baseline"**. The `ecl-baseline` skill looks through the mail, chats and folders you choose, drafts your procedures, asks you about the gaps, and shows you every record before anything is saved. It needs Python 3.10 or later. Guide: [Create your baseline](../docs/guides/baseline-user-guide.md).

It reads mail, Teams and SharePoint only through connectors you already have in your assistant. Folders and network drives need none. To see it work on invented data, with no assistant or account, run `python scripts/try_baseline.py` from the top of the repository.

**Before a firm rolls it out:** a person's mailbox holds other people's data too. The UK regulator requires an impact assessment before monitoring mail or messages. This skill runs for the person themselves and is not monitoring, but ask your data protection lead to confirm that, and tell staff what it does.

## Keep contributing

- **"Set up my regular sweep"** (`ecl-contribute`) looks through the places you agreed to for what is new, with you or on a schedule, and proposes it. It uses the checks of `ecl-baseline`.
- **"Be the librarian for <topic or team>"** (`ecl-librarian`) lists what that area leaves open or gets wrong, asks you, and proposes your answers.

Neither needs this plugin. Over MCP, ask your assistant to help you contribute: the `contribute_guide` tool gives it the steps, and the prompts `contribute` and `librarian` do the same as commands. The **Contribute** page has a text to paste. Guide: [Contribute](../docs/guides/contribute.md).

## LangSmith

The skills are plain Agent Skills, which LangSmith Context Hub stores as they are:

```bash
pip install "langsmith>=0.7.35"
python plugin/langsmith/push_skills.py --dry-run   # lists the files
python plugin/langsmith/push_skills.py             # needs LANGSMITH_API_KEY
```

This sends the `ecl-curate`, `ecl-capture` and `ecl-traces` skills, which are generic instructions and scripts. It never reads the lake. `ecl-baseline`, `ecl-contribute` and `ecl-librarian` are left out, because they read people's mail and files or the lake, and LangSmith would keep a copy.

**Do not connect a LangSmith agent, or any assistant traced to LangSmith, to the lake yet.** Whatever an agent reads ends up in its traces, and private-side material must never go into LangSmith. A server added to LangSmith Fleet with a fixed header also makes everyone the same person. See [TODO.md](../TODO.md) for what is needed first.

## Not supported yet

ChatGPT and claude.ai need OAuth. See [ADR-012](../docs/adr/ADR-012-agent-driven-curation.md).

## What is in the folder

Everything that carries meaning is shared. The rest is thin wiring.

| Path | Used by |
|---|---|
| `skills/` | every assistant; `ecl-traces` is [optional](../docs/guides/learning-from-traces.md) and holds its own scripts; `ecl-curate` is also the MCP server's `curate` prompt |
| `start/` | the texts behind the **Contribute** page, served by the lake |
| `scripts/ecl_sync.py` | Claude Code and Codex hooks. A copy of `scripts/ecl_sync.py`: edit the original and re-copy (a test compares them) |
| `.claude-plugin/plugin.json`, `.mcp.json`, `hooks/hooks.json` | Claude Code |
| `plugin.json`, `hooks/codex.json` | Codex and other Agent Plugins clients |
| `package.json`, `clients/` | OpenCode and Pi |
| `langsmith/push_skills.py` | LangSmith |

The catalogue that Claude Code and Codex install from is `.claude-plugin/marketplace.json` at the top of the repository. When you release a change, raise the version in all three manifests (a test checks that they match). Installed copies stay on the old version until it changes.
