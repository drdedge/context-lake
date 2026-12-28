import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Compass,
  Hash,
  Search,
  Plus,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { pluralize } from "../utils/platform";
import type {
  AuthContextState,
  SearchHitDTO,
  TemporalSnapshot,
} from "../types/api";
import { sectionIdForType } from "../utils/pageTree";
import { SectionIcon } from "./Screen";
import { humanize, humanizeInline, typeLabel } from "../utils/labels";
import { plainText, type Route } from "../utils/wikiLinks";

interface CommandPaletteProps {
  /** Which section of the page tree a kind belongs to, for its icon. */
  typeParents: ReadonlyMap<string, string | null>;
  open: boolean;
  onClose: () => void;
  auth: AuthContextState;
  snapshot: TemporalSnapshot;
  onSelectEntity: (idOrKey: string) => void;
  onSelectTopic: (slug: string) => void;
  readOnly?: boolean;
  onNavigate: (route: Route) => void;
  /** Left out for people who cannot ask for a page. */
  onAsk?: (words: string) => void;
}

interface PaletteItem {
  id: string;
  kind: "view" | "action" | "hit";
  label: string;
  subtitle?: string;
  badge?: string;
  hasConflict?: boolean;
  hit?: SearchHitDTO;
  run: () => void;
}

/** Search names a fact as "Page — some_key"; show the key in words. */
function hitTitle(title: string): string {
  return title.replace(/^My Note: /, "").replace(/ — ([a-z0-9]+(?:_[a-z0-9]+)*)$/, (_m, key: string) => `: ${humanizeInline(key)}`);
}

const HIT_KINDS: Record<string, string> = { knowledge_item: "Guide", memory: "My note", topic: "Topic" };
/** Results whose second line is written by people. For the others the server sends a system word. */
const OWN_WORDS: ReadonlySet<string> = new Set(["entity", "claim"]);

export function CommandPalette({
  open,
  onClose,
  auth,
  snapshot,
  onSelectEntity,
  onSelectTopic,
  onNavigate,
  onAsk,
  readOnly = false,
  typeParents,
}: CommandPaletteProps) {
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<SearchHitDTO[]>([]);
  const [loading, setLoading] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setHits([]);
    setActiveIndex(0);
    const id = window.setTimeout(() => inputRef.current?.focus(), 10);
    return () => window.clearTimeout(id);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const trimmed = query.trim();
    if (!trimmed) {
      setHits([]);
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    const timer = window.setTimeout(async () => {
      try {
        const res = await api.search(auth, {
          q: trimmed,
          as_of: snapshot.asOf,
          recorded_as_of: snapshot.recordedAsOf,
          limit: 20,
        });
        if (!cancelled) {
          setHits(res.hits || []);
          setActiveIndex(0);
        }
      } catch {
        if (!cancelled) setHits([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, 110);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [open, query, auth, snapshot]);

  const quickCommands = useMemo<PaletteItem[]>(() => {
    const go = (id: string, label: string, subtitle: string, route: Route): PaletteItem => ({
      id,
      kind: "view",
      label,
      subtitle,
      badge: "Go to",
      run: () => {
        onNavigate(route);
        onClose();
      },
    });
    const base: PaletteItem[] = [
      go("cmd-home", "Home", "Every page", { name: "home" }),
      go("cmd-topics", "Topics", "Browse by topic", { name: "topics" }),
      go("cmd-graph", "Graph", "How pages relate", { name: "graph" }),
      ...(readOnly
        ? []
        : [
        go("cmd-inbox", "Inbox", "Decisions waiting for you", { name: "inbox" }),
        go("cmd-layers", "Rules", "What your assistant follows", { name: "layers" }),
        go("cmd-context", "My notes", "Private to you", { name: "context" }),
      ]),
    ];

    const q = query.trim().toLowerCase();
    if (!q) return base;
    return base.filter(
      (c) =>
        c.label.toLowerCase().includes(q) ||
        (c.subtitle && c.subtitle.toLowerCase().includes(q)),
    );
  }, [query, onNavigate, onClose]);

  const items = useMemo<PaletteItem[]>(() => {
    const hitItems: PaletteItem[] = hits.map((hit) => ({
      id: `hit-${hit.kind}-${hit.id}`,
      kind: "hit",
      label: hitTitle(hit.title),
      subtitle: OWN_WORDS.has(hit.kind) && hit.subtitle && !hit.subtitle.includes(":") ? plainText(hit.subtitle) : undefined,
      badge: HIT_KINDS[hit.kind] ?? (hit.entity_type ? typeLabel(hit.entity_type) : humanize(hit.kind)),
      hasConflict: hit.has_conflict,
      hit,
      run: () => {
        if (hit.kind === "topic") {
          onSelectTopic(hit.canonical_key || hit.id.replace(/^topic:/, ""));
        } else if (hit.kind === "memory") {
          onNavigate({ name: "context" });
        } else if (hit.kind === "knowledge_item") {
          onNavigate({ name: "guide", id: hit.id });
        } else {
          onSelectEntity(hit.canonical_key || hit.id);
        }
        onClose();
      },
    }));
    return [...hitItems, ...quickCommands];
  }, [hits, quickCommands, onSelectEntity, onSelectTopic, onNavigate, onClose]);

  useEffect(() => {
    if (activeIndex >= items.length) {
      setActiveIndex(Math.max(0, items.length - 1));
    }
  }, [items.length, activeIndex]);

  if (!open) return null;

  const words = query.trim();
  const shared = hits.filter((h) => h.kind !== "memory");
  const cameUpShort = words.length > 2 && !loading && shared.every((h) => h.matched?.length);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      e.preventDefault();
      onClose();
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((prev) => (items.length === 0 ? 0 : (prev + 1) % items.length));
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((prev) =>
        items.length === 0 ? 0 : (prev - 1 + items.length) % items.length,
      );
      return;
    }
    if (e.key === "Enter" && items[activeIndex]) {
      e.preventDefault();
      items[activeIndex].run();
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 px-4 pt-[10vh]"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Search Context Lake"
        data-testid="cmdk-dialog"
        onKeyDown={handleKeyDown}
        className="w-full max-w-2xl overflow-hidden rounded-lg border border-line/[0.14] bg-obsidian-canvas shadow-xl"
      >
        <div className="flex items-center h-11 gap-2.5 border-b pl-4 pr-2">
          <Search className="h-4 w-4 shrink-0 text-ink-muted" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search pages, topics and your notes"
            aria-label="Search query"
            data-testid="cmdk-input"
            className="w-full bg-transparent text-sm text-ink-strong placeholder-ink-muted focus:outline-none"
          />
          {loading && (
            <span className="shrink-0 text-xs text-ink-muted">
              …
            </span>
          )}
          <button
            type="button"
            aria-label="Close search"
            onClick={onClose}
            className="btn-icon"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div
          role="listbox"
          aria-label="Search results"
          data-testid="cmdk-results"
          className="max-h-[56vh] overflow-y-auto p-1.5"
        >
          {items.length === 0 ? (
            <div className="px-3 py-8 text-center text-xs text-ink-muted">
              Nothing you can open matches. Try fewer or different words.
            </div>
          ) : (
            items.map((item, idx) => {
              const selected = idx === activeIndex;
              return (
                <div
                  key={item.id}
                  role="option"
                  tabIndex={-1}
                  aria-selected={selected}
                  data-testid={`cmdk-item-${idx}`}
                  onMouseEnter={() => setActiveIndex(idx)}
                  onClick={item.run}
                  className={`flex w-full cursor-pointer items-center justify-between min-h-8 gap-4 rounded-md px-2.5 py-1 text-left text-[13px] ${
                    selected
                      ? "bg-line/[0.06] text-ink-strong"
                      : "text-ink-primary hover:bg-line/[0.04]"
                  }`}
                >
                  <span className="flex min-w-0 items-center gap-2.5">
                    {item.kind === "view" ? (
                      <Compass className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                    ) : item.kind === "action" ? (
                      <Plus className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                    ) : item.hit?.kind === "topic" ? (
                      <Hash className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                    ) : item.hasConflict ? (
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-diag-conflict" />
                    ) : (
                      <SectionIcon id={item.hit?.entity_type ? sectionIdForType(item.hit.entity_type, typeParents) : ""} className="h-3.5 w-3.5 text-ink-muted" />
                    )}
                    <span className="flex min-w-0 flex-wrap items-baseline gap-x-2 sm:flex-nowrap">
                      <span className={`truncate font-medium text-ink-strong ${item.subtitle ? "max-w-full shrink-0 sm:max-w-[60%]" : ""}`}>{item.label}</span>
                      {item.hit?.matched?.length ? (
                        <span className="shrink-0 text-xs text-ink-secondary">Matches only: {item.hit.matched.join(", ")}</span>
                      ) : null}
                      {item.subtitle && <span className="min-w-0 truncate text-ink-secondary">{item.subtitle}</span>}
                    </span>
                  </span>

                  <span className="flex shrink-0 items-center gap-1.5">
                    {item.hasConflict && (
                      <span className="tag tag-bad">
                        Sources disagree
                      </span>
                    )}
                    {item.badge && (
                      <span className="text-xs text-ink-secondary">
                        {item.badge}
                      </span>
                    )}
                    {selected && (
                      <ArrowRight className="h-3 w-3 text-ink-secondary" />
                    )}
                  </span>
                </div>
              );
            })
          )}
        </div>

        {onAsk && cameUpShort && (
          <div className="flex items-center justify-between gap-3 border-t px-4 py-1.5 text-[13px] text-ink-secondary">
            <span>Is something missing from the wiki?</span>
            <button
              type="button"
              data-testid="cmdk-ask"
              className="btn btn-quiet btn-sm shrink-0"
              onClick={() => {
                onClose();
                onAsk(words);
              }}
            >
              Ask for a page
            </button>
          </div>
        )}

        <div className="flex items-center justify-between border-t px-4 py-1.5 text-xs text-ink-secondary">
          <span>↑ ↓ to move, Enter to open, Esc to close</span>
          <span className="tabular-nums">{pluralize(hits.length, "result")}</span>
        </div>
      </div>
    </div>
  );
}
