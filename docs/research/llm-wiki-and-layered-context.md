# Second brains to enterprise context: what we take from the LLM Wiki and layered-memory work

Status: design note for the product owner and engineers. Date: 2026-12-11.
Evidence marking: **[V]** means the source page was fetched and read; **[U]** means unverified (secondary write-up, vendor claim, or background knowledge). Where a figure is anecdotal, we say so.

## 1. The owner's model in one picture

```
enterprise  ⊃  business unit  ⊃  fund / strategy team  ⊃  person (second brain)
└────────────── together: the enterprise context layer ──────────────┘
```

- **Rules roll down.** A mandatory directive from any higher layer always applies. Otherwise the narrowest layer wins, so a team convention beats a business-unit default.
- **Knowledge rolls up, one layer at a time.** A personal note can be proposed to the team, a team item to the business unit, a business-unit item to the firm. The stewards of the *target* layer approve each step. Nothing skips a layer.
- **Every promoted item links back to its origin.** The source stays where it was. The promoted copy carries a pointer to it, so a retracted source can flag its descendants.

Walls (information barriers) and access control are orthogonal to layers. A claim's wall side and ACL are checked whatever layer it sits in.

## 2. The LLM Wiki in brief

Source: the "LLM Wiki" idea file, April 2026 **[V, via a summarising fetch]**: <https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f>.

**Structure.** Three layers: *raw sources* (immutable, the source of truth); the *wiki* (LLM-owned, interlinked markdown: summaries, entity and concept pages); and a *schema* (a CLAUDE.md or AGENTS.md that fixes conventions and workflows, co-evolved by human and LLM).

**Operations.**
- *Ingest*: add a source, and the LLM writes a summary and updates the related pages.
- *Query*: answer from the wiki; good answers can be filed back as pages.
- *Lint*: a periodic health check for contradictions, stale claims, orphans and missing cross-references.

**Navigation.** `index.md` is a catalogue; `log.md` is an append-only record of ingests, queries and lint passes.

**Intent.** Instead of retrieving from raw documents on every query, the LLM compiles knowledge once and keeps it current, so understanding compounds. People abandon wiki maintenance; an LLM does not. The gist is deliberately abstract, and its author's own wiki is a single-user, single-domain collection of roughly 100 articles **[U: secondary write-up, <https://www.implicator.ai/karpathys-llm-wiki-got-16-million-views-the-code-isnt-the-point-2.md>]**.

**Limits for our purposes.** Single user. No provenance tied to claims, no permissions, no freshness policy, and no rule for which source wins in a contradiction. Index files overflow context at about 100 to 400 pages **[U, anecdotal]**. Invented links or misread sources get re-ingested and compound. Stale syntheses stay confidently written.

**Community sources we drew on.**
- A digest of the gist's comment thread: <https://aksel.mataroa.blog/blog/karpathys-llm-wiki-full-analysis-with-comments/> **[U: secondary digest; the thread itself was not fetched]**. It surfaces belief-graph contradiction handling, immutable atomic notes, and "deterministic code for mechanics, LLM for content".
- Provenance and review gates (line-range citations, approve/reject before a page enters the wiki, graded contradictions, runtime-generated indexes): <https://kfchou.github.io/llm-wiki-google-okf/> **[U]**.
- Adapting the pattern to an organisation (source owners, per-audience wikis after an internal-page leak, pinned human overrides that survive a rebuild): <https://www.sanity.io/blog/taking-karpathys-wiki-to-work> **[U]**.
- A benchmark quoted in the thread: compiled wiki alone 0.64, chunked RAG 0.72, wiki plus the source pages it cites 0.79, best pipeline 0.89 **[U: original comment not seen]**. Read it as "a wiki is a good map, a weak sole source of precise facts".
- Vendor rebuttals (no access control, no audit beyond git): <https://atlan.com/know/llm-wiki-vs-rag-knowledge-base/> **[U: vendor positioning]**.

## 3. How each LLM Wiki concept maps onto the lake

| LLM Wiki concept | Lake equivalent | Status |
|---|---|---|
| Raw sources (immutable) | Evidence and uploads; claims are append-only and bitemporal (ADR-001), evidence has its own ACL | Exists |
| Wiki pages | Entity pages rendered on request from claims, never stored or edited (ADR-009). Model output must cite numbered statements or is discarded | Exists |
| Schema / CLAUDE.md | A generated per-layer CLAUDE.md (and AGENTS.md) fragment, widest to narrowest, with a budget of about 1,500 tokens. Conventions and page templates are versioned knowledge items changed by change set | v1 |
| Ingest | Uploads, MCP and agents propose claims with evidence pointers as a change set. They never write pages | Exists (change sets); evidence locators later |
| Query | `resolve_context`, `search`, `read` and the entity-page tools, filtered by ACL and wall before ranking | Exists |
| Filing good answers back | `propose_update` or a promotion change set, or a personal memory. Never an automatic write-back | v1 |
| Lint | Staleness and conflict detection exist. v1 adds basic cross-layer lint: shadowed directives, stale promotions, orphaned unit content. Fuller cross-layer lint is later | Exists / v1 / later |
| `log.md` | The version ledger and event log, written in the same transaction as the data | v1 (one database) |
| `index.md` | L0 briefs per unit, generated from data at read time, plus a generated index of personal memory | v1 |
| Contradiction handling | N-way conflict sets today. Cross-scope reporting is added as lint, without changing precedence | Exists / v1 |
| Human override surviving a rebuild | Pages are rebuilt from claims, so a correction must be an approved claim or a recorded conflict resolution, not a page edit | Exists by design |
| Per-audience wikis after a leak | Wall side and zero-existence-leakage in the page build | Exists |
| Corroboration across contributors | Suggest, never approve, a team candidate when several people hold matching notes | Later |

## 4. Lessons from coding-agent memory hierarchies and memory systems

**Claude Code CLAUDE.md and auto memory [V]** (<https://code.claude.com/docs/en/memory>). Scopes are managed policy, user, project and local. Files are *concatenated* from broad to narrow, so precedence is positional and unenforced; the docs say contradictory instructions may be picked arbitrarily, and recommend managed settings or hooks for anything that must hold. Auto memory uses typed notes (`user`, `feedback`, `project`, `reference`) and a `MEMORY.md` index of which only the first 200 lines or 25KB load at session start.

**AGENTS.md [V partial]** (<https://agents.md>). The nearest file wins; an explicit user prompt overrides all of them. The Codex implementation concatenates root to leaf under a 32 KiB cap **[V]** (<https://developers.openai.com/codex/guides/agents-md>), so the most specific files are the ones silently dropped.

**Letta / MemGPT [V partial]** (<https://arxiv.org/abs/2310.08560>, <https://docs.letta.com/guides/agents/memory-blocks>). Small, labelled, capped core blocks are always loaded; archival and recall tiers are pulled on demand. A read-only block shared across agents works as a mandatory policy. Concurrent writes simply overwrite.

**Mem0 [V partial]** (<https://docs.mem0.ai/core-concepts/memory-types>). Explicit `user_id`, `agent_id` and `run_id` on every record. Extraction is additive, so a correction leaves both facts; bitemporal supersession is the better answer.

**Graphiti / Zep [V partial]** (<https://arxiv.org/abs/2501.13956>). Contradicted facts are invalidated, not deleted. `group_id` partitions graphs, but the reference servers do not enforce access by it.

**LangMem [V partial]** (<https://langchain-ai.github.io/langmem/concepts/conceptual_guide/>). Hierarchical namespaces such as (org, user, app); a background job proposes memories; procedural memory is instructions refined by feedback.

**Context-engineering guidance [V]** (<https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents>). Context is a finite attention budget; keep the smallest high-signal set and fetch the rest just in time.

What follows from this:

1. **Always loaded versus pulled on demand.** Every mature tool keeps a small, capped, curated block always in context and leaves the rest as pointers. We do the same: mandatory directives and short layer rules always load; facts, pages and evidence are pulled.
2. **Size budgets, per layer.** Global caps drop the most specific material first. A budget per layer, with overflow demoted to a pointer, avoids that. Mandatory items are never dropped.
3. **Precedence enforced in code, not in the prompt.** None of the tools above enforce precedence in the model. Our resolver orders directives mandatory-first, then narrowest scope; the policy engine enforces walls and ACLs outside the prompt.
4. **Nobody else does governed promotion.** The nearest equivalents are Letta shared blocks (manual attach), LangMem reflection (a proposal with no approver) and Claude auto memory (the agent writes, a human prunes). Promotion with target-layer stewards and lineage is our own design, and it is the part to test most carefully.
5. **The market vocabulary agrees but skips the hierarchy.** Vendor "context layer" material converges on governed semantics, policy and provenance **[U: vendor claims]**, and says little about an organisational layer axis.

## 5. What we deliberately do not copy

- **A stored, LLM-rewritten wiki as the source of truth.** Pages stay views over claims (ADR-009). The benchmark above, even if only indicative, is why.
- **Automatic write-back of answers.** A good answer becomes a proposal or a personal memory, never a shared page.
- **Automatic promotion.** Corroboration may raise a suggestion; a steward of the target layer still approves.
- **LLM self-review as the only check.** Deterministic checks (secrets, wall side, ACL, evidence present) run first; any model review is advisory.
- **Hand-maintained indexes and logs.** They cause merge conflicts and drift. Ours are generated from data.
- **A schema file as the only governance.** A CLAUDE.md fragment is guidance. Mandatory and wall rules are also enforced in code.
- **Single-writer git as the concurrency model.** The lake uses one database and change sets.

## 6. Design rules for our layers

1. Claims are the unit of truth. Pages, briefs and CLAUDE.md fragments are generated views.
2. Two channels, two rules. Directives: mandatory first, then narrowest wins. Facts: a narrower scope never outranks an approved fact; disagreement becomes a conflict, reported by lint.
3. A lower layer may add to or tighten a mandatory directive but not contradict it. A contradiction is accepted, marked shadowed, and reported to the lower layer's stewards.
4. Promote exactly one layer at a time. The target layer's stewards approve. Personal-profile memories (`user` type) are never promotable. The promoted item records its origin, and a retracted origin flags the copy for review rather than revoking it.
5. Supersede, never delete, above the personal layer.
6. Always-loaded context is small, budgeted per layer and rendered from data. Everything else is pulled.
7. Hard guarantees (walls, ACLs, mandatory rules) are enforced by code. Prompt text is guidance and is receipted.
8. Deterministic by default. A model is never on the write path without review.
9. Organisational layers are owned by the unit, not the author, so nothing breaks when a person leaves.

### v1 versus later (as in the implementation plan)

**v1**
- Team, business-unit and firm scopes, built on organisational units with synthetic unit groups (`unit:<id>`, `unit:<id>:stewards`) so existing ACL checks apply unchanged.
- Roll-down by walking the caller's unit chain, with a generated CLAUDE.md/AGENTS.md fragment at about 1,500 tokens, mandatory directives in full and the rest as a pointer.
- One-step promotion through change sets, approved by target-layer stewards, with origin links and deterministic content checks.
- Personal memories typed to match Claude Code memory (`user`, `feedback`, `project`, `reference`), with description, why and how-to-apply, synced by a CLI.
- Basic cross-layer lint: shadowed directives, stale promotions, orphaned unit content. L0 briefs per unit.

**Later**
- Corroboration-based roll-up suggestions.
- Review windows and re-attestation per claim type.
- Cross-layer lint beyond the basics, including cross-scope fact disagreements across all layers.
- Session capture of confirmed decisions and corrections.
- Hooks generated from mandatory directives.
- An evaluation comparing claims-only, pages-only and pages-with-citations answers, to replace the unverified benchmark with our own numbers.
