# Your firm's hierarchies

You decide how the wiki is organised. List your topics in the organisation file, along with any other way your firm
likes to browse, such as regions, processes or products. The lake reads the file when it starts, and everyone can then
browse, search and file pages by what is in it.

## Write them

Add a `hierarchies:` section to the organisation file (the one `ECL_ORG_CONFIG` names). Each hierarchy is a tree:

```yaml
hierarchies:
  topics:
    label: Topics
    nodes:
      - id: credit
        label: Credit
        synonyms: [lending]
        children:
          - {id: covenants, label: Covenants, synonyms: [maintenance tests]}
  regions:
    label: Regions
    nodes:
      - {id: europe, label: Europe, synonyms: [EMEA]}
```

Two complete examples: [an investment firm](../../config/org.example.yaml) and
[a manufacturer](../../config/org.manufacturer.example.yaml).

| Setting | What it does |
|---|---|
| `id` | The permanent name, in lower case with hyphens. Unique across every hierarchy. Pages and links point at it, so keep it when the label changes |
| `label` | What people see |
| `description` | One line shown under the label |
| `synonyms` | Other words people use. A search for one finds the topic |
| `related` | Ids to show under "See also", from any hierarchy |
| `children` | Topics inside this one, up to ten levels deep. Two or three are easiest to browse |
| `former_ids` | Ids this topic used to have |
| `status: retired` | No longer used |
| `replaced_by` | With `retired`: the topic that takes over its pages |

**Warning: everyone in the firm can read every topic name, description and synonym, on both sides of the information
barrier.** A topic named after a private-side deal would tell the public side that the deal exists, even with no page they
can open. Use general names, such as Restructuring, and keep project and client names on the pages themselves, where access
rules apply. This covers retired topics and former ids too. A topic cannot be marked private-side.

## Check them

```bash
python -m context_api.hierarchies check org.yaml          # the file on its own
python -m context_api.hierarchies check org.yaml --lake   # and what it would change
```

The first command lists every mistake at once. The second also compares the file with the lake that `CONTEXT_LAKE_DB`
names (SQLite only). It works on a copy, so it is safe while the lake runs. In the container:
`docker exec <container> python -m context_api.hierarchies check /app/data/org.yaml --lake`.

## Change them later

Edit the file, check it and restart the container.

| To | Do this | What happens |
|---|---|---|
| Rename a topic | Change `label`, keep `id` | Pages, links and access stay |
| Move a topic | Move its lines under another parent | Pages stay. Someone who was given access to a topic can read what is now inside it, and no longer what moved out |
| Change an id | Use the new `id` and add the old one to `former_ids` | Pages, links and access follow. If the new `id` was already a topic, or takes over more than one, access people were given to the old one ends, and the log says so |
| Merge a topic into another | Set `status: retired` and `replaced_by: <id>` on the old one | Pages are found under the new topic. People who were given access to the old one do not gain access to the new one |
| Stop using a topic | Set `status: retired` | It leaves the lists. Stewards see which pages need a new topic. Access given through it ends for good, so bringing the topic back does not restore it |
| Delete a topic | Remove its lines | Allowed only if nothing is filed under it and nobody was given access to it |

If a topic that is in use is missing from the file, the lake does not start. The log names the topic and says what to
add. This stops a slip in an editor from hiding pages.

If you already made topics in the app, a topic in the file with the same id takes the existing one over, with its pages.
Any others appear under "Other topics", for people who can read something in them. The person who made one sees it before that, and so does any steward on their side of the information barrier, so a team steward can file the first page there. Once the file has hierarchies, topics are edited only there. Remove the whole
section and they can be edited in the app again.

## File pages

Choose **Edit topics** on a page, or pick topics when you make a new page. An assistant can propose the same. A page can
sit in as many topics as you like, up to 30, in any of the hierarchies.

Stewards approve it like any other edit. Filing a page or guide that the whole firm can read needs a firm steward, even if a team
looks after it, because people outside the firm can be given access to a topic.

## Find pages

- **Topics** shows each hierarchy as a tree. Its search box covers all of them, synonyms included.
- On a topic, **Narrow by** combines it with another hierarchy, such as covenants in Europe.
- The search box counts topics as well: "covenants europe" puts pages about covenants that are filed under Europe first.
- Assistants use `search(query, topics=["covenants", "europe"])` and `read_wiki_structure(topics=[...])`. Topics from the
  same hierarchy widen the search, and topics from different ones narrow it. A topic includes everything inside it.

## Keep a glossary

A hierarchy can also hold the words your firm uses in its own way. Put what the word means in `description` and its other
names in `synonyms`:

```yaml
  terms:
    label: Terms
    nodes:
      - {id: soft-close, label: Soft close, description: "The first cut of month-end numbers, before the administrator signs off", synonyms: [Flash numbers]}
```

When someone asks their assistant about flash numbers, the search tells the assistant what they are and that you call it
the soft close. No page is needed. `read("glossary")` gives an assistant every topic and term, with other names, and the
pages that explain an idea. Write the meaning with the words your pages use, because assistants search again with them.
The warning above applies here too: everyone in the firm can read these terms.

## Kinds of page

The optional `page_kinds:` section changes the kinds offered under **New page**: `hide` lists built-in ones you do not
need, and `add` lists your own, each with an `id`, a `label` and the built-in kind it sits `under`.
