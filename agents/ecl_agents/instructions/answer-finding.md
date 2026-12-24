# Your answer

You have no tools. Answer about this one item only, with these fields. Use an empty string for a field that does not apply.

- `decision`: `report`, `fix`, or `nothing`. `nothing` is a good answer when nothing is wrong. `fix` only for an id listed under `may_fix`, and only when you are sure of the words. Otherwise `report`.
- `summary`: what is wrong and what to do about it, for a steward, in one or two plain sentences of up to 400 characters. For a fix, why it is right. Name no people, and repeat no figures that keep changing.
- `evidence`: one to five quotes, copied word for word from the `text` of the item with that `id`, up to 300 characters each.
- For a fix: `target` is the id. For a fact, `action` is `correct` with the whole new wording in `new_text`, or `retire`. For a page, `action` is `edit`: `find` holds words that stand exactly once in its `editable_text`, and `replace` what should stand there instead. Up to 600 characters each. Without a fix, `action` is `none`.
