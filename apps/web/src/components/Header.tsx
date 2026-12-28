import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ChevronDown, Clock, HelpCircle, Eye,
  KeyRound, Moon, PanelLeft, Search, Sun } from "lucide-react";
import type {
  AuthContextState,
  HealthDTO,
  PersonaDTO,
  PrincipalMeDTO,
  TemporalSnapshot,
} from "../types/api";
import { formatDay, initials } from "../utils/labels";
import { unitDisplayName } from "../utils/layers";
import { TEMPORAL_SNAPSHOTS, formatWallSideLabel, getSearchShortcutLabel, shortPersonaRole } from "../utils/platform";
import { tok, type Theme } from "../utils/theme";
import type { Route } from "../utils/wikiLinks";

interface HeaderProps {
  onNavigate: (route: Route) => void;
  onToggleSidebar: () => void;
  sidebarOpen: boolean;
  onOpenCommandPalette: () => void;
  snapshot: TemporalSnapshot;
  onSelectSnapshot: (snapshot: TemporalSnapshot) => void;
  auth: AuthContextState;
  me: PrincipalMeDTO | null;
  personas: PersonaDTO[];
  onChangeAuth: (next: AuthContextState) => void;
  onOpenTokens: () => void;
  onOpenViewers: () => void;
  health: HealthDTO | null;
  /** Demo builds only: lets you look at the wiki as each invented person. */
  showPersonaPicker?: boolean;
  theme: Theme;
  onToggleTheme: () => void;
  onStartTour: () => void;
  onPageHelp: () => void;
}

const iconButton = "btn-icon";
const menuItem =
  "flex min-h-7 w-full items-center gap-2 rounded px-2 text-left text-[13px] text-ink-primary hover:bg-line/[0.06] hover:text-ink-strong";
const popover =
  "absolute right-0 top-9 z-50 rounded-lg border border-line/[0.14] bg-obsidian-canvas p-1 shadow-lg";

/** Top bar: brand, search, help, theme and your account. Everything occasional lives in a menu. */
export function Header({
  onNavigate,
  onToggleSidebar,
  sidebarOpen,
  onOpenCommandPalette,
  snapshot,
  onSelectSnapshot,
  auth,
  me,
  personas,
  onChangeAuth,
  onOpenTokens,
  onOpenViewers,
  health,
  showPersonaPicker = true,
  theme,
  onToggleTheme,
  onStartTour,
  onPageHelp,
}: HeaderProps) {
  const [menu, setMenu] = useState<null | "help" | "account">(null);
  const [asOf, setAsOf] = useState("");
  const [recordedBy, setRecordedBy] = useState("");
  const headerRef = useRef<HTMLElement>(null);
  const shortcutLabel = getSearchShortcutLabel();

  useEffect(() => {
    if (!menu) return;
    const onPointerDown = (e: MouseEvent) => {
      if (!headerRef.current?.contains(e.target as Node)) setMenu(null);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenu(null);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [menu]);

  const persona = personas.find((p) => p.user_id === auth.userId);
  const name = me?.display_name || persona?.display_name || me?.user_id || "Account";
  const wallSide = me?.wall_side ?? persona?.wall_side;
  const toggle = (which: "help" | "account") => setMenu((m) => (m === which ? null : which));
  const pick = (run: () => void) => () => {
    setMenu(null);
    run();
  };

  const showDate = () => {
    if (!asOf) return;
    const day = formatDay(asOf);
    onSelectSnapshot({
      id: "custom",
      label: recordedBy ? `${day}, using what was recorded by ${formatDay(recordedBy)}` : day,
      shortLabel: day,
      asOf: `${asOf}T23:59:59Z`,
      recordedAsOf: recordedBy ? `${recordedBy}T23:59:59Z` : undefined,
    });
    setMenu(null);
  };

  return (
    <>
      <header
        ref={headerRef}
        role="banner"
        data-testid="app-header"
        className="relative z-40 flex h-12 shrink-0 items-center gap-3 border-b bg-obsidian-canvas px-2"
      >
        <div className="flex shrink-0 items-center gap-1 lg:w-56">
          <button
            type="button"
            data-testid="sidebar-toggle"
            aria-expanded={sidebarOpen}
            aria-label={sidebarOpen ? "Hide sidebar" : "Show sidebar"}
            title={sidebarOpen ? "Hide sidebar" : "Show sidebar"}
            onClick={onToggleSidebar}
            className={iconButton}
          >
            <PanelLeft className="h-4 w-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            title="Internal only: nothing in the lake is cleared for use outside the firm"
            onClick={() => onNavigate({ name: "home" })}
            className="flex h-7 items-center gap-2 whitespace-nowrap rounded-md px-1.5 text-[13px] font-semibold text-ink-strong hover:bg-line/[0.06]"
          >
            <svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <rect width="20" height="20" rx="5" fill={tok("accent")} />
              <path d="M4.5 7.2c1.8-1.5 3.7-1.5 5.5 0s3.7 1.5 5.5 0M4.5 12.4c1.8-1.5 3.7-1.5 5.5 0s3.7 1.5 5.5 0" stroke={tok("accent-ink")} strokeWidth="1.7" strokeLinecap="round" />
            </svg>
            Context Lake
            <span data-testid="internal-only" className="hidden whitespace-nowrap border-l border-line/20 pl-2 text-[11px] font-normal text-ink-secondary sm:block">
              Internal only
            </span>
          </button>
        </div>

        <div className="flex min-w-0 flex-1 justify-center">
          <button
            type="button"
            data-testid="cmdk-trigger"
            onClick={onOpenCommandPalette}
            className="flex h-7 w-full max-w-md items-center gap-2 rounded-md border border-line/[0.14] bg-obsidian-surface pl-2 pr-1 text-[13px] text-ink-secondary transition-colors hover:border-line/25 hover:text-ink-primary"
          >
            <Search className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span className="flex-1 truncate text-left">
              Search<span className="max-sm:sr-only"> pages and topics</span>
            </span>
            <kbd
              data-testid="cmdk-shortcut-badge"
              aria-hidden="true"
              className="hidden shrink-0 rounded border border-line/[0.14] bg-obsidian-canvas px-1 font-sans text-[11px] leading-[18px] text-ink-secondary sm:block"
            >
              {shortcutLabel}
            </kbd>
          </button>
        </div>

        <div className="flex shrink-0 items-center justify-end gap-1 lg:w-56">
          <div className="relative">
            <button
              type="button"
              data-testid="help-trigger"
              aria-expanded={menu === "help"}
              aria-label="Help"
              title="Help"
              onClick={() => toggle("help")}
              className={iconButton}
            >
              <HelpCircle className="h-4 w-4" aria-hidden="true" />
            </button>
            {menu === "help" && (
              <div role="group" aria-label="Help" data-testid="help-popover" className={`${popover} w-60`}>
                <button type="button" data-testid="page-help" onClick={pick(onPageHelp)} className={menuItem}>
                  What is this page?
                </button>
                <button type="button" data-testid="tour-start" onClick={pick(onStartTour)} className={menuItem}>
                  Take the tour
                </button>
                <a
                  href={`${import.meta.env.BASE_URL}explainer.html`}
                  target="_blank"
                  rel="noopener"
                  data-testid="explainer-link"
                  onClick={() => setMenu(null)}
                  className={menuItem}
                >
                  How the Context Lake works
                </a>
              </div>
            )}
          </div>

          <button
            type="button"
            data-testid="theme-toggle"
            onClick={onToggleTheme}
            aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            title={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            className={iconButton}
          >
            {theme === "dark" ? <Sun className="h-4 w-4" aria-hidden="true" /> : <Moon className="h-4 w-4" aria-hidden="true" />}
          </button>

          <div className="relative">
            <button
              type="button"
              data-testid="persona-trigger"
              aria-expanded={menu === "account"}
              onClick={() => toggle("account")}
              className="flex h-7 items-center gap-1 rounded-md px-1 hover:bg-line/[0.06]"
            >
              <span aria-hidden="true" className="flex h-6 w-6 items-center justify-center rounded-full border border-line/[0.14] bg-obsidian-elevated text-[10px] font-semibold text-ink-strong">
                {initials(name)}
              </span>
              <span className="sr-only">Your account: {name}</span>
              <ChevronDown className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
            </button>

            {menu === "account" && (
              <div
                role="group"
                aria-label="Your account"
                data-testid="persona-popover"
                className={`${popover} max-h-[calc(100vh-64px)] w-80 overflow-y-auto`}
              >
                <div data-testid="identity-chip" className="flex flex-wrap items-baseline justify-between gap-x-3 px-2 pb-2 pt-1">
                  <div className="text-[13px] font-semibold text-ink-strong">{name}</div>
                  {me?.units && me.units.length > 0 && (
                    <div className="order-last w-full text-xs text-ink-secondary">{unitDisplayName(me.units[0])}</div>
                  )}
                  {wallSide && <span className="tag tag-plain">{formatWallSideLabel(wallSide)}</span>}
                </div>

                <div className="-mx-1 border-t px-1 py-1">
                  <button type="button" data-testid="tokens-trigger" onClick={pick(onOpenTokens)} className={menuItem}>
                    <KeyRound className="h-3.5 w-3.5 text-ink-secondary" aria-hidden="true" /> Connect your assistant
                  </button>
                  {me?.can_assign_viewers && (
                    <button type="button" data-testid="viewers-trigger" onClick={pick(onOpenViewers)} className={menuItem}>
                      <Eye className="h-3.5 w-3.5 text-ink-secondary" aria-hidden="true" /> Viewers
                    </button>
                  )}
                </div>

                <div className="-mx-1 border-t px-3 py-2">
                  <label htmlFor="as-of-date" className="flex min-h-6 items-center gap-2 text-[13px] text-ink-primary">
                    <Clock className="h-3.5 w-3.5 text-ink-secondary" aria-hidden="true" /> See the wiki on an earlier date
                  </label>
                  <div className="mt-1 flex gap-1">
                    <input
                      id="as-of-date"
                      type="date"
                      data-testid="snapshot-date"
                      value={asOf}
                      onChange={(e) => setAsOf(e.target.value)}
                      className="field min-w-0 flex-1"
                    />
                    <button type="button" data-testid="snapshot-apply" disabled={!asOf} onClick={showDate} className="btn btn-secondary">
                      Show
                    </button>
                  </div>
                  {asOf && (
                    <label className="mt-2 flex items-center justify-between gap-2 text-xs text-ink-secondary">
                      Only what was recorded by (optional)
                      <input
                        type="date"
                        data-testid="snapshot-recorded-date"
                        value={recordedBy}
                        onChange={(e) => setRecordedBy(e.target.value)}
                        className="field w-36"
                      />
                    </label>
                  )}
                </div>

                {showPersonaPicker && (
                  <div className="-mx-1 border-t px-1 py-1">
                    <div className="px-2 py-1 text-xs font-medium text-ink-muted">Demo: see it as</div>
                    {personas.map((p) => {
                      const selected = p.user_id === auth.userId;
                      return (
                        <button
                          key={p.user_id}
                          type="button"
                          aria-pressed={selected}
                          data-testid={`persona-option-${p.user_id}`}
                          onClick={pick(() => onChangeAuth({ ...auth, userId: p.user_id, groupsOverage: p.groups_overage }))}
                          className={`${menuItem} justify-between ${selected ? "bg-line/[0.07] font-medium text-ink-strong" : ""}`}
                        >
                          <span className="shrink-0">{p.display_name}</span>
                          <span className="min-w-0 truncate text-xs font-normal text-ink-secondary">{shortPersonaRole(p)}</span>
                        </button>
                      );
                    })}
                    <div className="flex flex-wrap gap-1 px-2 py-1">
                      <button
                        type="button"
                        data-testid="channel-mode-toggle"
                        onClick={() => onChangeAuth({ ...auth, channelMode: auth.channelMode === "direct" ? "shared" : "direct" })}
                        className="chip"
                      >
                        Channel: {auth.channelMode}
                      </button>
                      <button
                        type="button"
                        data-testid="actor-mode-toggle"
                        onClick={() => onChangeAuth({ ...auth, actorMode: auth.actorMode === "obo" ? "service" : "obo" })}
                        className="chip"
                      >
                        Acting: {auth.actorMode === "obo" ? "as the person" : "as a service"}
                      </button>
                      {TEMPORAL_SNAPSHOTS.filter((s) => s.id !== "latest").map((s) => (
                        <button
                          key={s.id}
                          type="button"
                          data-testid={`snapshot-option-${s.id}`}
                          onClick={pick(() => onSelectSnapshot(s))}
                          className="chip"
                        >
                          {s.shortLabel}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <div data-testid="runtime-status" className="-mx-1 flex items-center gap-2 border-t px-3 pb-0.5 pt-1.5 text-xs text-ink-secondary">
                  <span
                    aria-hidden="true"
                    className={`h-1.5 w-1.5 rounded-full ${health?.status === "ok" ? "bg-diag-approved" : "bg-diag-conflict"}`}
                  />
                  {health?.status === "ok" ? "Connected" : "Not connected"}
                </div>
              </div>
            )}
          </div>
        </div>
      </header>

      {snapshot.id !== "latest" && (
        <div
          role="status"
          data-testid="snapshot-banner"
          className="flex shrink-0 items-center justify-center gap-3 border-b bg-tint-warn px-4 py-1 text-[13px] text-diag-downstream-soft"
        >
          You are looking at the wiki as it was: {snapshot.label}
          <button
            type="button"
            data-testid="snapshot-option-latest"
            onClick={() => onSelectSnapshot(TEMPORAL_SNAPSHOTS[0])}
            className="inline-flex items-center gap-1 font-semibold underline underline-offset-2"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> Back to today
          </button>
        </div>
      )}
    </>
  );
}
