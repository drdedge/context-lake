import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ChevronRight, History, Lock, Network, Pencil, Eye, Tags } from "lucide-react";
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
      className="btn btn-quiet"
    >
      <Eye className={`h-4 w-4 ${watching ? "text-accent" : ""}`} aria-hidden="true" />
      {watching ? "Watching" : "Watch"}
    </button>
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
  }, [entityKey]);

  const byN = useMemo(() => new Map((page?.citations ?? []).map((c) => [c.n, c] as const)), [page]);
  const backlinks = useMemo(() => groupBacklinks(detail?.backlinks ?? []), [detail]);

  if (loading && !detail) {
    return (
      <div data-testid="wiki-page-loading" className="p-8 text-sm text-ink-muted">
        Loading page…
      </div>
    );
  }
  if (error || !detail) {
    return (
      <div data-testid="wiki-page-error" role="alert" className="p-8 text-sm text-ink-primary">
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
  const overview = (written && page.sections.find((s) => s.kind === "overview")?.text) || entity.description;
  const sections = (page?.sections ?? []).filter(
    (s) => s.kind !== "overview" && !HIDDEN_KINDS.has(s.kind) && (s.text || s.statements.length > 0),
  );
  const titleOf = (s: WikiSectionDTO) => SECTION_TITLES[s.kind] ?? s.title;
  const disagreements = detail.conflicts.filter((c) => c.status === "open");
  const updated = (page?.citations ?? []).reduce((latest, c) => (c.recorded_at && c.recorded_at > latest ? c.recorded_at : latest), "");
  const member = me !== null && !isViewer(me);
  const seesPrivate = Boolean(me && me.wall_side !== "public_side");
  const contents = [
    ...sections.map((s) => ({ id: `section-${s.id}`, title: titleOf(s) })),
    { id: "section-backlinks", title: "Linked from" },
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
    const rows = sec.kind === "facts" ? factRows(sec.statements) : null;
    if (rows) {
      return (
        <table className="w-full table-fixed border-collapse text-sm">
          <tbody>
            {rows.map((row) => (
              <tr key={row.label} className="border border-line/[0.12] align-top">
                <th scope="row" className="w-48 bg-obsidian-surface px-3 py-2 text-left font-medium text-ink-primary">
                  {withAcronyms(row.label)}
                </th>
                <td className="px-3 py-2 text-ink-primary">
                  <ul className="space-y-1">
                    {row.values.map((v, i) => (
                      <li key={i} className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                        <span>
                          <LinkedText text={amountOf(v)} selfKey={selfKey} citations={byN} />
                          <Cites cites={v.cites} citations={byN} />
                        </span>
                        {v.detail && <span className="text-xs text-ink-muted">{v.detail}</span>}
                        <StatusTag status={v.status} />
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
      <List className={`${numbered ? "list-decimal" : "list-disc"} space-y-1.5 pl-5 text-sm leading-relaxed text-ink-primary`}>
        {sec.statements.map((st, i) => (
          <li key={i}>
            <LinkedText text={withAcronyms(numbered ? st.text.replace(/^\d+\. /, "") : st.text)} selfKey={selfKey} citations={byN} />
            <Cites cites={st.cites} citations={byN} /> <StatusTag status={st.status} />
          </li>
        ))}
      </List>
    );
  };

  return (
    <article ref={scrollRef} data-testid="wiki-page" data-page-key={selfKey} className="min-w-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-6xl gap-10 px-8 py-6">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
            <nav aria-label="Breadcrumb" className="flex items-center gap-1 text-[13px] text-ink-secondary">
              <a href="#/" className="hover:text-ink-strong hover:underline">
                Home
              </a>
              <ChevronRight className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
              <span>{sectionTitle(sectionIdForType(entity.entity_type, typeParents))}</span>
            </nav>
            <div role="group" aria-label="Page actions" className="-mr-2 flex flex-wrap items-center gap-0.5">
              {canSuggest(me, entity.read_acl_groups) && (
                <button type="button" data-testid="page-manage" onClick={() => (editsPage ? setEditing(true) : onManage(selfKey, "facts"))} className="btn btn-quiet">
                  <Pencil className="h-4 w-4" aria-hidden="true" /> Edit
                </button>
              )}
              {member && (
                <button type="button" data-testid="page-history" onClick={() => onManage(selfKey, "history")} className="btn btn-quiet">
                  <History className="h-4 w-4" aria-hidden="true" /> History
                </button>
              )}
              <button type="button" data-testid="page-graph" onClick={() => onShowInGraph(entity.entity_id)} className="btn btn-quiet">
                <Network className="h-4 w-4" aria-hidden="true" /> Graph
              </button>
              {member && <WatchButton entityId={entity.entity_id} auth={auth} />}
            </div>
          </div>

          {notice && (
            <div role="status" data-testid="page-notice" className="mt-3 rounded-md border border-diag-approved/30 bg-tint-approved px-3 py-2 text-[13px] text-diag-approved">
              {notice}
            </div>
          )}
          <header className="mb-6 mt-3">
            <h2 data-testid="wiki-title" className="text-[28px] font-semibold leading-tight tracking-tight text-ink-strong">
              {entity.display_name}
            </h2>
            <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1.5 text-[13px] text-ink-secondary">
              <span className="tag tag-plain">{typeLabel(entity.entity_type)}</span>
              <span className={`tag ${entity.wall_side === "private_side" ? "tag-warn" : "tag-plain"}`}>
                {entity.wall_side === "private_side" && <Lock className="h-3 w-3" aria-hidden="true" />}
                {formatWallSideLabel(entity.wall_side)}
              </span>
              {readers.length > 0 && readers.every(Boolean) && (
                <span data-testid="page-readers">
                  Read by <LinkedText text={readers.join(", ")} autoLink={false} selfKey={selfKey} />
                </span>
              )}
              {updated && <span>Last updated {formatDay(updated)}</span>}
              {seesPrivate && (
                <label className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={publicOnly}
                    onChange={(e) => setPublicOnly(e.target.checked)}
                    data-testid="page-public-only"
                  />
                  Show only what public-side colleagues see
                </label>
              )}
            </div>
            {(detail.topics.length > 0 || mayFile) && (
              <nav aria-label="Topics" className="mt-3 flex flex-wrap items-center gap-1.5">
                {detail.topics.map((t) => (
                  <a key={t.topic_id} href={topicHref(t.slug)} data-testid={`page-topic-${t.slug}`} className="chip">
                    {t.pref_label}
                  </a>
                ))}
                {mayFile && (
                  <button type="button" data-testid="page-edit-topics" onClick={() => setFiling(true)} className={`btn btn-quiet btn-sm ${detail.topics.length > 0 ? "" : "-ml-2.5"}`}>
                    <Tags className="h-3.5 w-3.5" aria-hidden="true" />
                    {detail.topics.length > 0 ? "Edit topics" : "Add topics"}
                  </button>
                )}
              </nav>
            )}
          </header>

          {disagreements.length > 0 && (
            <div
              data-testid="page-disagreement"
              className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-md bg-tint-conflict px-4 py-3 text-sm text-ink-primary"
            >
              <span className="flex items-center gap-2.5">
                <AlertTriangle className="h-4 w-4 shrink-0 text-diag-conflict-soft" aria-hidden="true" />
                Sources disagree about: {disagreements.map((c) => humanizeInline(c.predicate)).join(", ")}
              </span>
              {member && (
                <button type="button" onClick={() => onManage(selfKey, "facts")} className="btn btn-secondary btn-sm">
                  Compare sources
                </button>
              )}
            </div>
          )}

          {overview && (
            <p className="mb-7 text-[15px] leading-relaxed text-ink-primary">
              <LinkedText text={overview} selfKey={selfKey} citations={byN} />
            </p>
          )}

          <div className="space-y-8">
            {sections.map((sec) => (
              <section key={sec.id} id={`section-${sec.id}`} data-testid={`wiki-section-${sec.id}`} className="scroll-mt-4">
                <h3 className="mb-3 text-lg font-semibold text-ink-strong">{titleOf(sec)}</h3>
                {sec.text && (
                  <p className="text-sm leading-relaxed text-ink-primary">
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
            {sections.length === 0 && !entity.description && (
              <p className="text-sm text-ink-secondary">Nothing has been written here yet.</p>
            )}
          </div>

          <section
            id="section-backlinks"
            aria-label="Linked from"
            data-testid="backlinks"
            className="mt-8 scroll-mt-4 border-t border-line/[0.12] pt-6"
          >
            <h3 className="mb-3 text-lg font-semibold text-ink-strong">Linked from</h3>
            {backlinks.length === 0 ? (
              <p data-testid="backlinks-empty" className="text-sm text-ink-secondary">
                No other page links here yet.
              </p>
            ) : (
              <ul className="space-y-1.5 text-sm">
                {backlinks.map((b) => (
                  <li key={b.key}>
                    <a href={pageHref(b.key)} data-testid="backlink" className="link">
                      {b.title}
                    </a>
                    {b.predicates.length > 0 && (
                      <span className="text-ink-secondary"> ({b.predicates.map((p) => humanizeInline(p)).join(", ")})</span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          {page && page.citations.length > 0 && (
            <details data-testid="page-sources" className="mt-6 text-[13px] text-ink-secondary">
              <summary className="cursor-pointer font-medium">Sources ({page.citations.length})</summary>
              <ol className="mt-2 space-y-1 break-words">
                {page.citations.map((c) => (
                  <li key={c.n}>
                    {c.n}. {sourceLabel(c)}
                  </li>
                ))}
              </ol>
            </details>
          )}
        </div>

        {!drawerOpen && (
          <aside aria-label="On this page" className="sticky top-6 hidden w-52 shrink-0 self-start pt-12 text-[13px] xl:block">
            <h3 className="mb-2 font-semibold text-ink-strong">On this page</h3>
            <ul className="space-y-1 border-l border-line/[0.12]">
              {contents.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    onClick={() => jumpTo(c.id)}
                    className="min-h-6 w-full pl-3 text-left text-ink-secondary hover:text-accent"
                  >
                    {c.title}
                  </button>
                </li>
              ))}
            </ul>
            <h3 className="mb-1 mt-6 font-semibold text-ink-strong">Name for assistants</h3>
            <p className="text-xs text-ink-secondary">Quote this and your assistant opens this exact page:</p>
            <code data-testid="page-key" className="mt-1.5 block select-all break-all rounded bg-obsidian-surface px-2 py-1 font-mono text-xs text-ink-primary">
              {selfKey}
            </code>
          </aside>
        )}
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
