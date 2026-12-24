# Learning from agent traces

Agents already leave a record of their work in LangSmith, Arize Phoenix or an OpenTelemetry store. That record shows what the wiki is missing: searches that found nothing, answers a person corrected, figures that agents keep looking up. The `ecl-traces` skill reads it and drafts changes to the wiki. A person approves each one.

It is an optional part of the [assistant plugin](../../plugin/README.md). The lake itself does not read traces, record traces, or connect to anything new.

## What it looks for

| Finding | Needs | Becomes |
|---|---|---|
| A person corrected an agent, or explained a bad mark | 1 conversation | A correction to the page the agent had read, or a new fact |
| Most answers given after reading a page were marked bad | 2 bad answers, and more than half of those rated | A question about that page |
| A search of the lake found nothing | 2 conversations | A gap, or a page that can be found under more names |
| The same kind of figure was fetched with the same tool | 3 conversations | A data source: where the figure is and who owns it, never its value |
| The same tools ran in the same order | 3 conversations | A question: is this a procedure worth writing down? |

These are fixed rules with no model. The person's own assistant judges the findings and writes the drafts, so the lake still needs no model key.

## What is read, kept and shown

1. **Where it runs.** On the computer of the person who runs the skill, with their own read-only key. The lake never sees a trace.
2. **What is read.** Only projects named in the settings file, for the last 7 days and at most 200 traces each unless asked otherwise. A session that ran in that time is read whole, because its private part may be older. A file is read whole.
3. **What is kept.** Nothing. The script writes no files. A finding reaches the lake only as a proposal, with its key, a count and dates.
4. **What the assistant sees.** Counts, tool names, page names, field names and up to three quotes of 200 characters. Numbers (except dates and conventions such as ACT/360), email addresses, links, long ids, titled names and the person's own sign-in are masked. Names of tools and pages are passed on only if they are shaped like names. A quote with a secret or a sensitive topic is withheld. The quotes go to whichever model the person's assistant uses, like the rest of their session.

**Limits.** Tempo cannot be asked for the rest of a session, so there a session is judged on the traces found in the window. Rules against sharing inside information are common in system instructions, so those are checked for a stated wall side only. Masking works by pattern. A plain name ("ask Sam") or a company name can remain in a quote, and unusual wording can get past the sensitive-topic check. The assistant is told to drop these, the lake checks every proposal again, and the person sees the exact text before anything is saved.

## Private-side traces

The skill is for public-side traces only. A conversation is used only if all of these hold:

- Every wall-side mark in it says public. One other mark on any step sets aside the whole conversation, and the session it belongs to.
- It carries a public mark, or the settings file states `"side": "public"` for the project. With neither, it is not used.
- No tool answer in it came from the lake for someone beyond the public side, or shows private-side content. The lake adds `wall_side` to every such answer, so this works without anyone marking the trace.
- Nothing said or fetched in it reads like inside information or a named client's position.

From LangSmith, the script asks for marks first and requests content only for conversations that pass. Phoenix and Tempo always send whole traces, so for those the project must be stated to be public-side before the script connects at all.

Private-side material must never be in LangSmith. If the script meets a conversation there that is marked or shown as private-side, it says so and tells the person to inform compliance.

**The statement `"side": "public"` matters.** Few agents mark their traces today, so for most projects it is the main safeguard. Whoever is responsible for the project should decide it, and private-side teams should send traces to a project of their own. The better way is to have agents mark their traces, on any span:

| Store | Mark |
|---|---|
| OpenTelemetry, Tempo | Attribute `ecl.wall_side` = `public_side`, `private_side` or `above_the_wall` |
| LangSmith | Metadata `ecl.wall_side`, or a tag such as `wall_side:public_side` |
| Phoenix | Attribute `ecl.wall_side`, or the same key inside `metadata` |

## Setting it up

Install the plugin, then ask the assistant to "review our agent traces". It helps write the settings file, which is described in [the skill](../../plugin/skills/ecl-traces/SKILL.md). To try it without any account, use the invented traces in this repository:

```bash
python plugin/skills/ecl-traces/scripts/find_updates.py --sources fixtures/traces/sources.json
```

| Source | How it is read | Tried against |
|---|---|---|
| LangSmith | Its version 2 run queries. `"api": "v1"` for self-hosted before 0.16 | Stand-in server, both versions |
| Arize Phoenix | Its REST API, with annotations | Stand-in server |
| Grafana Tempo | A search, then each trace | Stand-in server |
| Any OpenTelemetry store | A file in OTLP JSON, as the Collector's file exporter writes it | Invented file |

**Not yet tried against a real account.** LangSmith's documentation gives two addresses for version 2 (`/api/v2/runs/query` and `/v2/runs/query`); the first is used, and `"api_path": "/v2"` selects the other. Run `--check` first on a real project.

## Why it is built this way

- **Existing tools.** LangSmith Engine and Insights, Phoenix, LangMem, Letta and ACE were reviewed in December 2026. Those that suggest changes need a model key on a server or change the memory without a person. Three ideas were copied: look at the shape of a run before its content, record small separate changes, and give each finding a stable key so that a declined one stays declined.
- **Outside the server.** The lake keeps its single container with no outbound connections. A firm that does not want this can delete `plugin/skills/ecl-traces`.
- **Shared traces are not corroboration.** Two colleagues who run the skill on one project see the same evidence. The drafts go through the proposal screen, so they are never counted as two teammates agreeing.
