import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Maximize2, Minus, Pin, Plus, Search, X } from "lucide-react";
import { api, hierarchiesApi } from "../api/client";
import { bestGrouping, type ArrangeSettings, type Detail, type GroupBy, type LinkDetail, type Offset, type SceneGroup } from "../graph/arrange";
import { Stage, zoomLevel, type StageEvents, type Target } from "../graph/stage";
import { useScene } from "../graph/useScene";
import { humanizeInline, typeLabel } from "../utils/labels";
import { pluralize } from "../utils/platform";
import type { AuthContextState, GraphDirection, GraphLens, GraphNodeDTO, GraphResponseDTO, ImpactResponseDTO, TemporalSnapshot, TopicDTO } from "../types/api";
import { DISPLAY, DisplayMenu, FilterMenu, NO_FILTERS, type GraphDisplay, type GraphFilters } from "./GraphMenus";
import { GraphPanel } from "./GraphPanel";

interface GraphViewProps {
  auth: AuthContextState;
  snapshot: TemporalSnapshot;
  topics: TopicDTO[];
  lens: GraphLens;
  onChangeLens: (lens: GraphLens) => void;
  focusNodeId: string | null;
  focusDirection: GraphDirection;
  onChangeFocus: (nodeId: string | null, direction?: GraphDirection) => void;
  selectedEntityId: string | null;
  onSelectEntity: (idOrKey: string) => void;
  dataEpoch: number;
}

const LENSES: Array<[GraphLens, string]> = [
  ["topic", "All pages"],
  ["fund_hierarchy", "Funds"],
  ["issuer", "Companies"],
  ["app", "Systems"],
  ["skill", "Skills"],
  ["project", "Projects"],
];

/** Up to this many, every page or link shows from the start; beyond it, the ones that matter most. */
const SHOW_ALL_PAGES = 150;
const SHOW_ALL_LINKS = 300;
/** Pages brought out of their groups because they match a search or link to the page in focus. */
const MOST_BROUGHT_OUT = 150;

const LOOK_KEY = "ecl:graph-look:v1";
const MOVED_KEY = "ecl:graph-moved:v1";

/** What the reader chose, kept in this browser. A missing choice is made from the graph's size and topics. */
interface Look {
  detail?: Detail;
  links?: LinkDetail;
  groupBy?: GroupBy;
  panel?: boolean;
  display: GraphDisplay;
}
interface Moved {
  pages: Record<string, Offset>;
  groups: Record<string, Offset>;
}
const NOT_MOVED: Moved = { pages: {}, groups: {} };

function read<T extends object>(key: string, fallback: T): T {
  try {
    return { ...fallback, ...(JSON.parse(window.localStorage.getItem(key) ?? "{}") as Partial<T>) };
  } catch {
    return fallback;
  }
}

function keep(key: string, value: object): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // A full or blocked store only means the choice is not remembered
  }
}

function useDark(): boolean {
  const now = () => document.documentElement.dataset.theme !== "light";
  const [dark, setDark] = useState(now);
  useEffect(() => {
    const watch = new MutationObserver(() => setDark(now()));
    watch.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => watch.disconnect();
  }, []);
  return dark;
}

export function GraphView({ auth, snapshot, topics, lens, onChangeLens, focusNodeId, focusDirection, onChangeFocus, selectedEntityId, onSelectEntity, dataEpoch }: GraphViewProps) {
  const [graph, setGraph] = useState<GraphResponseDTO | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");
  const [names, setNames] = useState<Record<string, string>>({});

  const [look, setLook] = useState<Look>(() => read<Look>(LOOK_KEY, { display: DISPLAY }));
  const [moved, setMoved] = useState<Record<string, Moved>>(() => read(MOVED_KEY, {}));
  const [overrides, setOverrides] = useState<Record<string, Detail>>({});
  const [filters, setFilters] = useState<GraphFilters>(NO_FILTERS);
  const [query, setQuery] = useState("");
  const [onlyMatches, setOnlyMatches] = useState(false);
  const [nearby, setNearby] = useState<0 | 1 | 2>(0);
  const [impact, setImpact] = useState<ImpactResponseDTO | null>(null);
  const [menu, setMenu] = useState<"filter" | "display" | null>(null);
  const [context, setContext] = useState<{ node: GraphNodeDTO; x: number; y: number } | null>(null);

  const [hovered, setHovered] = useState<{ label: string; node: GraphNodeDTO | null; count: number } | null>(null);
  const [targets, setTargets] = useState<Target[]>([]);
  const [scale, setScale] = useState(1);
  const [width, setWidth] = useState(1000);
  const dark = useDark();

  const bar = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const stage = useRef<Stage | null>(null);
  /** What to bring into view once the next picture is ready; null leaves the view alone. */
  const fitNext = useRef<{ group?: string } | "focus" | null>({});

  const changeLook = (part: Partial<Look>) => {
    setLook((was) => {
      const next = { ...was, ...part };
      keep(LOOK_KEY, next);
      return next;
    });
  };
  const display = useMemo(() => {
    const still = typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const chosen = { ...DISPLAY, ...look.display };
    return { ...chosen, motion: chosen.motion && !still };
  }, [look.display]);

  // -- data --------------------------------------------------------------------------------------------------

  const centre = nearby && focusNodeId ? focusNodeId : undefined;
  const direction = centre ? focusDirection : "both";
  useEffect(() => {
    let current = true;
    setState("loading");
    setImpact(null);
    api
      .getGraph(auth, {
        lens,
        focus_id: centre,
        hops: nearby || 2,
        direction,
        topic: filters.topic || undefined,
        as_of: snapshot.asOf,
        recorded_as_of: snapshot.recordedAsOf,
        domain_nature: filters.domain_nature || undefined,
        epistemic_temporal: filters.epistemic_temporal || undefined,
        modality: filters.modality || undefined,
        ingestion_channel: filters.ingestion_channel || undefined,
      })
      .then((res) => {
        if (!current) return;
        fitNext.current = focusNodeId && !centre ? "focus" : {};
        setGraph(res);
        setState("ready");
      })
      .catch(() => {
        if (!current) return;
        setGraph(null);
        setState("failed");
      });
    return () => {
      current = false;
    };
    // focusNodeId matters only through `centre`: moving the focus does not fetch the whole graph again
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auth, lens, centre, nearby, direction, filters.topic, filters.domain_nature, filters.epistemic_temporal, filters.modality, filters.ingestion_channel, snapshot, dataEpoch]);

  useEffect(() => {
    let current = true;
    hierarchiesApi
      .list(auth)
      .then((res) => current && setNames(Object.fromEntries(res.hierarchies.map((h) => [h.id, h.label]))))
      .catch(() => {}); // the names are only for the menu; the topics themselves come with the page
    return () => {
      current = false;
    };
  }, [auth, dataEpoch]);

  const input = useMemo(
    () => ({
      nodes: graph?.nodes ?? [],
      edges: graph?.edges ?? [],
      topics: topics.map((t) => ({ id: t.topic_id, slug: t.slug, label: t.pref_label, parent: t.broader_topic_id ?? null, hierarchy: t.hierarchy ?? "topics" })),
    }),
    [graph, topics],
  );
  const hierarchies = useMemo(() => {
    const used = new Set(input.nodes.flatMap((n) => n.topics));
    const ids = [...new Set(input.topics.filter((t) => used.has(t.slug)).map((t) => t.hierarchy))];
    return ids.map((id) => ({ id, label: names[id] ?? (id === "topics" ? "Topics" : typeLabel(id)) }));
  }, [input, names]);

  const best = useMemo(() => bestGrouping(input), [input]);
  const known = (by: GroupBy | undefined) => by === "links" || by === "kind" || hierarchies.some((h) => h.id === by);
  const groupBy = known(look.groupBy) ? look.groupBy! : best;
  const detail = look.detail ?? (input.nodes.length <= SHOW_ALL_PAGES ? "all" : "key");
  const links = look.links ?? (input.edges.length <= SHOW_ALL_LINKS ? "all" : "main");

  // -- what shows ----------------------------------------------------------------------------------------------

  const text = query.trim().toLowerCase();
  const matches = useMemo(() => {
    if (!text) return null;
    const hit = (n: GraphNodeDTO) => n.label.toLowerCase().includes(text) || n.canonical_key.toLowerCase().includes(text) || typeLabel(n.entity_type).toLowerCase().includes(text) || n.topics.some((t) => t.includes(text));
    return input.nodes.filter(hit).map((n) => n.id);
  }, [text, input]);
  const matched = useMemo(() => (matches ? new Set(matches) : null), [matches]);

  const hidden = useMemo(() => {
    const drop = (n: GraphNodeDTO) =>
      (filters.kind && n.entity_type !== filters.kind) ||
      (filters.coverage && n.coverage_status !== filters.coverage) ||
      (filters.conflictsOnly && !n.has_conflict) ||
      (!display.unlinked && n.is_orphan) ||
      (onlyMatches && matched && !matched.has(n.id));
    return input.nodes.filter(drop).map((n) => n.id);
  }, [input, filters.kind, filters.coverage, filters.conflictsOnly, display.unlinked, onlyMatches, matched]);

  const beside = useMemo(() => {
    if (!focusNodeId) return [];
    const ids = new Set([focusNodeId]);
    for (const e of input.edges) {
      if (e.source === focusNodeId) ids.add(e.target);
      if (e.target === focusNodeId) ids.add(e.source);
    }
    return [...ids].slice(0, MOST_BROUGHT_OUT);
  }, [focusNodeId, input]);

  const place = `${lens} ${groupBy}`;
  const pins = moved[place] ?? NOT_MOVED;
  const settings: ArrangeSettings = useMemo(
    () => ({
      groupBy,
      detail,
      overrides,
      hidden,
      show: [...beside, ...(matches ?? []).slice(0, MOST_BROUGHT_OUT), ...(impact?.nodes ?? []).slice(0, MOST_BROUGHT_OUT).map((n) => n.id)],
      spacing: display.spacing,
      pinnedPages: pins.pages,
      pinnedGroups: pins.groups,
    }),
    [groupBy, detail, overrides, hidden, beside, matches, impact, display.spacing, pins],
  );
  const { scene, input: shownInput, pending } = useScene(input, settings);

  const move = (change: (was: Moved) => Moved) =>
    setMoved((was) => {
      const next = { ...was, [place]: change(was[place] ?? NOT_MOVED) };
      keep(MOVED_KEY, next);
      return next;
    });

  const toggleGroup = (group: SceneGroup) => {
    const open = group.shown < group.count;
    fitNext.current = open ? { group: group.id } : {};
    setOverrides((was) => ({ ...was, [group.id]: open ? "all" : "groups" }));
  };
  const chooseDetail = (next: Detail) => {
    fitNext.current = {};
    setOverrides({});
    changeLook({ detail: next });
  };

  // -- the stage -------------------------------------------------------------------------------------------------

  const events = useRef<StageEvents>(null!);
  events.current = {
    onHover: (hit) => {
      if (!hit || hit.kind === "name") return setHovered(null);
      const node = hit.item.page >= 0 ? shownInput.nodes[hit.item.page] : null;
      setHovered({ label: node?.label ?? scene.groups[hit.item.group].label, node, count: hit.item.count });
    },
    onOpenPage: (node) => {
      onChangeFocus(node.id, focusDirection);
      onSelectEntity(node.canonical_key || node.id);
    },
    onOpenGroup: (id) => {
      fitNext.current = { group: id };
      setOverrides((was) => ({ ...was, [id]: detail === "groups" && !was[id] && (scene.groups.find((g) => g.id === id)?.count ?? 0) > 60 ? "key" : "all" }));
    },
    onMenu: (node, x, y) => setContext({ node, x, y }),
    onMovePage: (id, offset) => move((was) => ({ ...was, pages: { ...was.pages, [id]: offset } })),
    onMoveGroup: (id, offset) => move((was) => ({ ...was, groups: { ...was.groups, [id]: offset } })),
    onUnpin: (id) =>
      move((was) => {
        const pages = { ...was.pages };
        delete pages[id];
        return { ...was, pages };
      }),
    onZoom: setScale,
    onRest: () => setTargets(stage.current?.targets(250) ?? []),
    linkText: (edge) => humanizeInline(edge.label),
  };
  useEffect(() => {
    // One stage for the life of the screen; it always calls the latest handlers
    const latest = new Proxy({} as StageEvents, { get: (_, name) => (...args: unknown[]) => (events.current[name as keyof StageEvents] as (...a: unknown[]) => unknown)(...args) });
    const made = new Stage(canvas.current!, box.current!, latest);
    stage.current = made;
    const size = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    size.observe(box.current!);
    return () => {
      size.disconnect();
      made.destroy();
      stage.current = null;
    };
  }, []);

  const panel = look.panel ?? width >= 760;
  useEffect(() => {
    stage.current?.setInsets({ left: panel ? 250 : 0, top: focusNodeId ? 40 : 0, right: 0, bottom: 0 });
  }, [panel, focusNodeId]);

  useEffect(() => {
    stage.current?.setLook({ links, names: display.names, areas: display.areas, motion: display.motion });
  }, [links, display.names, display.areas, display.motion]);

  const fitFocus = useCallback(() => {
    const ids = impact ? [impact.root_node_id, ...impact.nodes.map((n) => n.id)] : beside;
    stage.current?.fit(ids);
  }, [impact, beside]);

  useEffect(() => {
    const next = fitNext.current;
    stage.current?.setScene(scene, shownInput.nodes, shownInput.edges, next === "focus" ? {} : (next ?? false));
    if (next === "focus") fitFocus();
    if (scene.items.length > 0 && !pending) fitNext.current = null;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scene]);

  useEffect(() => {
    stage.current?.setFocus({
      page: focusNodeId,
      direction: focusDirection,
      matches: matched,
      impact: impact ? { pages: new Set(impact.nodes.map((n) => n.id)), edges: new Set(impact.edges.map((e) => e.id)) } : null,
      selected: selectedEntityId,
    });
  }, [scene, focusNodeId, focusDirection, matched, impact, selectedEntityId]);

  useEffect(() => {
    if (focusNodeId && !nearby) fitFocus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusNodeId, focusDirection, impact]);

  // -- focus -------------------------------------------------------------------------------------------------------

  const focused = useMemo(() => input.nodes.find((n) => n.id === focusNodeId) ?? null, [input, focusNodeId]);
  const follow = (id: string, way: GraphDirection) => {
    setImpact(null);
    onChangeFocus(id, way);
  };
  const clearFocus = () => {
    setImpact(null);
    setNearby(0);
    onChangeFocus(null, "both");
    stage.current?.fit();
  };
  const showImpact = async (id: string) => {
    try {
      const res = await api.getImpact(auth, id, { max_depth: 4, as_of: snapshot.asOf, recorded_as_of: snapshot.recordedAsOf });
      onChangeFocus(id, "in");
      setImpact(res);
    } catch {
      setImpact(null);
    }
  };

  useEffect(() => {
    const down = (e: MouseEvent) => {
      if (!bar.current?.contains(e.target as Node)) setMenu(null);
      setContext(null);
    };
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setMenu(null);
      setContext(null);
    };
    document.addEventListener("mousedown", down);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("mousedown", down);
      document.removeEventListener("keydown", key);
    };
  }, []);

  const marks = useMemo(
    () => ({
      conflict: input.nodes.some((n) => n.has_conflict),
      privateSide: input.nodes.some((n) => n.wall_side === "private_side"),
      unlinked: display.unlinked && input.nodes.some((n) => n.is_orphan),
    }),
    [input, display.unlinked],
  );
  const kinds = useMemo(() => [...new Set(input.nodes.map((n) => n.entity_type))].sort((a, b) => typeLabel(a).localeCompare(typeLabel(b))), [input]);
  const coverages = useMemo(() => [...new Set(input.nodes.flatMap((n) => n.coverage_status || []))].sort(), [input]);
  const shownPages = scene.groups.reduce((sum, g) => sum + g.shown, 0);
  const shownLinks = useMemo(() => (links === "none" ? 0 : scene.links.reduce((sum, l) => sum + (links === "all" || l.main ? 1 : 0), 0)), [scene, links]);
  const pinned = Object.keys(pins.pages).length + Object.keys(pins.groups).length > 0;
  const following = impact ? "impact" : !focused ? "none" : focusDirection === "in" ? "reverse" : focusDirection === "out" ? "forward" : "both";
  const empty = state === "ready" && scene.pages === 0 && !pending;

  return (
    <div data-testid="graph-view" className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-obsidian-canvas">
      <div ref={bar} data-testid="graph-control-bar" className="relative z-30 flex h-10 shrink-0 items-center justify-between gap-2 border-b border-line/[0.08] bg-obsidian-surface px-3">
        <div role="tablist" aria-label="Which pages" className="flex items-center gap-0.5 overflow-x-auto">
          {LENSES.map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={lens === id}
              data-testid={`graph-lens-${id}`}
              onClick={() => {
                onChangeLens(id);
                setImpact(null);
                setOverrides({});
                if (focusNodeId) clearFocus();
              }}
              className={`shrink-0 rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${lens === id ? "bg-obsidian-elevated text-ink-strong" : "text-ink-secondary hover:bg-line/[0.04] hover:text-ink-strong"}`}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <form
            className="relative flex items-center"
            onSubmit={(e) => {
              e.preventDefault();
              if (matches?.length) stage.current?.fit(matches.slice(0, MOST_BROUGHT_OUT));
            }}
          >
            <Search className="pointer-events-none absolute left-2 h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Find a page"
              aria-label="Find a page in the graph. Press Enter to go to it."
              data-testid="graph-search-input"
              className="h-7 w-32 rounded-l-md border border-line/[0.08] bg-obsidian-canvas pl-7 pr-2 text-xs text-ink-strong placeholder-ink-muted focus:border-line/[0.2] focus:outline-none xl:w-40"
            />
            <button
              type="button"
              data-testid="graph-isolate-toggle"
              aria-pressed={onlyMatches}
              onClick={() => {
                fitNext.current = {};
                setOnlyMatches(!onlyMatches);
              }}
              className={`h-7 rounded-r-md border border-l-0 px-2 text-[11px] font-medium transition-colors ${onlyMatches ? "border-line/[0.2] bg-accent text-accent-ink" : "border-line/[0.08] bg-obsidian-elevated text-ink-secondary hover:text-ink-strong"}`}
            >
              Only matches
            </button>
          </form>
          <FilterMenu
            open={menu === "filter"}
            onOpen={(open) => setMenu(open ? "filter" : null)}
            filters={filters}
            onChange={(next) => {
              fitNext.current = {};
              setFilters(next);
            }}
            kinds={kinds}
            coverages={coverages}
            topics={topics}
          />
          <DisplayMenu
            open={menu === "display"}
            onOpen={(open) => setMenu(open ? "display" : null)}
            display={{ ...DISPLAY, ...look.display }}
            onChange={(next) => {
              if (next.spacing !== display.spacing || next.unlinked !== display.unlinked) fitNext.current = {};
              changeLook({ display: next });
            }}
            moved={pinned}
            onPutBack={() => move(() => NOT_MOVED)}
          />
        </div>
      </div>

      <div data-testid="graph-viewport" data-lod={zoomLevel(scale)} data-direction-focus={following} data-pages-shown={shownPages} data-pending={pending || state === "loading"} className="relative min-h-0 flex-1 overflow-hidden bg-obsidian-canvas">
        <div ref={box} role="group" aria-label="Graph of pages and the links between them" className="absolute inset-0 cursor-grab touch-none select-none">
          <canvas ref={canvas} data-testid="graph-canvas" aria-hidden="true" className="absolute inset-0 h-full w-full" />
          {/* The canvas cannot be tabbed through or read aloud, so each page big enough to see also has a clear button over it */}
          {targets.map((t) => {
            const item = scene.items[t.index];
            if (item?.id !== t.id) return null;
            const node = item.page >= 0 ? shownInput.nodes[item.page] : null;
            const group = scene.groups[item.group];
            const linksTo = node ? node.degree_in + node.degree_out : 0;
            return (
              <button
                key={t.id}
                type="button"
                aria-label={node ? `${node.label}, ${typeLabel(node.entity_type)}, ${pluralize(linksTo, "link")}${node.has_conflict ? ", facts that disagree" : ""}` : `Show ${pluralize(item.count, "more page")} in ${group.label}`}
                data-testid={node ? `graph-node-${t.id}` : `graph-bubble-${group.id}`}
                data-canonical-key={node?.canonical_key}
                data-node-spotlight={t.tier}
                data-node-orphan={node?.is_orphan ? "true" : "false"}
                data-node-pinned={item.pinned ? "true" : "false"}
                data-node-conflict={node?.has_conflict ? "true" : "false"}
                style={{ left: t.x - t.size / 2, top: t.y - t.size / 2, width: t.size, height: t.size }}
                className="absolute cursor-[inherit] rounded-full bg-transparent"
                onFocus={(e) => {
                  if (!e.currentTarget.matches(":focus-visible")) return;
                  stage.current?.reveal(t.id);
                  stage.current?.hoverPage(t.id);
                }}
                onBlur={() => stage.current?.hoverPage(null)}
                onClick={(e) => {
                  if (e.detail !== 0) return; // the stage handles the pointer; this is Enter, Space or a screen reader
                  if (node) events.current.onOpenPage(node);
                  else events.current.onOpenGroup(group.id);
                }}
              />
            );
          })}
        </div>

        <GraphPanel
          scene={scene}
          dark={dark}
          detail={detail}
          links={links}
          groupBy={groupBy}
          hierarchies={hierarchies}
          marks={marks}
          open={panel}
          onOpen={(open) => changeLook({ panel: open })}
          onDetail={chooseDetail}
          onLinks={(next) => changeLook({ links: next })}
          onGroupBy={(by) => {
            fitNext.current = {};
            setOverrides({});
            changeLook({ groupBy: by });
          }}
          onToggleGroup={toggleGroup}
          onGoToGroup={(id) => stage.current?.fit(id)}
        />

        {focused && (
          <div
            data-testid="graph-focus-pill"
            style={{ left: panel ? 262 : 170 }}
            className="absolute right-3 top-3 z-20 mx-auto flex w-fit max-w-[calc(100%-280px)] items-center gap-0.5 overflow-x-auto whitespace-nowrap rounded-full border border-line/[0.14] bg-obsidian-surface px-2.5 py-1 text-xs shadow-lg"
          >
            <span className="max-w-[180px] truncate pr-1.5 font-medium text-ink-strong">{focused.label}</span>
            {(
              [
                ["in", "focus-dir-reverse", "← Links here", "bg-diag-upstream/20 text-diag-upstream"],
                ["both", "focus-dir-both", "Both", "bg-obsidian-elevated text-ink-strong"],
                ["out", "focus-dir-forward", "Links from here →", "bg-diag-downstream/20 text-diag-downstream-soft"],
              ] as const
            ).map(([way, id, label, on]) => (
              <PillButton key={way} id={id} on={!impact && focusDirection === way ? on : null} onClick={() => follow(focused.id, way)}>
                {label}
              </PillButton>
            ))}
            <PillButton id="focus-impact-bfs" on={impact ? "bg-accent text-accent-ink" : null} onClick={() => void showImpact(focused.id)}>
              All that relies on it
            </PillButton>
            <span aria-hidden="true" className="mx-1 h-4 w-px bg-line/20" />
            <PillButton id="graph-nearby" on={nearby ? "bg-obsidian-elevated text-ink-strong" : null} onClick={() => setNearby(nearby ? 0 : 1)}>
              Only nearby
            </PillButton>
            {nearby > 0 &&
              ([1, 2] as const).map((steps) => (
                <PillButton key={steps} id={`graph-hops-${steps}`} on={nearby === steps ? "bg-obsidian-elevated text-ink-strong" : null} onClick={() => setNearby(steps)}>
                  {pluralize(steps, "step")}
                </PillButton>
              ))}
            <button type="button" data-testid="focus-clear-btn" aria-label="Clear the focus" onClick={clearFocus} className="inline-flex min-h-6 min-w-6 shrink-0 items-center justify-center rounded-full text-ink-muted hover:bg-line/[0.08] hover:text-ink-strong">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {(state === "failed" || empty) && (
          <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center">
            <p role="status" className="rounded-lg border border-line/[0.1] bg-obsidian-surface px-4 py-3 text-[13px] text-ink-primary">
              {state === "failed" ? "The graph could not be loaded. Try again in a moment." : "No pages match these filters."}
            </p>
          </div>
        )}

        {context && (
          <div
            role="menu"
            data-testid="graph-context-menu"
            style={{ left: context.x, top: context.y }}
            ref={(el) => {
              // Keep it inside the graph
              const area = el?.parentElement?.getBoundingClientRect();
              if (!el || !area) return;
              el.style.left = `${Math.max(4, Math.min(context.x, area.width - el.offsetWidth - 8))}px`;
              el.style.top = `${Math.max(4, Math.min(context.y, area.height - el.offsetHeight - 8))}px`;
            }}
            onMouseDown={(e) => e.stopPropagation()}
            className="absolute z-40 w-56 rounded-lg border border-line/[0.12] bg-obsidian-surface p-1 text-xs shadow-2xl"
          >
            <div className="truncate border-b border-line/[0.08] px-2.5 py-1.5 font-medium text-ink-strong">{context.node.label}</div>
            {(
              [
                ["ctx-open", "Open the page", () => events.current.onOpenPage(context.node)],
                ["ctx-focus", "Focus on this page", () => follow(context.node.id, "both")],
                [
                  "ctx-nearby",
                  "Show only pages nearby",
                  () => {
                    follow(context.node.id, "both");
                    setNearby(1);
                  },
                ],
                ["ctx-impact-bfs", "Show all that relies on it", () => void showImpact(context.node.id)],
              ] as Array<[string, string, () => void]>
            ).map(([id, label, run]) => (
              <button
                key={id}
                type="button"
                role="menuitem"
                data-testid={id}
                onClick={() => {
                  setContext(null);
                  run();
                }}
                className="flex min-h-7 w-full items-center rounded px-2.5 text-left text-ink-primary hover:bg-line/[0.06]"
              >
                {label}
              </button>
            ))}
            {pins.pages[context.node.id] && (
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  events.current.onUnpin(context.node.id);
                  setContext(null);
                }}
                className="flex min-h-7 w-full items-center gap-1.5 rounded px-2.5 text-left text-ink-primary hover:bg-line/[0.06]"
              >
                <Pin className="h-3 w-3 text-ink-secondary" aria-hidden="true" /> Put back in its place
              </button>
            )}
          </div>
        )}

        <div className="pointer-events-none absolute bottom-3 left-3 z-10 max-w-[60%]">
          {hovered ? (
            <div data-testid="graph-hover-readout" className="rounded-lg border border-line/[0.12] bg-obsidian-surface px-3 py-2 text-xs shadow-lg">
              <div className="font-medium text-ink-strong">{hovered.label}</div>
              {hovered.node ? (
                <div className="mt-0.5 flex flex-wrap items-center gap-x-2 tabular-nums text-ink-secondary">
                  <span>{typeLabel(hovered.node.entity_type)}</span>
                  <span className="text-diag-upstream">{pluralize(hovered.node.degree_in, "page links here", "links here")}</span>
                  <span className="text-diag-downstream-soft">{pluralize(hovered.node.degree_out, "link from here", "links from here")}</span>
                  {hovered.node.has_conflict && <span className="text-diag-conflict-soft">{pluralize(hovered.node.open_conflict_count || 1, "disagreement")}</span>}
                </div>
              ) : (
                <div className="mt-0.5 text-ink-secondary">{pluralize(hovered.count, "page")} folded away. Click to show.</div>
              )}
            </div>
          ) : (
            <div data-testid="graph-stats" className="flex items-center gap-3 rounded-md border border-line/[0.08] bg-obsidian-surface px-2.5 py-1 text-xs tabular-nums text-ink-secondary">
              <span>
                {shownPages > 0 && shownPages < scene.pages ? `${shownPages.toLocaleString("en-GB")} of ` : ""}
                {scene.pages.toLocaleString("en-GB")} {scene.pages === 1 ? "page" : "pages"}
                {shownPages === 0 && scene.groups.length > 0 ? ` in ${pluralize(scene.groups.length, "group")}` : ""}
              </span>
              <span>
                {shownLinks.toLocaleString("en-GB")} {shownLinks === 1 ? "link" : "links"}
              </span>
              {matches && <span className="text-ink-strong">{pluralize(matches.length, "match", "matches")}</span>}
              {(pending || state === "loading") && <span data-testid="graph-layout-pending">Arranging…</span>}
            </div>
          )}
        </div>

        <div className="absolute bottom-3 right-3 z-10 flex items-center gap-1 rounded-md border border-line/[0.08] bg-obsidian-surface p-1">
          <ZoomButton id="graph-zoom-out" label="Zoom out" onClick={() => stage.current?.zoomBy(0.75)}>
            <Minus className="h-3.5 w-3.5" />
          </ZoomButton>
          <span data-testid="graph-zoom-pct" className="min-w-[42px] text-center text-[11px] tabular-nums text-ink-primary">
            {Math.round(scale * 100)}%
          </span>
          <ZoomButton id="graph-zoom-in" label="Zoom in" onClick={() => stage.current?.zoomBy(1.33)}>
            <Plus className="h-3.5 w-3.5" />
          </ZoomButton>
          <ZoomButton id="graph-zoom-fit" label="Fit the whole graph in view" onClick={() => stage.current?.fit()}>
            <Maximize2 className="h-3.5 w-3.5" />
          </ZoomButton>
        </div>
      </div>
    </div>
  );
}

function PillButton({ id, on, onClick, children }: { id: string; on: string | null; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" data-testid={id} aria-pressed={on !== null} onClick={onClick} className={`min-h-6 shrink-0 rounded-full px-2 text-[11px] font-medium transition-colors ${on ?? "text-ink-secondary hover:text-ink-strong"}`}>
      {children}
    </button>
  );
}

function ZoomButton({ id, label, onClick, children }: { id: string; label: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" aria-label={label} title={label} data-testid={id} onClick={onClick} className="inline-flex min-h-6 min-w-6 items-center justify-center rounded text-ink-secondary hover:bg-line/[0.06] hover:text-ink-strong">
      {children}
    </button>
  );
}
