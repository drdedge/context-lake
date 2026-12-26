# Skills that propose changes

For people who write skills or agents. It shows how to have a skill suggest a change to the wiki, and what the person then sees.

The rule is short. **The assistant asks, the person approves, and the approval rules decide the rest.** A skill needs one call. It cannot approve its own proposal, and no setting changes that.

## Before you start

- The person has connected their assistant to the lake ([runbook 01](01-claude-code-mcp.md) or [02](02-codex-mcp.md)). A proposal is made in their name, with their access.
- `ECL_PUBLIC_URL` is set on the server, so that links in a chat open the wiki ([runbook 07](07-deploy-coolify.md)).

## The one call

With MCP, call the `propose` tool:

```json
{
  "skill": "month-end-close",
  "title": "Two things we learned closing November",
  "reason": "Came up while preparing the November pack",
  "items": [
    {"key": "tape-order", "kind": "fact", "to": "team-clo-analytics",
     "text": "The trustee tape is loaded before the cash reconciliation starts"},
    {"key": "my-order", "kind": "note", "title": "Checking order", "text": "I check the trustee tape first"}
  ]
}
```

Without MCP, send the same JSON to `POST <address>/agent/v1/proposals` with the header `Authorization: Bearer <token>`.

The answer has `status: "waiting_for_you"` and a `review_url`. Nothing has been saved. Give each item a `key` that stays the same between runs: sending the same proposal again returns the first one, so a repeat run does not ask twice. `to` is `personal` or the id of one of the person's teams, which `get_context` lists.

| Kind | What it does | Fields it needs besides `key` |
|---|---|---|
| `note` | Saves a note only the person can read | `text` |
| `fact` | Adds a fact for a team, or about a page | `to`, `text`, and `page` if it is about a page |
| `rule` | Adds an instruction every assistant in the team follows | `to`, `text` |
| `gap` | Says that something is missing | `to`, `text` |
| `page` | Writes a new page, or changes one | `to`, `title`, `text`, and either `page` to change one or `fields.page_kind` for a new one |
| `promote` | Shares a note with a team, or a team fact more widely | `based_on` (its id), `to` |
| `correct`, `retire` | Changes or ends a fact | `claim_id`, and `text` for a correction |

Data sources, systems and procedures have kinds of their own: see the [technical overview](../technical-overview.md). With `add: true` your fields are added to the record of the same name and nothing there is replaced; a procedure that exists is refused. To rewrite a record, put its key in `page` and send every field.

**Show where it comes from.** If words on a wiki page support the item, put them in `quote`, exactly as written, and the page's id or `ref` in `quote_from`. The server checks that they are there and shows them to the person with a link. It refuses the item if they are not, if they are on the very page or fact you are changing, if nobody has approved that fact yet, or if members who would read the change could not open that page. Quote at least ten characters. For anything outside the wiki, put one line in `evidence`. The person sees it marked as not checked.

## What the person sees

- **In a chat that shows MCP Apps:** a card listing each item, with a button that opens the approval page.
- **In any other chat:** the same list as text, with the link. Claude Code and Codex work this way.
- **In the wiki:** the proposal also waits in their Inbox under "Your assistant is asking".

On the page they read the exact words, change them if they like, leave items out, and approve or decline. Their own notes are then saved. A change for a team, business unit or the firm goes to the approval rules, and most of those wait for a steward.

## Words to put in your skill

Copy this into your `SKILL.md` and change the first line:

```markdown
When you learn something that would help the next person do <this task>, suggest it with `propose`.

- Before you propose, use `search` to check that the wiki does not already say it.
- Put everything from this run in one proposal, and keep it short enough to read. Give each item a short, steady `key`.
- Write each item as one plain sentence that is true without this conversation.
- Point to where a figure lives and who owns it. Never store a figure that keeps changing.
- Say why in `reason`. The person reads it before deciding.
- If a wiki page shows that you are right, copy the exact words into `quote` and give the page in `quote_from`.
- Never include personal details, pay, health, leavers, client names under confidentiality, inside information or passwords.
- Give the person the `review_url` and carry on. Do not say it is saved. Do not open the page or approve it for them.
- If they declined an item, do not propose it again.
```

To learn what became of a proposal, `read` its id on a later run, or call `GET /agent/v1/proposals/{id}`.

## The other calls

Every route takes the same token and gives the same answer as the MCP tool. Change `<address>` to the wiki's address.

| To do this | MCP tool | Plain HTTP |
|---|---|---|
| Get the person's rules and context | `get_context` | `GET /agent/v1/context?task=` |
| Search | `search` | `GET /agent/v1/search?query=` |
| Read a page, fact, note or proposal | `read` | `GET /agent/v1/read?id=&lines=` |
| Find where a figure lives | `find_data` | `GET /agent/v1/find-data?what=` |
| Suggest changes | `propose` | `POST /agent/v1/proposals` |
| Save the person's own note | `remember` | `POST /agent/v1/notes` |
| Tell stewards something is wrong or missing | `flag` | `POST /agent/v1/flags` |
| See what is waiting for the person | `curation_inbox` | `GET /agent/v1/inbox` |
| See what a team's or topic's pages need | `domain_work` | `GET /agent/v1/domain-work?about=` |

```bash
curl -s -H "Authorization: Bearer $ECL_TOKEN" --get --data-urlencode "query=trustee tape" "$ECL_URL/agent/v1/search"
```

An agent that can use MCP should. The HTTP routes are for scripts and frameworks that cannot.

## If something goes wrong

| You see | Why | What to do |
|---|---|---|
| `401` | No token, or it was revoked or has expired | Create a new one under **Connect your assistant** |
| `403` | The person may only view, or has no access | Ask a steward |
| `422` | An item broke a rule: a secret, a sensitive topic, hidden text, a changing figure or a missing field | Read the message, fix that item, send again |
| The link does not open | `ECL_PUBLIC_URL` is not set | Set it and restart the container |
| An item is refused when they approve | The page changed after you proposed, or another item changes the same thing | Read the proposal for the reason, then propose again |
