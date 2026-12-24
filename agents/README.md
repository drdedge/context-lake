# The hosted agents

A small Python package that runs the lake's agents on your own infrastructure: always on, from cron, or as steps of a DAG. It is not part of the lake's image. It reaches the lake over HTTPS with agent keys, and any model it uses is yours, with your key.

What the agents do and how to let them in: [Hosted agents](../docs/guides/hosted-agents.md). Why they work this way: [ADR-020](../docs/adr/ADR-020-hosted-agents.md).

## Run it

```bash
pip install ./agents                 # add [claude] for Claude: pip install './agents[claude]'
export ECL_URL=https://apps.example.com/ecl
export ECL_AGENT_KEYS=/etc/ecl/agent-keys.txt   # the lines from the Agents screen
ecl-agents check                     # is every key let in?
ecl-agents run                       # every job once, then stop
ecl-agents run pages --unit team-clo-analytics
ecl-agents watch --every 3600        # always on
```

Each job prints one line of JSON with counts and ids, never the text of a page. Exit codes: `0` finished (also when there was nothing to do), `1` a run could not be finished, `2` the settings are wrong. Nothing is kept between runs, and running twice files nothing twice, so a scheduler may retry freely.

| Host | Start from |
|---|---|
| A container that is always on | [Dockerfile](Dockerfile) and [examples/compose.yaml](examples/compose.yaml) |
| cron | [examples/crontab](examples/crontab) |
| Airflow | [examples/airflow_dag.py](examples/airflow_dag.py) |
| Prefect, Dagster, a Lambda, anything in Python | `run_job(Lake(url, key), "pages", Settings.from_env())` |

## Settings

| Variable | Meaning |
|---|---|
| `ECL_URL` | The lake's address with its base path. `https` only, except on this machine or to a container by name |
| `ECL_AGENT_KEYS` | The key file: agent, unit, key on each line ([example](examples/keys.example.txt)). Add the jobs for an agent you named yourself |
| `ECL_AGENT_KEY`, `ECL_AGENT_JOBS` | One key and its jobs, instead of a file |
| `ECL_AGENT_MODEL` | `none` (default), `claude`, or `package.module:function` |
| `ECL_AGENT_LIMIT` | Most items for one run. Default 10, at most 25 |
| `ECL_AGENT_PRIVATE_MODEL` | `allowed` once your firm has approved the model for private-side text. Without it, private-side agents use the rules only |
| `ECL_CLAUDE_MODEL` | Another Claude model than `claude-opus-5-6` |

Private-side agents do not run while a LangSmith tracing variable is on.

## The model

**None.** The agents pass on what the lake's rules found. The proposal checker speaks up only when a change disagrees with something on file or links to nothing.

**Claude.** `ECL_AGENT_MODEL=claude`, one question for each item. A hosted runner takes `ANTHROPIC_API_KEY` from its secrets. To try it on your own machine:

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

Claude Opus 5.6 needs 30 days of data retention. If your firm has zero data retention, set `ECL_CLAUDE_MODEL=claude-opus-5-5`. If a safety check stops the model, another Claude model answers instead.

**Any other.** Write a function that takes the instructions, the material and a JSON schema, and returns the answer as JSON:

```python
def ask(instructions: str, material: str, schema: dict) -> str: ...
```

The model gets no tools and sees one item at a time. An answer about anything else, or with a quote that is not on the page, is dropped.

## In another framework

An agent in LangSmith, Claude, OpenCode or Pi can do the same work with the lake's tools. Give it two things:

1. The MCP server `<ECL_URL>/agent-mcp` (streamable HTTP) with the header `Authorization: Bearer <agent key>`.
2. The instructions for one job: `ecl-agents instructions pages`. They are plain Markdown, in [ecl_agents/instructions](ecl_agents/instructions).

Give it no other tools. There the model reads whole pages and calls the lake itself, so only the lake's own checks stand between a misleading page and a poor finding. Use a public-side key only: LangSmith and other tracers must never see private-side text.
