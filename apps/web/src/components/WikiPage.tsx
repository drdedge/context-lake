import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AlertTriangle, ArrowDownLeft, ArrowUpRight, ChevronRight, History, Lock, Network, Pencil, Eye, Tags } from "lucide-react";
import { api, ApiError, wikiApi } from "../api/client";
import type {
  AuthContextState,
  BacklinkDTO,
  EntityDetailDTO,
  HierarchiesDTO,
  PrincipalMeDTO,
  TemporalSnapshot,
  WatchlistResponseDTO,
  WikiCitationDTO,
  WikiPageDTO,
  WikiSectionDTO,
} from "../types/api";
import { readContents } from "../utils/contents";
import { datedRows, relatedRows } from "../utils/related";
import { factRows, type FactValue } from "../utils/facts";
import { TONE_CLASS, formatAmount, formatDay, humanizeInline, statusLabel, statusTone, typeLabel, withAcronyms } from "../utils/labels";
import { canSuggest, isStewardOf, isViewer } from "../utils/access";
import { sectionIdForType, sectionTitle } from "../utils/pageTree";
import { formatWallSideLabel } from "../utils/platform";
import { pageHref, topicHref } from "../utils/wikiLinks";
import type { DrawerTab } from "./InspectorDrawer";
import { ContentsRows } from "./ContentsRows";
import { FilingDialog } from "./FilingDialog";
import { PageEditDialog } from "./PageEditDialog";
import { LinkedText, sourceLabel, useLinkIndex } from "./LinkedText";
import { ScreenBar } from "./Screen";

interface WikiPageProps {
  entityKey: string;
  auth: AuthContextState;
  me: PrincipalMeDTO | null;
  snapshot: TemporalSnapshot;
  dataEpoch: number;
  typeParents: ReadonlyMap<string, string | null>;
  hierarchies: HierarchiesDTO | null;
  /** Something about the page was sent or saved. */
  onChanged: () => void;
  /** The edit and history panel is open beside the page, so the contents list steps aside. */
  drawerOpen: boolean;
  onManage: (key: string, tab: DrawerTab) => void;
  onShowInGraph: (entityId: string) => void;
}

interface BacklinkGroup {
  key: string;
  title: string;
  entityType: string;
  predicates: string[];
}

/** One line per linking page, however many claims point here. */
export function groupBacklinks(backlinks: BacklinkDTO[]): BacklinkGroup[] {
  const groups = new Map<string, BacklinkGroup>();
  for (const b of backlinks) {
    const key = b.canonical_key || b.entity_id;
    const g = groups.get(key) ?? {
      key,
      title: b.display_name,
      entityType: b.entity_type,
      predicates: [],
    };
    if (b.predicate && !g.predicates.includes(b.predicate)) g.predicates.push(b.predicate);
    groups.set(key, g);
  }
  return [...groups.values()];
}

/** Section headings in plain words, by kind; anything else keeps the template's own title. */
const SECTION_TITLES: Record<string, string> = {
  related: "Related pages",
  directives: "Rules for assistants",
};

/** Recent changes shown before "Show more". */
const CHANGES_SHOWN = 5;

/** The diagram is the Graph button, and disagreements are the banner at the top of the page. */
const HIDDEN_KINDS = new Set(["diagram", "conflicts"]);

function StatusTag({ status }: { status: string | null }) {
  const tone = statusTone(status);
  if (tone === "ok" || tone === "plain") return null;
  return <span className={TONE_CLASS[tone]}>{statusLabel(status)}</span>;
}

function Cites({ cites, citations }: { cites: number[]; citations: Map<number, WikiCitationDTO> }) {
  if (cites.length === 0) return null;
  return <LinkedText text={cites.map((n) => `[${n}]`).join("")} citations={citations} autoLink={false} />;
}

/** A star that adds the page to your watchlist. Hidden where personal notes are switched off. */
function WatchButton({ entityId, auth }: { entityId: string; auth: AuthContextState }) {
  const [list, setList] = useState<WatchlistResponseDTO | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let cancelled = false;
    setList(null);
    api
      .getWatchlist(auth)
      .then((w) => !cancelled && setList(w))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [auth]);
  if (!list || list.memory_enabled === false) return null;

  const watching = list.entity_ids.includes(entityId);
  const toggle = async () => {
    setBusy(true);
    try {
      setList(
        await api.updateWatchlist(auth, {
          entity_ids: watching ? list.entity_ids.filter((id) => id !== entityId) : [...list.entity_ids, entityId],
          topic_ids: list.topic_ids,
          source_ids: list.source_ids,
        }),
      );
    } catch {
      // The star keeps its old state, which is the truth on the server
    } finally {
      setBusy(false);
    }
  };
  return (
    <button
      type="button"
      data-testid="page-watch"
      aria-pressed={watching}
      disabled={busy}
      onClick={() => void toggle()}
      title={watching ? "Stop watching this page" : "Get an alert in My notes when this page changes"}
      className="btn btn-quiet px-2"
    >
      <Eye className={`h-3.5 w-3.5 ${watching ? "text-accent" : ""}`} aria-hidden="true" />
      <span className="max-sm:sr-only">{watching ? "Watching" : "Watch"}</span>
    </button>
  );
}

function Property({ name, hint, testId, children }: { name: string; hint?: string; testId?: string; children: ReactNode }) {
  return (
    <>
      <dt title={hint} className="text-ink-secondary">
        {name}
      </dt>
      <dd data-testid={testId} title={hint} className="min-w-0 text-ink-primary">
        {children}
      </dd>
    </>
  );
}

function SectionTitle({ count, children }: { count?: number; children: ReactNode }) {
  return (
    <h3 className="flex h-7 items-center gap-2 border-b text-[13px] font-semibold text-ink-strong">
      {children}
      {Boolean(count) && <span className="font-normal tabular-nums text-ink-muted">{count}</span>}
    </h3>
  );
}

/**
 * A wiki page for one entry (entity, org unit): where it sits, what is known in a facts table, related
 * pages, and "Linked from". Editing, history and the graph are one click away in the page header.
 */
export function WikiPage({
  entityKey,
  auth,
  me,
  snapshot,
  dataEpoch,
  typeParents,
  hierarchies,
  onChanged,
  drawerOpen,
  onManage,
  onShowInGraph,
}: WikiPageProps) {
  const [page, setPage] = useState<WikiPageDTO | null>(null);
  const [detail, setDetail] = useState<EntityDetailDTO | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [publicOnly, setPublicOnly] = useState(false);
  const [filing, setFiling] = useState(false);
  const [editing, setEditing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [allChanges, setAllChanges] = useState(false);
  const index = useLinkIndex();
  const changed = (text: string | null) => {
    setNotice(text);
    onChanged();
  };
  const scrollRef = useRef<HTMLElement>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    const when = { as_of: snapshot.asOf, recorded_as_of: snapshot.recordedAsOf };
    const pageP = wikiApi
      .page(auth, entityKey, { side: publicOnly ? "public_side" : undefined, ...when })
      .catch(() => null);
    Promise.all([api.getEntityDetail(auth, entityKey, when), pageP])
      .then(([d, p]) => {
        if (cancelled) return;
        setDetail(d);
        setPage(p);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setDetail(null);
        setPage(null);
        setError(
          err instanceof ApiError && err.status === 404
            ? "There is no page here, or you do not have access to it."
            : err instanceof Error
              ? err.message
              : "Could not load the page",
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [entityKey, auth, snapshot, dataEpoch, publicOnly]);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: 0 });
    setNotice(null);
    setEditing(false);
    setFiling(false);
    setAllChanges(false);
  }, [entityKey]);

  const byN = useMemo(() => new Map((page?.citations ?? []).map((c) => [c.n, c] as const)), [page]);
  const backlinks = useMemo(() => groupBacklinks(detail?.backlinks ?? []), [detail]);

  if (loading && !detail) {
    return (
      <div data-testid="wiki-page-loading" className="min-w-0 flex-1">
        <ScreenBar>
          <a href="#/" className="text-ink-secondary hover:text-ink-strong hover:underline">
            Home
          </a>
        </ScreenBar>
        <p className="px-4 pt-5 text-ink-muted sm:px-6">Loading…</p>
      </div>
    );
  }
  if (error || !detail) {
    return (
      <div data-testid="wiki-page-error" role="alert" className="p-6 text-ink-primary">
        {error ?? "Page not found"}
        <div className="mt-2">
          <a href="#/" className="link">
            Back to all pages
          </a>
        </div>
      </div>
    );
  }

  const entity = detail.entity;
  const selfKey = entity.canonical_key;
  const mayFile = canSuggest(me, entity.read_acl_groups) && snapshot.id === "latest" && Boolean(hierarchies?.hierarchies.some((h) => h.topics.length > 0));
  // The built-in overview is the description followed by the facts already listed below it; show it only
  // when someone (or an approved model) has written a real one.
  const written = page && page.narrator !== "deterministic" && page.narrator !== "none";
  const overview = (written && page.sections.find((s) => s.kind === "overview")?.text) || (entity.description === `${typeLabel(entity.entity_type)}: ${entity.display_name}` ? "" : entity.description);
  const sections = (page?.sections ?? []).filter(
    (s) => s.kind !== "overview" && !HIDDEN_KINDS.has(s.kind) && (s.text || s.statements.length > 0),
  );
  const titleOf = (s: WikiSectionDTO) => SECTION_TITLES[s.kind] ?? s.title;
  const disagreements = detail.conflicts.filter((c) => c.status === "open");
  const updated = (page?.citations ?? []).reduce((latest, c) => (c.recorded_at && c.recorded_at > latest ? c.recorded_at : latest), "");
  const member = me !== null && !isViewer(me);
  const seesPrivate = Boolean(me && me.wall_side !== "public_side");
  const related = relatedRows(sections.find((s) => s.kind === "related")?.statements ?? [], selfKey, index);
  const alreadyListed = new Set(related?.map((r) => r.target.key));
  const kindOf = (key: string) => detail.backlinks.find((b) => b.canonical_key === key)?.entity_type;
  const otherLinks = backlinks.filter((b) => !alreadyListed.has(b.key));
  const listed = (s: WikiSectionDTO) => {
    const { entries, more } = readContents(s, index);
    return entries.length + more;
  };
  const contents = [
    ...sections.map((s) => ({ id: `section-${s.id}`, title: titleOf(s), count: s.kind === "facts" ? (factRows(s.statements)?.length ?? s.statements.length) : s.kind === "contents" ? listed(s) : s.statements.length })),
    { id: "section-backlinks", title: "Linked from", count: otherLinks.length },
  ];
  // A procedure or data source is edited as a whole; other pages are edited fact by fact when they have any
  const fromFile = Boolean(entity.attributes?.unit_id);
  const editsPage = snapshot.id === "latest" && !fromFile && (Boolean(entity.attributes?.record) || detail.facts.length === 0);
  const readers = (entity.read_acl_groups ?? []).map((g) =>
    g === "firm-all" ? "everyone in the firm" : g.startsWith("unit:") && index.byKey.has(g) ? `[[${g}]]` : null,
  );
  const jumpTo = (id: string) => document.getElementById(id)?.scrollIntoView({ block: "start", behavior: "smooth" });

  const factById = new Map(detail.facts.map((f) => [f.claim_id, f] as const));
  /** Numbers get separators and their unit; the claim behind the value says whether it is a number. */
  const amountOf = (v: FactValue) => {
    const claim = factById.get(byN.get(v.cites[0])?.claim_id ?? "");
    return claim?.facets?.numeric_value != null ? formatAmount(v.text, claim.facets.unit) : v.text;
  };

  const renderStatements = (sec: WikiSectionDTO) => {
    if (sec.kind === "related" && related) {
      return (
        <ul>
          {related.map((r, i) => {
            const Arrow = r.direction === "in" ? ArrowDownLeft : ArrowUpRight;
            const kind = kindOf(r.target.key);
            return (
              <li key={i} className="flex min-h-8 flex-wrap items-baseline gap-x-3 border-b border-line/[0.06] py-1.5 last:border-b-0">
                <span>
                  <a href={r.target.kind === "topic" ? topicHref(r.target.key) : pageHref(r.target.key)} className="name">
                    {r.target.title}
                  </a>
                  <Cites cites={r.statement.cites} citations={byN} />
                </span>
                <span title={r.direction === "in" ? "That page says this about this one" : "This page says this about that one"} className="inline-flex items-center gap-1 text-ink-secondary">
                  <Arrow className="h-3 w-3 shrink-0 text-ink-muted" aria-hidden="true" />
                  {withAcronyms(r.relation)}
                </span>
                <StatusTag status={r.statement.status} />
                {kind && <span className="ml-auto text-xs text-ink-secondary">{typeLabel(kind)}</span>}
              </li>
            );
          })}
        </ul>
      );
    }
    const dated = sec.kind === "recent_changes" ? datedRows(sec.statements) : null;
    if (dated) {
      return (
        <ul>
          {(allChanges ? dated : dated.slice(0, CHANGES_SHOWN)).map((r, i) => (
            <li key={i} className="flex min-h-8 items-baseline gap-4 border-b border-line/[0.06] py-1.5 last:border-b-0">
              <time dateTime={r.day} className="w-24 shrink-0 tabular-nums text-ink-secondary">
                {formatDay(r.day)}
              </time>
              <span className="min-w-0">
                <LinkedText text={withAcronyms(r.text)} selfKey={selfKey} citations={byN} />
                <Cites cites={r.statement.cites} citations={byN} /> <StatusTag status={r.statement.status} />
              </span>
            </li>
          ))}
          {!allChanges && dated.length > CHANGES_SHOWN && (
            <li>
              <button type="button" onClick={() => setAllChanges(true)} className="btn btn-quiet btn-sm -ml-2 mt-1">
                Show {dated.length - CHANGES_SHOWN} more
              </button>
            </li>
          )}
        </ul>
      );
    }
    const rows = sec.kind === "facts" ? factRows(sec.statements) : null;
    if (rows) {
      return (
        <table className="w-full table-fixed border-collapse">
          <tbody>
            {rows.map((row) => (
              <tr key={row.label} className="border-b border-line/[0.06] align-top last:border-b-0">
                <th scope="row" className="w-28 py-1.5 pl-0 sm:w-44 pr-4 text-left font-normal text-ink-secondary">
                  {withAcronyms(row.label)}
                </th>
                <td className="py-1.5 text-ink-strong">
                  <ul className="space-y-0.5">
                    {row.values.map((v, i) => (
                      <li key={i} className="flex flex-wrap items-baseline gap-x-3">
                        <span>
                          <LinkedText text={amountOf(v)} selfKey={selfKey} citations={byN} />
                          <Cites cites={v.cites} citations={byN} />
                        </span>
                        {v.detail && <span className="text-xs text-ink-muted">{v.detail}</span>}
                        {/* Where sources disagree, say which value stands */}
                        {v.status === "approved_fact" && row.values.some((x) => x.status === "disputed") ? (
                          <span className="tag tag-ok">Approved</span>
                        ) : (
                          <StatusTag status={v.status} />
                        )}
                      </li>
                    ))}
                  </ul>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      );
    }
    const numbered = sec.kind === "steps";
    const List = numbered ? "ol" : "ul";
    return (
      <List className={`${numbered ? "list-decimal" : "list-disc"} space-y-1 pl-5 pt-2 text-ink-primary marker:text-ink-muted`}>
        {sec.statements.map((st, i) => (
          <li key={i}>
            <LinkedText text={withAcronyms(numbered ? st.text.replace(/^\d+\. /, "") : st.text)} selfKey={selfKey} citations={byN} />
            <Cites cites={st.cites} citations={byN} /> <StatusTag status={st.status} />
          </li>
        ))}
      </List>
    );
  };

  const properties = (
    <dl className={`grid grid-cols-[88px_minmax(0,1fr)] items-baseline gap-x-3 gap-y-1.5 ${drawerOpen ? "lg:grid-cols-[88px_minmax(0,1fr)_72px_minmax(0,1.2fr)]" : "sm:max-xl:grid-cols-[88px_minmax(0,1fr)_88px_minmax(0,1fr)]"}`}>
      <Property name="Kind">{typeLabel(entity.entity_type)}</Property>
      <Property name="Side">
        <span className={entity.wall_side === "private_side" ? "tag tag-warn" : undefined}>
          {entity.wall_side === "private_side" && <Lock className="h-3 w-3" aria-hidden="true" />}
          {formatWallSideLabel(entity.wall_side)}
        </span>
      </Property>
      {readers.length > 0 && readers.every(Boolean) && (
        <Property name="Read by" testId="page-readers">
          <LinkedText text={readers.join(", ")} autoLink={false} selfKey={selfKey} />
        </Property>
      )}
      {updated && <Property name="Latest fact" hint="When the newest fact on this page was recorded">{formatDay(updated)}</Property>}
      <Property name="Id" hint="Quote this and your assistant opens this exact page">
        <code data-testid="page-key" className="select-all break-words font-mono text-xs">
          {selfKey}
        </code>
      </Property>
    </dl>
  );

  return (
    <article ref={scrollRef} data-testid="wiki-page" data-page-key={selfKey} className="min-w-0 flex-1 overflow-y-auto">
      <div className="sticky top-0 z-10 bg-obsidian-canvas">
        <ScreenBar
          actions={
            <div role="group" aria-label="Page actions" className="-mr-2 flex flex-wrap items-center gap-0.5">
              {canSuggest(me, entity.read_acl_groups) && (
                <button type="button" data-testid="page-manage" onClick={() => (editsPage ? setEditing(true) : onManage(selfKey, "facts"))} className="btn btn-quiet px-2">
                  <Pencil className="h-3.5 w-3.5" aria-hidden="true" /> <span className="max-sm:sr-only">Edit</span>
                </button>
              )}
              {member && (
                <button type="button" data-testid="page-history" onClick={() => onManage(selfKey, "history")} className="btn btn-quiet px-2">
                  <History className="h-3.5 w-3.5" aria-hidden="true" /> <span className="max-sm:sr-only">History</span>
                </button>
              )}
              <button type="button" data-testid="page-graph" onClick={() => onShowInGraph(entity.entity_id)} className="btn btn-quiet px-2">
                <Network className="h-3.5 w-3.5" aria-hidden="true" /> <span className="max-sm:sr-only">Graph</span>
              </button>
              {member && <WatchButton entityId={entity.entity_id} auth={auth} />}
            </div>
          }
        >
          <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1.5 text-ink-secondary">
            <a href="#/" className="hover:text-ink-strong hover:underline">
              Home
            </a>
            <ChevronRight className="h-3 w-3 shrink-0 text-ink-muted" aria-hidden="true" />
            <span className="truncate">{sectionTitle(sectionIdForType(entity.entity_type, typeParents))}</span>
          </nav>
        </ScreenBar>
      </div>

      <div className={`grid w-full max-w-screen-2xl px-4 pb-12 pt-5 sm:px-6 ${drawerOpen ? "" : "xl:grid-cols-[minmax(0,1fr)_256px] xl:gap-x-10"}`}>
        <header className="min-w-0">
          {notice && (
            <div role="status" data-testid="page-notice" className="notice notice-ok mb-4">
              {notice}
            </div>
          )}
          <h2 data-testid="wiki-title" className="text-xl font-semibold leading-7 tracking-[-0.01em] text-ink-strong">
            {entity.display_name}
          </h2>
          {overview && (
            <p className="mt-1 max-w-3xl text-sm leading-[22px] text-ink-primary">
              <LinkedText text={overview} selfKey={selfKey} citations={byN} />
            </p>
          )}
        </header>

        <aside aria-label="About this page" className={`mt-4 border-y py-3 ${drawerOpen ? "" : "xl:row-span-2 xl:mt-0 xl:border-y-0 xl:border-l xl:py-0 xl:pl-6"}`}>
          <div className={drawerOpen ? "" : "xl:sticky xl:top-[68px]"}>
            {properties}
            {(detail.topics.length > 0 || mayFile) && (
              <div className={`mt-3 flex items-baseline gap-3 ${drawerOpen ? "" : "xl:mt-4 xl:block xl:border-t xl:pt-3"}`}>
                <h3 className={`w-[88px] shrink-0 text-ink-secondary ${drawerOpen ? "" : "xl:mb-1.5 xl:w-auto xl:text-xs xl:font-medium"}`}>Topics</h3>
                <nav aria-label="Topics" className="flex min-w-0 flex-wrap items-center gap-1">
                  {detail.topics.map((t) => (
                    <a key={t.topic_id} href={topicHref(t.slug)} data-testid={`page-topic-${t.slug}`} className="chip">
                      {t.pref_label}
                    </a>
                  ))}
                  {mayFile && (
                    <button type="button" data-testid="page-edit-topics" onClick={() => setFiling(true)} className={`btn btn-quiet btn-sm px-1.5 ${drawerOpen ? "" : "xl:-ml-1.5"}`}>
                      <Tags className="h-3 w-3" aria-hidden="true" />
                      {detail.topics.length > 0 ? "Edit topics" : "Add topics"}
                    </button>
                  )}
                </nav>
              </div>
            )}
            {seesPrivate && (
              <label className={`mt-3 flex items-start gap-2 text-xs text-ink-secondary ${drawerOpen ? "" : "xl:mt-4 xl:border-t xl:pt-3"}`}>
                <input type="checkbox" checked={publicOnly} onChange={(e) => setPublicOnly(e.target.checked)} data-testid="page-public-only" className="mt-0.5" />
                Show only what public-side colleagues see
              </label>
            )}
            {!drawerOpen && (
              <nav aria-label="On this page" className="mt-4 hidden border-t pt-3 xl:block">
                <h3 className="mb-1 text-xs font-medium text-ink-secondary">On this page</h3>
                <ul>
                  {contents.map((c) => (
                    <li key={c.id}>
                      <button type="button" onClick={() => jumpTo(c.id)} className="flex min-h-6 w-full items-center gap-2 text-left text-ink-secondary hover:text-ink-strong">
                        <span className="min-w-0 flex-1 truncate">{c.title}</span>
                        {c.count > 0 && <span className="text-xs tabular-nums text-ink-muted">{c.count}</span>}
                      </button>
                    </li>
                  ))}
                </ul>
              </nav>
            )}
          </div>
        </aside>

        <div className="min-w-0 pt-5">
          {disagreements.length > 0 && (
            <div
              data-testid="page-disagreement"
              className="notice notice-bad mb-5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-1 pr-1"
            >
              <span className="flex min-h-7 items-center gap-2">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                Sources disagree about: {disagreements.map((c) => humanizeInline(c.predicate)).join(", ")}
              </span>
              {member && (
                <button type="button" onClick={() => onManage(selfKey, "facts")} className="btn btn-secondary">
                  Compare sources
                </button>
              )}
            </div>
          )}

          <div className="space-y-6">
            {sections.map((sec) => (
              <section key={sec.id} id={`section-${sec.id}`} data-testid={`wiki-section-${sec.id}`} className="scroll-mt-16">
                <SectionTitle count={contents.find((c) => c.id === `section-${sec.id}`)?.count}>{titleOf(sec)}</SectionTitle>
                {sec.text && (
                  <p className="mt-2 max-w-3xl text-sm leading-[22px] text-ink-primary">
                    <LinkedText text={sec.text} selfKey={selfKey} citations={byN} />
                  </p>
                )}
                {sec.kind === "contents" ? (
                  <ContentsRows section={sec} renderMore={(n) => <a href="#/" className="link">See {n} more in the list of all pages</a>} />
                ) : (
                  sec.statements.length > 0 && renderStatements(sec)
                )}
              </section>
            ))}
            {sections.length === 0 && !entity.description && <p className="text-ink-secondary">Nothing has been written here yet.</p>}

            <section id="section-backlinks" aria-label="Linked from" data-testid="backlinks" className="scroll-mt-16">
              <SectionTitle count={otherLinks.length}>Linked from</SectionTitle>
              {backlinks.length === 0 ? (
                <p data-testid="backlinks-empty" className="py-2 text-ink-secondary">
                  No other page links here yet.
                </p>
              ) : otherLinks.length === 0 ? (
                <p className="py-2 text-ink-secondary">Every page that links here is under Related pages.</p>
              ) : (
                <ul>
                  {otherLinks.map((b) => (
                    <li key={b.key} className="flex min-h-8 flex-wrap items-baseline gap-x-3 border-b border-line/[0.06] py-1.5 last:border-b-0">
                      <a href={pageHref(b.key)} data-testid="backlink" className="name">
                        {b.title}
                      </a>
                      <span className="text-ink-secondary">{b.predicates.map((p) => humanizeInline(p)).join(", ")}</span>
                      <span className="ml-auto text-xs text-ink-secondary">{typeLabel(b.entityType)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {page && page.citations.length > 0 && (
              <details data-testid="page-sources" className="group text-ink-secondary">
                <summary className="flex h-7 cursor-pointer list-none items-center gap-1.5 border-b text-ink-strong [&::-webkit-details-marker]:hidden">
                  <span className="font-semibold">Sources</span>
                  <span className="tabular-nums text-ink-muted">{page.citations.length}</span>
                  <ChevronRight className="h-3 w-3 text-ink-muted transition-transform group-open:rotate-90" aria-hidden="true" />
                </summary>
                <ol className="mt-2 space-y-1 break-words text-xs">
                  {page.citations.map((c) => (
                    <li key={c.n} className="flex gap-2">
                      <span className="w-5 shrink-0 text-right tabular-nums text-ink-muted">{c.n}</span>
                      <span className="min-w-0">{sourceLabel(c)}</span>
                    </li>
                  ))}
                </ol>
              </details>
            )}
          </div>
        </div>
      </div>
      {filing && (
        <FilingDialog
          auth={auth}
          hierarchies={hierarchies}
          pageKey={selfKey}
          pageTitle={entity.display_name}
          current={detail.topics.map((t) => t.slug)}
          onClose={() => setFiling(false)}
          onSaved={changed}
        />
      )}
      {editing && <PageEditDialog auth={auth} page={entity} steward={isStewardOf(me, entity.read_acl_groups)} onSaved={changed} onClose={() => setEditing(false)} />}
    </article>
  );
}
