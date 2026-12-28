import { useMemo, useState, type ReactNode } from "react";
import { AlertTriangle, ChevronRight, Inbox, Lock, Search } from "lucide-react";
import type { EntitySummaryDTO, PrincipalMeDTO } from "../types/api";
import { isViewer } from "../utils/access";
import { formatDay, typeLabel } from "../utils/labels";
import { normalizeUnits } from "../utils/layers";
import { buildPageTree } from "../utils/pageTree";
import { inboxHref, pageHref, plainText } from "../utils/wikiLinks";
import { Screen, SectionIcon } from "./Screen";

interface HomeViewProps {
  pages: EntitySummaryDTO[];
  /** How many pages this person can read; more than `pages` when the list was cut. */
  total: number;
  loading: boolean;
  me: PrincipalMeDTO | null;
  typeParents: ReadonlyMap<string, string | null>;
  /** Null until it has been counted. */
  inboxCount: number | null;
}

const isDisputed = (p: EntitySummaryDTO) => Boolean(p.has_conflict || (p.open_conflict_count ?? 0) > 0);

/** "Team: Credit Portfolio" under the title "Credit Portfolio" adds nothing. */
const repeatsTitle = (p: EntitySummaryDTO) => p.description === `${typeLabel(p.entity_type)}: ${p.display_name}`;

/** Home: what needs you, your teams, and one filterable list of every page you may read, in the order of the page tree. */
export function HomeView({ pages, total, loading, me, typeParents, inboxCount }: HomeViewProps) {
  const [filter, setFilter] = useState("");
  const [onlyDisputed, setOnlyDisputed] = useState(false);
  const [folded, setFolded] = useState<ReadonlySet<string>>(new Set());

  const tree = useMemo(() => buildPageTree(pages, typeParents), [pages, typeParents]);
  const disputed = useMemo(() => pages.filter(isDisputed), [pages]);
  const narrowed = onlyDisputed || filter.trim() !== "";
  const shown = useMemo(() => {
    const q = filter.trim().toLowerCase();
    const wanted = (p: EntitySummaryDTO) =>
      (!onlyDisputed || isDisputed(p)) &&
      (!q || [p.display_name, p.canonical_key, p.description, ...(p.aliases ?? [])].some((t) => t?.toLowerCase().includes(q)));
    return tree.map((s) => ({ ...s, pages: s.pages.filter(wanted) })).filter((s) => s.pages.length > 0);
  }, [tree, onlyDisputed, filter]);

  const units = normalizeUnits(me?.units);
  const hasPage = (unitId: string) => pages.some((p) => p.canonical_key === `unit:${unitId}`);
  const counting = inboxCount === null || loading;
  const waiting = inboxCount ?? 0;

  const fold = (id: string) =>
    setFolded((old) => {
      const next = new Set(old);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  return (
    <Screen
      testId="home-view"
      title="All pages"
      count={loading ? undefined : total}
      actions={
        <div className="relative w-56 sm:w-64">
          <Search className="pointer-events-none absolute left-2 top-[7px] h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
          <input
            type="search"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Filter this list"
            aria-label="Filter pages"
            data-testid="home-filter"
            className="field w-full pl-7"
          />
        </div>
      }
    >
      <div className="mb-4 grid gap-x-8 gap-y-4 border-b pb-4 md:grid-cols-2">
        <section aria-labelledby="home-attention">
          <h3 id="home-attention" className="mb-1 text-xs font-medium text-ink-muted">
            Needs your attention
          </h3>
          {waiting === 0 && disputed.length === 0 ? (
            <p className="flex h-7 items-center text-ink-secondary">{counting ? "Looking…" : "Nothing right now."}</p>
          ) : (
            <ul className="-mx-2">
              {waiting > 0 && (
                <li>
                  <a href={inboxHref()} className={attentionRow}>
                    <Attention icon={<Inbox className="h-3.5 w-3.5 text-accent" aria-hidden="true" />} n={waiting}>
                      {waiting === 1 ? "item" : "items"} waiting in your inbox
                    </Attention>
                  </a>
                </li>
              )}
              {disputed.length > 0 && (
                <li>
                  <button type="button" onClick={() => setOnlyDisputed(true)} className={attentionRow}>
                    <Attention icon={<AlertTriangle className="h-3.5 w-3.5 text-diag-conflict" aria-hidden="true" />} n={disputed.length}>
                      {disputed.length === 1 ? "page" : "pages"} where sources disagree
                    </Attention>
                  </button>
                </li>
              )}
            </ul>
          )}
        </section>
        <section aria-labelledby="home-teams">
          <h3 id="home-teams" className="mb-1 text-xs font-medium text-ink-muted">
            Your teams
          </h3>
          {!me ? null : units.length === 0 ? (
            <p className="flex min-h-7 items-center text-ink-secondary">{isViewer(me) ? "You can read the pages shared with you." : "You are not in a team yet. Ask an administrator to add you."}</p>
          ) : (
            <ul className="flex flex-wrap items-center gap-x-6">
              {units.map((u) => (
                <li key={u.unit_id} className="flex min-h-7 items-center gap-2">
                  <SectionIcon id="org_unit" className="h-3.5 w-3.5 text-ink-muted" />
                  {hasPage(u.unit_id) ? (
                    <a href={pageHref(`unit:${u.unit_id}`)} className="name">
                      {u.name}
                    </a>
                  ) : (
                    u.name
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {onlyDisputed && (
        <p className="mb-2 flex items-center gap-3 text-ink-secondary">
          Showing pages where sources disagree.
          <button type="button" data-testid="home-show-all" onClick={() => setOnlyDisputed(false)} className="link">
            Show all pages
          </button>
        </p>
      )}

      {loading ? (
        <p className="text-ink-muted">Loading pages…</p>
      ) : shown.length === 0 ? (
        <p className="text-ink-secondary">
          {narrowed
            ? "No page has that in its name or description. Search at the top looks inside pages too."
            : "There are no pages to show yet. They appear here once notes and facts have been added."}
        </p>
      ) : (
        <table data-testid="stream-list" className="w-full table-fixed border-collapse text-left">
          <thead>
            <tr className="border-b text-xs text-ink-secondary">
              <th scope="col" className="h-8 pl-3 pr-4 font-medium">Page</th>
              <th scope="col" className="hidden w-36 pr-4 font-medium sm:table-cell">Kind</th>
              <th scope="col" className="hidden w-28 pr-3 text-right font-medium lg:table-cell">Updated</th>
            </tr>
          </thead>
          {shown.map((s) => {
            const open = narrowed || !folded.has(s.id);
            return (
              <tbody key={s.id}>
                <tr className="border-b bg-obsidian-surface">
                  <th scope="rowgroup" className="p-0">
                    <button
                      type="button"
                      aria-expanded={open}
                      disabled={narrowed}
                      onClick={() => fold(s.id)}
                      className="flex h-8 w-full items-center gap-2 px-3 text-left font-medium text-ink-primary enabled:hover:text-ink-strong"
                    >
                      <ChevronRight className={`h-3 w-3 text-ink-muted transition-transform ${open ? "rotate-90" : ""}`} aria-hidden="true" />
                      <SectionIcon id={s.id} className="h-3.5 w-3.5 text-ink-muted" />
                      {s.title}
                      <span className="text-xs font-normal tabular-nums text-ink-secondary">{s.pages.length}</span>
                    </button>
                  </th>
                  <td className="hidden sm:table-cell" />
                  <td className="hidden lg:table-cell" />
                </tr>
                {open && s.pages.map((p) => <PageRow key={p.entity_id} page={p} />)}
              </tbody>
            );
          })}
        </table>
      )}
      {total > pages.length && (
        <p className="mt-4 text-ink-secondary">
          Showing the first {pages.length} of {total} pages. Use search to find the rest.
        </p>
      )}
    </Screen>
  );
}

const attentionRow = "group flex h-7 w-full items-center gap-2 rounded-md px-2 text-left text-ink-primary hover:bg-line/[0.04] hover:text-ink-strong";

function Attention({ icon, n, children }: { icon: ReactNode; n: number; children: ReactNode }) {
  return (
    <>
      {icon}
      <span>
        <span className="font-semibold tabular-nums text-ink-strong">{n}</span> {children}
      </span>
      <ChevronRight className="h-3.5 w-3.5 text-ink-muted opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" aria-hidden="true" />
    </>
  );
}

/** One line for each page: its name, then as much of what it is about as fits. */
function PageRow({ page: p }: { page: EntitySummaryDTO }) {
  const about = p.description && !repeatsTitle(p) ? plainText(p.description) : "";
  return (
    <tr className="border-b border-line/[0.06] hover:bg-line/[0.04]">
      <td className="h-8 pl-3 pr-4">
        <div className="flex items-center gap-2 pl-5">
          <a
            href={pageHref(p.canonical_key)}
            data-testid={`stream-row-${p.canonical_key}`}
            title={p.display_name}
            className={`name min-w-0 truncate ${about ? "lg:max-w-[60%] lg:shrink-0" : ""}`}
          >
            {p.display_name}
          </a>
          {p.wall_side === "private_side" && <Lock className="h-3 w-3 shrink-0 text-diag-downstream-soft" aria-label="Private side" />}
          {isDisputed(p) && (
            <span className="tag tag-bad shrink-0">
              <AlertTriangle className="h-3 w-3" aria-hidden="true" /> <span className="max-sm:sr-only">Sources disagree</span>
            </span>
          )}
          {about && (
            <span title={about} className="hidden min-w-0 truncate text-ink-secondary lg:inline">
              {about}
            </span>
          )}
        </div>
      </td>
      <td className="hidden truncate pr-4 text-ink-secondary sm:table-cell">{typeLabel(p.entity_type)}</td>
      <td className="hidden whitespace-nowrap pr-3 text-right tabular-nums text-ink-secondary lg:table-cell">{formatDay(p.updated_at)}</td>
    </tr>
  );
}
