import { useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Plus } from "lucide-react";
import { ApiError } from "../api/client";
import type { HierarchiesDTO, HierarchyTopicDTO, TopicDTO } from "../types/api";
import { countLabel, flatten, matchedSynonym, matches } from "../utils/hierarchies";
import { topicHref } from "../utils/wikiLinks";

interface TopicsIndexProps {
  /** Null while loading, or "failed". */
  hierarchies: HierarchiesDTO | "failed" | null;
  topics: TopicDTO[];
  /** The hierarchy to open first. */
  initial?: string;
  /** Left out for viewers, who only read. */
  onCreateTopic?: (payload: { slug: string; pref_label: string; broader_topic_id?: string | null }) => Promise<void>;
}

/** Beyond this many topics a hierarchy opens folded, so its top level fits on a screen. */
const OPEN_UP_TO = 40;

/** Browse the firm's hierarchies, or find a topic in any of them by name or synonym. */
export function TopicsIndex({ hierarchies, topics, initial, onCreateTopic }: TopicsIndexProps) {
  const data = hierarchies === "failed" ? null : hierarchies;
  const [chosen, setChosen] = useState(initial ?? "");
  const [query, setQuery] = useState("");
  /** Topics whose folding the reader changed from how the page opened. */
  const [flipped, setFlipped] = useState<ReadonlySet<string>>(new Set());
  const [adding, setAdding] = useState(false);

  const all = useMemo(() => flatten(data), [data]);
  const trees = data?.hierarchies ?? [];
  const open = trees.find((h) => h.id === chosen) ?? trees[0];
  const openByDefault = all.filter((f) => f.hierarchyId === open?.id).length <= OPEN_UP_TO;
  const found = query.trim() ? all.filter((f) => matches(f.topic, query)) : null;
  const mayAdd = Boolean(onCreateTopic && data && !data.from_file);

  const flip = (id: string) =>
    setFlipped((old) => {
      const next = new Set(old);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const about = (t: HierarchyTopicDTO) => (
    <>
      <span className="ml-2 text-xs text-ink-muted">{countLabel(t) || "no pages yet"}</span>
      {t.description && <p className="mt-0.5 text-[13px] text-ink-secondary">{t.description}</p>}
    </>
  );

  const renderTopic = (t: HierarchyTopicDTO, depth: number) => {
    const unfolded = openByDefault !== flipped.has(t.id);
    const Arrow = unfolded ? ChevronDown : ChevronRight;
    return (
      <li key={t.id} data-testid={`topic-entry-${t.id}`}>
        <div style={{ paddingLeft: depth * 24 }} className="flex items-start gap-1 py-2">
          {t.children.length > 0 ? (
            <button
              type="button"
              aria-expanded={unfolded}
              aria-label={`Topics inside ${t.label}`}
              onClick={() => flip(t.id)}
              className="rounded p-1 text-ink-secondary hover:bg-line/[0.08] hover:text-ink-strong"
            >
              <Arrow className="h-4 w-4" aria-hidden="true" />
            </button>
          ) : (
            <span className="w-6 shrink-0" />
          )}
          <div className="min-w-0">
            <a href={topicHref(t.id)} className="text-[15px] font-medium link">
              {t.label}
            </a>
            {about(t)}
          </div>
        </div>
        {unfolded && t.children.length > 0 && <ul>{t.children.map((c) => renderTopic(c, depth + 1))}</ul>}
      </li>
    );
  };

  return (
    <div data-testid="topics-index" className="min-w-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-4xl px-8 py-8">
        <div className="mb-4 flex items-end justify-between gap-4">
          <div>
            <h2 className="text-[26px] font-semibold tracking-tight text-ink-strong">Topics</h2>
            <p className="mt-1 text-sm text-ink-secondary">Browse the wiki by subject.</p>
          </div>
          {mayAdd && (
            <button type="button" data-testid="add-topic-trigger" onClick={() => setAdding((v) => !v)} className="btn btn-secondary">
              <Plus className="h-3 w-3" aria-hidden="true" /> New topic
            </button>
          )}
        </div>
        {adding && mayAdd && onCreateTopic && <NewTopicForm topics={topics} onCreate={onCreateTopic} onDone={() => setAdding(false)} />}

        {hierarchies === "failed" ? (
          <p role="alert" className="text-sm text-ink-primary">
            The topics could not be loaded. Reload the page to try again.
          </p>
        ) : !data ? (
          <p className="text-sm text-ink-muted">Loading topics…</p>
        ) : all.length === 0 ? (
          <p className="text-sm text-ink-muted">
            {mayAdd ? "No topics yet. Use “New topic” above to create the first one." : "No topics have been shared with you."}
          </p>
        ) : (
          <>
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Find a topic by name"
              aria-label="Find a topic by name"
              data-testid="topics-search"
              className="field mb-4 w-full max-w-sm"
            />
            {found ? (
              <div data-testid="topics-found">
                <p role="status" className="mb-1 text-[13px] text-ink-secondary">
                  {found.length === 0 ? "No topic matches." : `${found.length} ${found.length === 1 ? "topic" : "topics"}`}
                </p>
                <ul className="divide-y divide-line/[0.06]">
                  {found.map((f) => {
                    const why = matchedSynonym(f.topic, query);
                    return (
                      <li key={f.topic.id} data-testid={`topic-entry-${f.topic.id}`} className="py-2">
                        <p className="text-xs text-ink-muted">{[f.hierarchyLabel, ...f.path.map((p) => p.label)].join(" › ")}</p>
                        <a href={topicHref(f.topic.id)} className="text-[15px] font-medium link">
                          {f.topic.label}
                        </a>
                        {why && <span className="ml-2 text-[13px] text-ink-secondary">also called {why}</span>}
                        {about(f.topic)}
                      </li>
                    );
                  })}
                </ul>
              </div>
            ) : (
              <>
                {trees.length > 1 && (
                  <nav aria-label="Hierarchies" className="mb-3 flex flex-wrap gap-1 border-b border-line/[0.12]">
                    {trees.map((h) => (
                      <button
                        key={h.id}
                        type="button"
                        aria-current={h.id === open?.id ? "true" : undefined}
                        data-testid={`hierarchy-${h.id}`}
                        onClick={() => setChosen(h.id)}
                        className={`-mb-px border-b-2 px-3 py-2 text-[13px] font-medium ${
                          h.id === open?.id ? "border-accent text-ink-strong" : "border-transparent text-ink-secondary hover:text-ink-strong"
                        }`}
                      >
                        {h.label}
                      </button>
                    ))}
                  </nav>
                )}
                {open?.description && <p className="mb-2 text-[13px] text-ink-secondary">{open.description}</p>}
                {open && open.topics.length === 0 ? (
                  <p className="text-sm text-ink-muted">Nothing here yet.</p>
                ) : (
                  <ul className="divide-y divide-line/[0.06]">{open?.topics.map((t) => renderTopic(t, 0))}</ul>
                )}
              </>
            )}
            {data.retired.length > 0 && (
              <section className="mt-8" data-testid="topics-retired">
                <h3 className="text-lg font-semibold text-ink-strong">No longer used</h3>
                <p className="mt-1 text-[13px] text-ink-secondary">These topics still have pages. Open each page and choose other topics for it.</p>
                <ul className="mt-2 space-y-1 text-sm">
                  {data.retired.map((t) => (
                    <li key={t.id}>
                      <a href={topicHref(t.id)} className="link">
                        {t.label}
                      </a>
                      <span className="ml-2 text-xs text-ink-muted">{countLabel(t)}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  );
}

interface NewTopicFormProps {
  topics: TopicDTO[];
  onCreate: NonNullable<TopicsIndexProps["onCreateTopic"]>;
  onDone: () => void;
}

/** Only for lakes whose organisation file leaves topics to the app. */
function NewTopicForm({ topics, onCreate, onDone }: NewTopicFormProps) {
  const [label, setLabel] = useState("");
  const [parentId, setParentId] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = label.trim();
    const slug = trimmed.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    if (!slug) return;
    try {
      await onCreate({ slug, pref_label: trimmed, broader_topic_id: parentId || null });
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create the topic");
    }
  };

  return (
    <form
      onSubmit={(e) => void submit(e)}
      data-testid="add-topic-form"
      className="mb-4 flex flex-wrap items-center gap-2 rounded-md border border-line/[0.08] bg-obsidian-surface p-3"
    >
      <input
        value={label}
        onChange={(e) => setLabel(e.target.value)}
        placeholder="Topic label"
        aria-label="New topic label"
        data-testid="add-topic-input"
        className="field min-w-0 flex-1"
      />
      <select value={parentId} onChange={(e) => setParentId(e.target.value)} aria-label="Parent topic" className="field">
        <option value="">No parent</option>
        {topics
          .filter((t) => t.status !== "archived" && t.status !== "merged")
          .map((t) => (
            <option key={t.topic_id} value={t.topic_id}>
              {t.pref_label}
            </option>
          ))}
      </select>
      <button type="submit" disabled={!label.trim()} data-testid="add-topic-submit" className="btn btn-primary">
        Create
      </button>
      {error && (
        <span role="alert" className="w-full text-xs text-diag-conflict-soft">
          {error}
        </span>
      )}
    </form>
  );
}
