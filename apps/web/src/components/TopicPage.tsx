import { useEffect, useState } from "react";
import { Archive, ChevronRight } from "lucide-react";
import { ApiError, topicsApi } from "../api/client";
import type { AuthContextState, ClaimDTO, EntityDTO, HierarchiesDTO, TemporalSnapshot, TopicDTO, WikiSectionDTO } from "../types/api";
import { readContents } from "../utils/contents";
import { flatten } from "../utils/hierarchies";
import { humanizeInline } from "../utils/labels";
import { pageHref, topicHref, topicsHref } from "../utils/wikiLinks";
import { ContentsRows } from "./ContentsRows";
import { LinkedText, useLinkIndex } from "./LinkedText";
import { ScreenBar } from "./Screen";
import { NarrowedPages } from "./NarrowedPages";

function claimSentence(c: ClaimDTO, subjectKey: string): string {
  const subject = subjectKey ? `[[${subjectKey}]]` : c.subject_display_name || c.subject_id;
  return `${subject}, ${humanizeInline(c.predicate)}: ${c.object_value}`;
}

interface TopicPageProps {
  slug: string;
  auth: AuthContextState;
  snapshot: TemporalSnapshot;
  topics: TopicDTO[];
  hierarchies: HierarchiesDTO | null;
  dataEpoch: number;
  onArchive?: (topicId: string) => Promise<void>;
}

/** The server titles these groups in its own words; the rest of the app calls the kinds by these. */
const KIND_TITLES: Record<string, string> = { "Legal vehicle": "Fund vehicles", Project: "Projects", Person: "People" };

/** A topic page: its place in the topic tree, the pages filed under it, and the claims about them. */
export function TopicPage({ slug, auth, snapshot, topics, hierarchies, dataEpoch, onArchive }: TopicPageProps) {
  const index = useLinkIndex();
  const listed = (section: WikiSectionDTO) => {
    const { entries, more } = readContents(section, index);
    return entries.length + more;
  };
  const [data, setData] = useState<{ topic: TopicDTO; entities: EntityDTO[]; claims: ClaimDTO[] } | null>(null);
  /** The short contents list; null on an earlier date, or when nothing is filed here yet. */
  const [sections, setSections] = useState<WikiSectionDTO[] | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [narrowed, setNarrowed] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    topicsApi
      .items(auth, slug, { as_of: snapshot.asOf, recorded_as_of: snapshot.recordedAsOf })
      .then((res) => {
        if (cancelled) return;
        setData(res);
        setAsked(slug);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setData(null);
        setError(err instanceof ApiError && err.status === 404 ? "There is no such topic." : "Could not load the topic.");
      });
    return () => {
      cancelled = true;
    };
  }, [slug, auth, snapshot, dataEpoch]);

  useEffect(() => setShowAll(false), [slug]);
  // An old name opens the topic that replaced it
  const renamedTo = data && data.topic.slug !== slug ? data.topic.slug : null;
  const [asked, setAsked] = useState(slug);
  useEffect(() => {
    if (renamedTo && asked === slug) window.location.replace(topicHref(renamedTo));
  }, [renamedTo, asked, slug]);
  const hasContents = data?.topic.slug === slug && (data.entities.length > 0 || topics.some((t) => t.broader_topic_id === data.topic.topic_id));
  useEffect(() => {
    let cancelled = false;
    setSections(null);
    if (snapshot.id !== "latest" || !hasContents) return;
    topicsApi
      .contents(auth, slug)
      .then((res) => !cancelled && setSections(res.sections))
      .catch(() => !cancelled && setSections(null));
    return () => {
      cancelled = true;
    };
  }, [slug, auth, snapshot, dataEpoch, hasContents]);

  if (error) {
    return (
      <div role="alert" className="p-6 text-diag-conflict-soft">
        {error}{" "}
        <a href="#/topics" className="link">
          All topics
        </a>
      </div>
    );
  }
  if (!data) return <div className="p-6 text-ink-muted">Loading topic…</div>;

  const { topic, entities, claims } = data;
  const byId = new Map(topics.map((t) => [t.topic_id, t] as const));
  const place = flatten(hierarchies).find((f) => f.topic.id === topic.slug);
  const broader = topic.broader_topic_id ? byId.get(topic.broader_topic_id) : undefined;
  const above = place ? place.path : broader ? [{ id: broader.slug, label: broader.pref_label }] : [];
  const narrower = topics.filter((t) => t.broader_topic_id === topic.topic_id && t.status !== "archived");
  const related = (topic.related_topic_ids ?? []).map((id) => byId.get(id)).filter((t): t is TopicDTO => Boolean(t));
  const keyById = new Map(entities.map((e) => [e.entity_id, e.canonical_key] as const));

  const topicLink = (t: TopicDTO) => (
    <a key={t.topic_id} href={topicHref(t.slug)} className="link">
      {t.pref_label}
    </a>
  );
  const joined = (list: TopicDTO[]) =>
    list.map((t, i) => (
      <span key={t.topic_id}>
        {i > 0 && ", "}
        {topicLink(t)}
      </span>
    ));

  return (
    <article data-testid="topic-page" data-topic={topic.slug} className="min-w-0 flex-1 overflow-y-auto">
      <div className="sticky top-0 z-10 bg-obsidian-canvas">
        <ScreenBar
          actions={
            onArchive && topic.topic_kind === "emergent_candidate" && topic.status !== "archived" ? (
              <button type="button" onClick={() => void onArchive?.(topic.topic_id).then(() => (window.location.hash = "#/topics"))} className="btn btn-quiet">
                <Archive className="h-3.5 w-3.5" aria-hidden="true" /> Archive topic
              </button>
            ) : undefined
          }
        >
          <nav aria-label="Breadcrumb" className="flex min-w-0 flex-wrap items-center gap-1.5 text-ink-secondary">
            <a href="#/topics" className="hover:text-ink-strong hover:underline">
              Topics
            </a>
            {place && hierarchies?.from_file && place.hierarchyLabel !== "Topics" && (
              <>
                <ChevronRight className="h-3 w-3 text-ink-muted" aria-hidden="true" />
                <a href={topicsHref(place.hierarchyId)} className="hover:text-ink-strong hover:underline">
                  {place.hierarchyLabel}
                </a>
              </>
            )}
            {above.map((t) => (
              <span key={t.id} className="inline-flex items-center gap-1.5">
                <ChevronRight className="h-3 w-3 text-ink-muted" aria-hidden="true" />
                <a href={topicHref(t.id)} className="hover:text-ink-strong hover:underline">
                  {t.label}
                </a>
              </span>
            ))}
          </nav>
        </ScreenBar>
      </div>
      <div className="w-full max-w-4xl px-4 pb-12 pt-5 sm:px-6">
        <h2 className="text-xl font-semibold leading-7 tracking-[-0.01em] text-ink-strong">{topic.pref_label}</h2>
        {topic.status === "archived" && (
          <p role="status" className="notice mt-3">
            This topic is no longer used. Pages still here need filing somewhere else.
          </p>
        )}
        {topic.description && <p className="mt-1 max-w-3xl text-sm leading-[22px] text-ink-primary">{topic.description}</p>}
        <div className="mt-1 space-y-0.5 text-ink-secondary">
          {(topic.alt_labels ?? []).length > 0 && <p>Also called: {topic.alt_labels?.join(", ")}</p>}
          {!sections && narrower.length > 0 && <p>Subtopics: {joined(narrower)}</p>}
          {related.length > 0 && <p>See also: {joined(related)}</p>}
        </div>

        <NarrowedPages auth={auth} hierarchies={hierarchies} slug={topic.slug} dataEpoch={dataEpoch} onNarrow={setNarrowed} />

        {narrowed ? null : sections && !showAll ? (
          sections.map((s) => (
            <section key={s.id} className="mt-6">
              <h3 className="flex h-7 items-center gap-2 border-b text-[13px] font-semibold text-ink-strong">{KIND_TITLES[s.title] ?? s.title} <span className="font-normal tabular-nums text-ink-secondary">{listed(s)}</span></h3>
              <ContentsRows
                section={s}
                renderMore={(n) => (
                  <button type="button" data-testid="topic-show-all" onClick={() => setShowAll(true)} className="link">
                    Show {n} more
                  </button>
                )}
              />
            </section>
          ))
        ) : (
        <section className="mt-6">
          <h3 className="flex h-7 items-center gap-2 border-b text-[13px] font-semibold text-ink-strong">Pages <span className="font-normal tabular-nums text-ink-muted">{entities.length}</span></h3>
          {entities.length === 0 ? (
            <p className="py-2 text-ink-secondary">No pages are filed under this topic yet.</p>
          ) : (
            <ul className="divide-y divide-line/[0.06]">
              {entities.map((e) => (
                <li key={e.entity_id} className="flex min-h-8 flex-wrap items-baseline gap-x-3 py-1.5">
                  <a href={pageHref(e.canonical_key)} className="name">
                    {e.display_name}
                  </a>
                  {e.description && (
                    <span className="text-ink-secondary">
                      <LinkedText text={e.description} selfKey={e.canonical_key} />
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
        )}

        {!narrowed && claims.length > 0 && (
          <section className="mt-6">
            <h3 className="flex h-7 items-center gap-2 border-b text-[13px] font-semibold text-ink-strong">
              What we know
            </h3>
            <ul className="list-disc space-y-1 pl-5 pt-2 text-ink-primary marker:text-ink-muted">
              {claims.slice(0, 40).map((c) => (
                <li key={c.claim_id}>
                  <LinkedText text={claimSentence(c, keyById.get(c.subject_id) ?? c.subject_canonical_key ?? "")} />
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </article>
  );
}
