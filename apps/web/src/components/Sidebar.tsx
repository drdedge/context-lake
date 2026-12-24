import { useEffect, useMemo, useState, type MouseEvent } from "react";
import {
  AlertTriangle,
  BarChart3,
  Bot,
  ChevronRight,
  HandHelping,
  Home,
  Inbox,
  Lock,
  Network,
  NotebookPen,
  Plus,
  ScrollText,
  Tags,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import { buildPageTree, type TreePage } from "../utils/pageTree";
import { pageHref, routeHref, type Route } from "../utils/wikiLinks";

export type NavKey = "home" | "topics" | "graph" | "inbox" | "layers" | "context" | "contribute" | "tools" | "usage" | "agents";

interface NavItem {
  key: NavKey;
  label: string;
  icon: LucideIcon;
}

/** Reading the wiki first, then the screens about your assistant. */
const NAV_GROUPS: Array<{ title?: string; items: NavItem[] }> = [
  {
    items: [
      { key: "home", label: "Home", icon: Home },
      { key: "inbox", label: "Inbox", icon: Inbox },
      { key: "topics", label: "Topics", icon: Tags },
      { key: "graph", label: "Graph", icon: Network },
      { key: "usage", label: "Usage", icon: BarChart3 },
      { key: "agents", label: "Agents", icon: Bot },
    ],
  },
  {
    title: "Your assistant",
    items: [
      { key: "contribute", label: "Contribute", icon: HandHelping },
      { key: "context", label: "My notes", icon: NotebookPen },
      { key: "layers", label: "Rules", icon: ScrollText },
      { key: "tools", label: "Tools", icon: Wrench },
    ],
  },
];

/** A section lists this many pages before pointing to the full list on Home. */
const MAX_PER_SECTION = 50;

interface SidebarProps {
  route: Route;
  activeNav: NavKey | null;
  onNavigate: (route: Route) => void;
  pages: TreePage[];
  typeParents: ReadonlyMap<string, string | null>;
  inboxCount: number;
  /** Viewers read pages; the inbox, notes and rules are for members. */
  readOnly: boolean;
  /** Usage and Agents are for the people who look after pages. */
  steward: boolean;
  /** Left out for people who cannot add pages. */
  onNewPage?: () => void;
}

/** Plain clicks go through the app; modified clicks keep the browser's "open in new tab". */
function plainClick(e: MouseEvent, run: () => void) {
  if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  e.preventDefault();
  run();
}

/** Left navigation in the shape of a Confluence or Azure DevOps wiki: places first, then the page tree. */
export function Sidebar({ route, activeNav, onNavigate, pages, typeParents, inboxCount, readOnly, steward, onNewPage }: SidebarProps) {
  const sections = useMemo(() => buildPageTree(pages, typeParents), [pages, typeParents]);
  const [open, setOpen] = useState<Record<string, boolean>>({ org_unit: true });
  const currentKey = route.name === "page" ? route.key : null;
  const currentSection = useMemo(
    () => sections.find((s) => s.pages.some((p) => p.canonical_key === currentKey || p.entity_id === currentKey))?.id,
    [sections, currentKey],
  );

  // The tree always shows where you are, including when you arrive by search or by a link.
  useEffect(() => {
    if (currentSection) setOpen((o) => (o[currentSection] ? o : { ...o, [currentSection]: true }));
  }, [currentSection]);
  useEffect(() => {
    if (!currentKey) return;
    const id = window.requestAnimationFrame(() =>
      document.querySelector('[data-tree-current="true"]')?.scrollIntoView({ block: "nearest" }),
    );
    return () => window.cancelAnimationFrame(id);
  }, [currentKey, currentSection]);

  return (
    <aside
      data-testid="sidebar"
      aria-label="Sidebar"
      className="flex w-64 shrink-0 flex-col border-r border-line/[0.1] bg-obsidian-surface"
    >
      <nav aria-label="Primary" className="px-2 pb-2 pt-3">
        {NAV_GROUPS.filter((group) => !readOnly || !group.title).map((group) => (
          <div key={group.title ?? "main"} className={group.title ? "mt-3" : undefined}>
            {group.title && <h2 className="px-2.5 pb-1.5 text-xs font-semibold text-ink-muted">{group.title}</h2>}
            <ul className="space-y-0.5">
              {group.items.filter((item) => (!readOnly || item.key !== "inbox") && (steward || (item.key !== "usage" && item.key !== "agents"))).map(({ key, label, icon: Icon }) => {
                const active = activeNav === key;
                const target: Route = { name: key };
                return (
                  <li key={key}>
                    <a
                      href={routeHref(target)}
                      data-testid={`nav-${key}`}
                      aria-current={active ? "page" : undefined}
                      onClick={(e) => plainClick(e, () => onNavigate(target))}
                      className={`flex h-8 items-center gap-2.5 rounded-md px-2.5 text-[13px] font-medium transition-colors ${
                        active
                          ? "bg-tint-accent text-accent"
                          : "text-ink-soft2 hover:bg-line/[0.06] hover:text-ink-strong"
                      }`}
                    >
                      <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                      <span className="flex-1">{label}</span>
                      {key === "inbox" && inboxCount > 0 && (
                        <span
                          data-testid="inbox-count"
                          className="rounded-full bg-accent px-1.5 text-[11px] font-semibold leading-[18px] text-accent-ink"
                        >
                          {inboxCount > 99 ? "99+" : inboxCount}
                          <span className="sr-only"> waiting for you</span>
                        </span>
                      )}
                    </a>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      <nav
        aria-label="Pages"
        data-testid="page-tree"
        className="min-h-0 flex-1 overflow-y-auto border-t border-line/[0.08] px-2 py-3"
      >
        <div className="flex items-center justify-between pb-1.5 pl-2.5 pr-1">
          <h2 className="text-xs font-semibold text-ink-muted">Pages</h2>
          {onNewPage && (
            <button
              type="button"
              data-testid="new-page"
              onClick={onNewPage}
              className="flex h-6 items-center gap-1 rounded-md px-1.5 text-xs font-medium text-accent hover:bg-tint-accent"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" /> New page
            </button>
          )}
        </div>
        <ul className="space-y-0.5">
          {sections.map((s) => {
            const isOpen = Boolean(open[s.id]);
            return (
              <li key={s.id}>
                <button
                  type="button"
                  aria-expanded={isOpen}
                  data-testid={`tree-section-${s.id}`}
                  onClick={() => setOpen((o) => ({ ...o, [s.id]: !isOpen }))}
                  className="flex h-7 w-full items-center gap-1.5 rounded-md px-1.5 text-left text-[13px] font-medium text-ink-soft2 hover:bg-line/[0.06] hover:text-ink-strong"
                >
                  <ChevronRight
                    aria-hidden="true"
                    className={`h-3.5 w-3.5 shrink-0 text-ink-muted transition-transform ${isOpen ? "rotate-90" : ""}`}
                  />
                  <span className="min-w-0 flex-1 truncate">{s.title}</span>
                  <span className="text-[11px] font-normal tabular-nums text-ink-muted">{s.pages.length}</span>
                </button>
                {isOpen && (
                  <ul className="mb-1 ml-3 border-l border-line/[0.1] pl-1.5">
                    {s.pages.slice(0, MAX_PER_SECTION).map((p) => {
                      const current = p.canonical_key === currentKey || p.entity_id === currentKey;
                      return (
                        <li key={p.entity_id}>
                          <a
                            href={pageHref(p.canonical_key)}
                            title={p.display_name}
                            aria-current={current ? "page" : undefined}
                            data-tree-current={current || undefined}
                            onClick={(e) => plainClick(e, () => onNavigate({ name: "page", key: p.canonical_key }))}
                            className={`flex h-7 items-center gap-1.5 rounded-md px-2 text-[13px] ${
                              current
                                ? "bg-tint-accent font-medium text-accent"
                                : "text-ink-secondary hover:bg-line/[0.06] hover:text-ink-strong"
                            }`}
                          >
                            <span className="min-w-0 flex-1 truncate">{p.display_name}</span>
                            {p.has_conflict && (
                              <AlertTriangle className="h-3 w-3 shrink-0 text-diag-conflict-soft" aria-label="Sources disagree" />
                            )}
                            {p.wall_side === "private_side" && (
                              <Lock className="h-3 w-3 shrink-0 text-diag-downstream-soft" aria-label="Private side" />
                            )}
                          </a>
                        </li>
                      );
                    })}
                    {s.pages.length > MAX_PER_SECTION && (
                      <li className="px-2 py-1 text-xs text-ink-muted">
                        {s.pages.length - MAX_PER_SECTION} more. Use search or{" "}
                        <a href="#/" className="link">
                          the full list
                        </a>
                        .
                      </li>
                    )}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>
      </nav>
    </aside>
  );
}
