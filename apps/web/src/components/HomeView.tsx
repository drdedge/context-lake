import { useMemo, useState } from "react";
import { AlertTriangle, ArrowRight, Lock, Search } from "lucide-react";
import type { EntitySummaryDTO, PrincipalMeDTO } from "../types/api";
import { isViewer } from "../utils/access";
import { typeLabel } from "../utils/labels";
import { normalizeUnits } from "../utils/layers";
import { buildPageTree } from "../utils/pageTree";
import { pluralize } from "../utils/platform";
import { inboxHref, pageHref, plainText } from "../utils/wikiLinks";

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

/** Home: what needs you, your teams, and one filterable list of every page you may read. */
export function HomeView({ pages, total, loading, me, typeParents, inboxCount }: HomeViewProps) {
  const [filter, setFilter] = useState("");
  const [onlyDisputed, setOnlyDisputed] = useState(false);

  const tree = useMemo(() => buildPageTree(pages, typeParents), [pages, typeParents]);
  const disputed = useMemo(() => pages.filter(isDisputed), [pages]);
  const shown = useMemo(() => {
    const inOrder = tree.flatMap((s) => s.pages);
    const listed = onlyDisputed ? inOrder.filter(isDisputed) : inOrder;
    const q = filter.trim().toLowerCase();
    if (!q) return listed;
    return listed.filter((p) =>
      [p.display_name, p.canonical_key, p.description, ...(p.aliases ?? [])].some((t) => t?.toLowerCase().includes(q)),
    );
  }, [tree, onlyDisputed, filter]);

  const firstName = me?.display_name?.split(" ")[0];
  const units = normalizeUnits(me?.units);
  const hasPage = (unitId: string) => pages.some((p) => p.canonical_key === `unit:${unitId}`);

  return (
    <div data-testid="home-view" className="min-w-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-5xl px-8 py-8">
        <h2 className="text-[26px] font-semibold tracking-tight text-ink-strong">
          {firstName ? `Welcome, ${firstName}` : "Welcome"}
        </h2>
        <p className="mt-1 text-sm text-ink-secondary">
          What the firm knows, kept up to date by your colleagues and their assistants.
        </p>

        <div className="mt-6 grid gap-4 md:grid-cols-2">
          <section aria-labelledby="home-attention" className="rounded-lg border border-line/[0.12] p-4">
            <h3 id="home-attention" className="text-sm font-semibold text-ink-strong">
              Needs your attention
            </h3>
            {!inboxCount && disputed.length === 0 && (inboxCount === null || loading) ? (
              <p className="mt-2 text-[13px] text-ink-muted">Looking…</p>
            ) : !inboxCount && disputed.length === 0 ? (
              <p className="mt-2 text-[13px] text-ink-secondary">Nothing right now.</p>
            ) : (
              <ul className="mt-2 space-y-1.5 text-[13px]">
                {inboxCount !== null && inboxCount > 0 && (
                  <li>
                    <a href={inboxHref()} className="link inline-flex items-center gap-1">
                      {pluralize(inboxCount, "item")} waiting in your inbox <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </a>
                  </li>
                )}
                {disputed.length > 0 && (
                  <li>
                    <button type="button" onClick={() => setOnlyDisputed(true)} className="link text-left">
                      {pluralize(disputed.length, "page")} where sources disagree
                    </button>
                  </li>
                )}
              </ul>
            )}
          </section>
          <section aria-labelledby="home-teams" className="rounded-lg border border-line/[0.12] p-4">
            <h3 id="home-teams" className="text-sm font-semibold text-ink-strong">
              Your teams
            </h3>
            {!me ? null : units.length === 0 ? (
              <p className="mt-2 text-[13px] text-ink-secondary">{isViewer(me) ? "You can read the pages shared with you." : "You are not in a team yet. Ask an administrator to add you."}</p>
            ) : (
              <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1.5 text-[13px]">
                {units.map((u) => (
                  <li key={u.unit_id}>
                    {hasPage(u.unit_id) ? (
                      <a href={pageHref(`unit:${u.unit_id}`)} className="link">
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

        <div className="mt-8 flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-lg font-semibold text-ink-strong">All pages</h3>
          <div className="relative w-full sm:w-72">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-4 w-4 text-ink-muted" aria-hidden="true" />
            <input
              type="search"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Filter this list"
              aria-label="Filter pages"
              data-testid="home-filter"
              className="field w-full pl-8"
            />
          </div>
        </div>
        {onlyDisputed && (
          <p className="mt-3 flex items-center gap-3 text-[13px] text-ink-secondary">
            Showing pages where sources disagree.
            <button type="button" data-testid="home-show-all" onClick={() => setOnlyDisputed(false)} className="link">
              Show all pages
            </button>
          </p>
        )}

        {loading ? (
          <p className="mt-6 text-sm text-ink-muted">Loading pages…</p>
        ) : shown.length === 0 ? (
          <p className="mt-6 text-sm text-ink-secondary">
            {filter.trim() || onlyDisputed
              ? "No page has that in its name or description. Search at the top looks inside pages too."
              : "There are no pages to show yet. They appear here once notes and facts have been added."}
          </p>
        ) : (
          <table data-testid="stream-list" className="mt-4 w-full table-fixed text-left text-[13px]">
            <thead>
              <tr className="border-b border-line/20 text-xs text-ink-secondary">
                <th scope="col" className="py-2 pr-4 font-semibold">Page</th>
                <th scope="col" className="w-40 py-2 pr-4 font-semibold">Kind</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((p) => (
                <tr key={p.entity_id} className="border-b border-line/[0.08] align-top hover:bg-obsidian-surface">
                  <td className="py-2.5 pr-4">
                    <a
                      href={pageHref(p.canonical_key)}
                      data-testid={`stream-row-${p.canonical_key}`}
                      className="text-sm font-medium text-diag-upstream-soft hover:underline"
                    >
                      {p.display_name}
                    </a>
                    {p.wall_side === "private_side" && (
                      <Lock className="ml-1.5 inline h-3 w-3 text-diag-downstream-soft" aria-label="Private side" />
                    )}
                    {isDisputed(p) && (
                      <span className="tag tag-bad ml-2">
                        <AlertTriangle className="h-3 w-3" aria-hidden="true" /> Sources disagree
                      </span>
                    )}
                    {p.description && !repeatsTitle(p) && (
                      <p className="mt-0.5 truncate text-ink-secondary">{plainText(p.description)}</p>
                    )}
                  </td>
                  <td className="py-2.5 pr-4 text-ink-secondary">{typeLabel(p.entity_type)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {total > pages.length && (
          <p className="mt-4 text-[13px] text-ink-secondary">
            Showing the first {pages.length} of {total} pages. Use search to find the rest.
          </p>
        )}
      </div>
    </div>
  );
}
