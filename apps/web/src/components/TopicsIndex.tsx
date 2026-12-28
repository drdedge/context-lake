import { useMemo, useState } from "react";
import { ChevronRight, Plus, Search } from "lucide-react";
import { ApiError } from "../api/client";
import type { HierarchiesDTO, HierarchyTopicDTO, TopicDTO } from "../types/api";
import { countLabel, flatten, matchedSynonym, matches } from "../utils/hierarchies";
import { topicHref } from "../utils/wikiLinks";
import { Screen } from "./Screen";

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

  const counts = (t: HierarchyTopicDTO) => (
    <span className="ml-auto flex shrink-0 text-right text-xs tabular-nums text-ink-secondary">
      {countLabel(t) ? (
        <>
          <Count n={t.pages} noun="page" />
          <Count n={t.guides ?? 0} noun="guide" />
        </>
      ) : (
        <span className="text-ink-muted">no pages yet</span>
      )}
    </span>
  );

  const renderTopic = (t: HierarchyTopicDTO, depth: number) => {
    const unfolded = openByDefault !== flipped.has(t.id);
    return (
      <li key={t.id} data-testid={`topic-entry-${t.id}`}>
        <div style={{ paddingLeft: depth * 20 }} className="flex min-h-8 items-center gap-1 border-b border-line/[0.06] pr-2 hover:bg-line/[0.04]">
          {t.children.length > 0 ? (
            <button
              type="button"
              aria-expanded={unfolded}
              aria-label={`Topics inside ${t.label}`}
              onClick={() => flip(t.id)}
              className="flex h-6 w-6 shrink-0 items-center justify-center rounded text-ink-muted hover:bg-line/[0.08] hover:text-ink-strong"
            >
              <ChevronRight className={`h-3 w-3 transition-transform ${unfolded ? "rotate-90" : ""}`} aria-hidden="true" />
            </button>
          ) : (
            <span className="w-6 shrink-0" />
          )}
          <a href={topicHref(t.id)} className={`truncate sm:shrink-0 ${depth === 0 ? "name font-semibold" : "name"}`}>
            {t.label}
          </a>
          {t.description && (
            <span title={t.description} className="ml-2 min-w-0 truncate text-ink-secondary max-sm:hidden">
              {t.description}
            </span>
          )}
          {counts(t)}
        </div>
        {unfolded && t.children.length > 0 && <ul>{t.children.map((c) => renderTopic(c, depth + 1))}</ul>}
      </li>
    );
  };

  return (
    <Screen
      testId="topics-index"
      title="Topics"
      count={trees.length > 1 && !found ? undefined : all.length || undefined}
      actions={
        <>
          {all.length > 0 && (
            <div className="relative w-56 sm:w-64">
              <Search className="pointer-events-none absolute left-2 top-[7px] h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Find a topic by name"
                aria-label="Find a topic by name"
                data-testid="topics-search"
                className="field w-full pl-7"
              />
            </div>
          )}
          {mayAdd && (
            <button type="button" data-testid="add-topic-trigger" onClick={() => setAdding((v) => !v)} className="btn btn-secondary">
              <Plus className="h-3.5 w-3.5" aria-hidden="true" /> New topic
            </button>
          )}
        </>
      }
    >
        {adding && mayAdd && onCreateTopic && <NewTopicForm topics={topics} onCreate={onCreateTopic} onDone={() => setAdding(false)} />}

        {hierarchies === "failed" ? (
          <p role="alert" className="text-ink-primary">
            The topics could not be loaded. Reload the page to try again.
          </p>
        ) : !data ? (
          <p className="text-ink-secondary">Loading topics…</p>
        ) : all.length === 0 ? (
          <p className="text-ink-secondary">
            {mayAdd ? "No topics yet. Use “New topic” above to create the first one." : "No topics have been shared with you."}
          </p>
        ) : (
          <>
            {found ? (
              <div data-testid="topics-found">
                <p role="status" className="mb-1 text-xs text-ink-secondary">
                  {found.length === 0 ? "No topic matches." : `${found.length} ${found.length === 1 ? "topic" : "topics"}`}
                </p>
                <ul>
                  {found.map((f) => {
                    const why = matchedSynonym(f.topic, query);
                    return (
                      <li key={f.topic.id} data-testid={`topic-entry-${f.topic.id}`} className="flex min-h-8 items-center gap-3 border-b border-line/[0.06] pr-2">
                        <span className="min-w-0 truncate">
                          <span className="text-ink-secondary">{[f.hierarchyLabel, ...f.path.map((p) => p.label)].join(" › ")} › </span>
                          <a href={topicHref(f.topic.id)} className="name">
                            {f.topic.label}
                          </a>
                        </span>
                        {why && <span className="shrink-0 text-ink-secondary">also called {why}</span>}
                        {counts(f.topic)}
                      </li>
                    );
                  })}
                </ul>
              </div>
            ) : (
              <>
                {trees.length > 1 && (
                  <nav aria-label="Hierarchies" className="-mt-2 mb-2 flex flex-wrap gap-4 border-b">
                    {trees.map((h) => (
                      <button
                        key={h.id}
                        type="button"
                        aria-current={h.id === open?.id ? "true" : undefined}
                        data-testid={`hierarchy-${h.id}`}
                        onClick={() => setChosen(h.id)}
                        className={`-mb-px flex h-8 items-center gap-1.5 border-b-2 font-medium ${
                          h.id === open?.id ? "border-accent text-ink-strong" : "border-transparent text-ink-secondary hover:text-ink-strong"
                        }`}
                      >
                        {h.label}
                        <span className="text-xs font-normal tabular-nums text-ink-secondary">{all.filter((f) => f.hierarchyId === h.id).length}</span>
                      </button>
                    ))}
                  </nav>
                )}
                {open?.description && <p className="mb-2 text-ink-secondary">{open.description}</p>}
                {open && open.topics.length === 0 ? (
                  <p className="text-ink-secondary">Nothing here yet.</p>
                ) : (
                  <>
                    <div aria-hidden="true" className="flex h-8 items-center border-b pr-2 text-xs font-medium text-ink-secondary">
                      <span className="pl-6">Topic</span>
                      <span className="ml-auto w-16 text-right">Pages</span>
                      <span className="w-16 text-right">Guides</span>
                    </div>
                    <ul>{open?.topics.map((t) => renderTopic(t, 0))}</ul>
                  </>
                )}
              </>
            )}
            {data.retired.length > 0 && (
              <section className="mt-8" data-testid="topics-retired">
                <h3 className="text-[13px] font-semibold text-ink-strong">No longer used</h3>
                <p className="text-xs text-ink-secondary">These topics still have pages. Open each page and choose other topics for it.</p>
                <ul className="mt-1 space-y-1">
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
    </Screen>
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
      className="mb-4 flex flex-wrap items-center gap-2 border-b pb-4"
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

function Count({ n, noun }: { n: number; noun: string }) {
  return (
    <span className="w-16">
      {n > 0 && (
        <>
          {n}
          <span className="sr-only"> {n === 1 ? noun : `${noun}s`}</span>
        </>
      )}
    </span>
  );
}
