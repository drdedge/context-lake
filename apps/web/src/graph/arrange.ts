import {
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type SimulationLinkDatum,
  type SimulationNodeDatum,
} from "d3-force";
import Graph from "graphology";
import louvain from "graphology-communities-louvain";
import type { GraphEdgeDTO, GraphNodeDTO } from "../types/api";
import { typeLabel } from "../utils/labels";

/**
 * Works out what the Graph screen draws: which group each page is in, which pages and links show at the
 * chosen level of detail, and where everything goes. The same input always gives the same picture.
 */

/** groups: one bubble per group. key: the most linked pages of each group. all: every page. */
export type Detail = "groups" | "key" | "all";
export type LinkDetail = "none" | "main" | "all";
export interface Offset {
  x: number;
  y: number;
}

/** "links" groups pages that link to each other; "kind" by kind of page; anything else is a topic hierarchy's id. */
export type GroupBy = string;

/** The parts of a topic that decide its group. */
export interface GroupTopic {
  id: string;
  slug: string;
  label: string;
  parent: string | null;
  hierarchy: string;
}

export interface ArrangeInput {
  nodes: GraphNodeDTO[];
  edges: GraphEdgeDTO[];
  topics: GroupTopic[];
}

export interface ArrangeSettings {
  groupBy: GroupBy;
  detail: Detail;
  /** Groups the reader opened or closed by hand, over the general level of detail. */
  overrides: Record<string, Detail>;
  /** Pages to leave out: filtered away, or without links when those are hidden. */
  hidden: string[];
  /** Pages that show at any level of detail: the one in focus, those it links to, search matches. */
  show: string[];
  spacing: number;
  /** Pages the reader moved, from their group's centre; and groups, from the middle of the graph. */
  pinnedPages: Record<string, Offset>;
  pinnedGroups: Record<string, Offset>;
}

export interface SceneGroup {
  id: string;
  label: string;
  /** Pages in the group that are not filtered away. */
  count: number;
  /** How many of them show. */
  shown: number;
  detail: Detail;
  /** Place in the colour order. Stays the same whatever is filtered. */
  colour: number;
  x: number;
  y: number;
  r: number;
}

export interface SceneItem {
  /** A page's id, or "group:<id>" for the bubble that stands for a group's other pages. */
  id: string;
  /** Index into the input's nodes, or -1 for a bubble. */
  page: number;
  group: number;
  /** Pages a bubble stands for. */
  count: number;
  x: number;
  y: number;
  r: number;
  pinned: boolean;
}

export interface SceneLink {
  source: number;
  target: number;
  /** Links between pages that this line stands for. */
  count: number;
  /** It stands for links in both directions. */
  both: boolean;
  main: boolean;
  /** The one link it stands for joins facts that disagree. */
  conflict: boolean;
  /** Index into the input's edges when it stands for exactly one. */
  edge: number;
}

export interface Scene {
  groups: SceneGroup[];
  items: SceneItem[];
  links: SceneLink[];
  pages: number;
}

export const KEY_PAGES = 6;
/** More groups than this are unreadable, so the smallest are joined into one. */
export const MAX_GROUPS = 40;
const NO_GROUP = "none";
const SMALL_GROUPS = "small";
const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));

const compare = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);

interface Grouping {
  ids: string[];
  labels: string[];
  /** Group index of each page. */
  of: Int32Array;
}

/** The hierarchy that files the most pages, if it says something useful; otherwise pages that link to each other. */
export function bestGrouping(input: ArrangeInput): GroupBy {
  const hierarchyOf = new Map(input.topics.map((t) => [t.slug, t.hierarchy]));
  const filed = new Map<string, number>();
  for (const node of input.nodes) {
    for (const h of new Set(node.topics.map((slug) => hierarchyOf.get(slug)))) {
      if (h) filed.set(h, (filed.get(h) ?? 0) + 1);
    }
  }
  const best = [...filed].sort((a, b) => b[1] - a[1] || compare(a[0], b[0]))[0];
  if (!best || best[1] < input.nodes.length * 0.6) return "links";
  const groups = groupByTopic(input, best[0]);
  const used = new Set(groups.of);
  return used.size >= 3 && input.nodes.length / used.size >= 3 ? best[0] : "links";
}

/** One group per topic, using the deepest level that still leaves few enough groups of a useful size. */
function groupByTopic({ nodes, topics }: ArrangeInput, hierarchy: string): Grouping {
  const mine = topics.filter((t) => t.hierarchy === hierarchy);
  const byId = new Map(mine.map((t) => [t.id, t]));
  const paths = new Map<string, GroupTopic[]>();
  for (const topic of mine) {
    const path: GroupTopic[] = [];
    for (let at: GroupTopic | undefined = topic; at && !path.includes(at); at = at.parent ? byId.get(at.parent) : undefined) path.unshift(at);
    paths.set(topic.slug, path);
  }
  const at = (depth: number) => {
    const sizes = new Map<string, number>();
    const choices = nodes.map((node) => {
      const found = [...new Set(node.topics.flatMap((slug) => paths.get(slug)?.slice(0, depth).slice(-1) ?? []))];
      for (const t of found) sizes.set(t.id, (sizes.get(t.id) ?? 0) + 1);
      return found;
    });
    // A page under several topics goes with the biggest, which keeps groups few
    return choices.map((c) => c.sort((a, b) => sizes.get(b.id)! - sizes.get(a.id)! || compare(a.id, b.id))[0] ?? null);
  };
  let chosen = at(1);
  const deepest = Math.max(1, ...[...paths.values()].map((p) => p.length));
  for (let depth = 2; depth <= deepest; depth++) {
    const next = at(depth);
    const count = new Set(next.map((t) => t?.id)).size;
    const now = new Set(chosen.map((t) => t?.id)).size;
    if (now >= 3 && (count > 24 || nodes.length / count < 8)) break;
    chosen = next;
  }
  return collect(chosen.map((t) => (t ? [t.id, t.label] : [NO_GROUP, "No topic yet"])));
}

function groupByLinks({ nodes, edges }: ArrangeInput): Grouping {
  const graph = new Graph({ type: "undirected", multi: false });
  const order = nodes.map((n) => n.id).sort(compare);
  for (const id of order) graph.addNode(id);
  for (const e of [...edges].sort((a, b) => compare(a.id, b.id))) {
    if (e.source === e.target || !graph.hasNode(e.source) || !graph.hasNode(e.target)) continue;
    if (graph.hasEdge(e.source, e.target)) graph.updateEdgeAttribute(e.source, e.target, "weight", (w: number) => w + 1);
    else graph.addEdge(e.source, e.target, { weight: 1 });
  }
  if (graph.size === 0) return collect(nodes.map(() => [NO_GROUP, "No links"]));
  let seed = 7;
  const rng = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const found = louvain(graph, { getEdgeWeight: "weight", rng });
  // Named after the page with the most links, which is also what keeps the name steady
  const hub = new Map<number, GraphNodeDTO>();
  for (const node of nodes) {
    if (graph.degree(node.id) === 0) continue;
    const best = hub.get(found[node.id]);
    const lead = best ? graph.degree(node.id) - graph.degree(best.id) : 1;
    if (lead > 0 || (lead === 0 && compare(node.id, best!.id) < 0)) hub.set(found[node.id], node);
  }
  return collect(
    nodes.map((n) => {
      if (graph.degree(n.id) === 0) return [NO_GROUP, "No links"];
      const h = hub.get(found[n.id])!;
      return [`around:${h.id}`, h.label];
    }),
  );
}

/** Orders groups by size, so the largest take the first colours, and joins the smallest once there are too many. */
function collect(pairs: Array<[id: string, label: string]>): Grouping {
  const sizes = new Map<string, { label: string; size: number }>();
  for (const [id, label] of pairs) {
    const g = sizes.get(id);
    if (g) g.size++;
    else sizes.set(id, { label, size: 1 });
  }
  const last = (id: string) => (id === NO_GROUP ? 1 : 0);
  const order = [...sizes].sort((a, b) => last(a[0]) - last(b[0]) || b[1].size - a[1].size || compare(a[0], b[0]));
  const ids = order.map(([id]) => id);
  const labels = order.map(([, g]) => g.label);
  const index = new Map(ids.map((id, i) => [id, i]));
  if (ids.length > MAX_GROUPS) {
    const none = ids.includes(NO_GROUP);
    const kept = MAX_GROUPS - (none ? 2 : 1);
    const joined = ids.length - kept - (none ? 1 : 0);
    ids.slice(kept).forEach((id) => index.set(id, id === NO_GROUP ? kept + 1 : kept));
    ids.splice(kept, ids.length, SMALL_GROUPS, ...(none ? [NO_GROUP] : []));
    labels.splice(kept, joined, `${joined} smaller groups`);
  }
  return { ids, labels, of: Int32Array.from(pairs, ([id]) => index.get(id)!) };
}

interface Body extends SimulationNodeDatum {
  x: number;
  y: number;
  r: number;
}

/** Concentric turns by the golden angle: even spacing at any size, without a simulation. */
function sunflower(i: number, spacing: number, inner = 0): Offset {
  const r = Math.sqrt(inner * inner + (i + 0.5) * spacing * spacing);
  return { x: r * Math.cos(i * GOLDEN_ANGLE), y: r * Math.sin(i * GOLDEN_ANGLE) };
}

/** Places one group's items around its own centre: linked ones by force, the rest in rings outside them. */
function arrangeInside(radii: number[], links: Array<[number, number]>, gap: number, ticks: number): { at: Offset[]; r: number } {
  const linked = new Set(links.flat());
  const order = [...linked].sort((a, b) => radii[b] - radii[a] || a - b);
  const bodies: Body[] = order.map((i, rank) => ({ ...sunflower(rank, gap * 1.6), r: radii[i] }));
  const body = new Map(order.map((i, rank) => [i, bodies[rank]]));
  const n = bodies.length;
  if (n > 1) {
    const springs: SimulationLinkDatum<Body>[] = links.map(([a, b]) => ({ source: body.get(a)!, target: body.get(b)! }));
    forceSimulation(bodies)
      .force("link", forceLink<Body, SimulationLinkDatum<Body>>(springs).distance((l) => (l.source as Body).r + (l.target as Body).r + gap * 1.5))
      .force("charge", forceManyBody<Body>().strength(-gap * 5).distanceMax(gap * 12).theta(ticks < 200 ? 1.4 : 0.9))
      .force("collide", forceCollide<Body>((b) => b.r + gap / 2).iterations(ticks < 200 ? 1 : 2))
      .force("x", forceX<Body>(0).strength(0.06))
      .force("y", forceY<Body>(0).strength(0.08))
      .alphaDecay(1 - Math.pow(0.001, 1 / ticks))
      .stop()
      .tick(ticks);
  }
  const at: Offset[] = radii.map(() => ({ x: 0, y: 0 }));
  const cx = bodies.reduce((sum, b) => sum + b.x, 0) / (n || 1);
  const cy = bodies.reduce((sum, b) => sum + b.y, 0) / (n || 1);
  let core = 0;
  order.forEach((i, rank) => {
    at[i] = { x: bodies[rank].x - cx, y: bodies[rank].y - cy };
    core = Math.max(core, Math.hypot(at[i].x, at[i].y) + radii[i]);
  });
  let loose = 0;
  const widest = Math.max(0, ...radii.filter((_, i) => !linked.has(i)));
  radii.forEach((_, i) => {
    if (!linked.has(i)) at[i] = radii.length === 1 ? { x: 0, y: 0 } : sunflower(loose++, widest + gap * 0.9, core && core + gap / 2);
  });
  return { at, r: Math.max(...at.map((p, i) => Math.hypot(p.x, p.y) + radii[i])) };
}

/** Spreads the groups out: linked ones near each other, none overlapping, wider than tall like the screen. */
function arrangeGroups(radii: number[], weights: Map<string, number>, pins: Array<Offset | undefined>, gap: number): Offset[] {
  const mean = radii.reduce((a, b) => a + b, 0) / (radii.length || 1);
  const bodies: Body[] = radii.map((r, i) => {
    const p = sunflower(i, mean * 1.9 + gap);
    const pin = pins[i];
    return pin ? { ...pin, fx: pin.x, fy: pin.y, r } : { x: p.x * 1.3, y: p.y * 0.8, r };
  });
  const links = [...weights].map(([key, weight]) => {
    const [source, target] = key.split(" ").map(Number);
    return { source, target, weight };
  });
  const heaviest = Math.max(1, ...links.map((l) => l.weight));
  const simulation = forceSimulation(bodies)
    .force(
      "link",
      forceLink<Body, (typeof links)[number]>(links)
        .distance((l) => (l.source as unknown as Body).r + (l.target as unknown as Body).r + gap)
        .strength((l) => 0.05 + 0.35 * Math.sqrt(l.weight / heaviest)),
    )
    .force("charge", forceManyBody<Body>().strength((b) => -b.r * 1.5))
    .force("collide", forceCollide<Body>((b) => b.r + gap / 2).iterations(4))
    .force("x", forceX<Body>(0).strength(0.07))
    .force("y", forceY<Body>(0).strength(0.16))
    .alphaDecay(1 - Math.pow(0.001, 1 / 260))
    .stop();
  simulation.tick(260);
  // Whatever still overlaps is pushed apart
  simulation.force("link", null).force("charge", null).force("x", null).force("y", null);
  const settle = forceCollide<Body>((b) => b.r + gap / 2).strength(1).iterations(6);
  simulation.force("collide", settle).alpha(0.3).alphaDecay(0).velocityDecay(0.6).tick(80);
  return bodies.map((b) => ({ x: b.x, y: b.y }));
}

export function pageRadius(links: number): number {
  return Math.min(16, 4.5 + Math.sqrt(links) * 1.7);
}

export function bubbleRadius(count: number): number {
  return Math.min(150, 15 + Math.sqrt(count) * 4.2);
}

/** Keeps what it worked out for a graph, so opening one group or moving one page does not start again. */
export class Arranger {
  private insides = new Map<string, { key: string; found: ReturnType<typeof arrangeInside> }>();
  private groupings = new Map<GroupBy, Grouping>();
  private index: Map<string, number>;
  private ends: Array<[number, number]>;
  private degree: Int32Array;

  constructor(readonly input: ArrangeInput) {
    this.index = new Map(input.nodes.map((n, i) => [n.id, i]));
    this.ends = input.edges.map((e) => [this.index.get(e.source) ?? -1, this.index.get(e.target) ?? -1]);
    this.degree = new Int32Array(input.nodes.length);
    for (const [a, b] of this.ends) {
      if (a < 0 || b < 0 || a === b) continue;
      this.degree[a]++;
      this.degree[b]++;
    }
  }

  private grouping(by: GroupBy): Grouping {
    let found = this.groupings.get(by);
    if (!found) {
      const { input } = this;
      found =
        by === "links" ? groupByLinks(input)
        : by === "kind" ? collect(input.nodes.map((n) => [`kind:${n.entity_type}`, typeLabel(n.entity_type)]))
        : groupByTopic(input, by);
      this.groupings.set(by, found);
    }
    return found;
  }

  scene(settings: ArrangeSettings): Scene {
    const { nodes } = this.input;
    const grouping = this.grouping(settings.groupBy);
    const hidden = new Set(settings.hidden);
    const show = new Set(settings.show);
    const members: number[][] = grouping.ids.map(() => []);
    nodes.forEach((n, i) => {
      if (!hidden.has(n.id)) members[grouping.of[i]].push(i);
    });

    const items: SceneItem[] = [];
    const groups: SceneGroup[] = [];
    const itemOf = new Int32Array(nodes.length).fill(-1);
    grouping.ids.forEach((id, g) => {
      const mine = members[g];
      if (mine.length === 0) return;
      const chosen = settings.overrides[id] ?? settings.detail;
      mine.sort((a, b) => this.degree[b] - this.degree[a] || compare(nodes[a].id, nodes[b].id));
      const quota = chosen === "all" ? mine.length : chosen === "key" ? KEY_PAGES : 0;
      let seen = mine.filter((i, rank) => rank < quota || show.has(nodes[i].id));
      if (mine.length - seen.length === 1 && seen.length > 0) seen = mine; // a bubble for one page would hide it for nothing
      const group = groups.length;
      groups.push({ id, label: grouping.labels[g], count: mine.length, shown: seen.length, detail: seen.length === mine.length ? "all" : seen.length ? "key" : "groups", colour: g, x: 0, y: 0, r: 0 });
      for (const i of seen) {
        itemOf[i] = items.length;
        items.push({ id: nodes[i].id, page: i, group, count: 1, x: 0, y: 0, r: pageRadius(this.degree[i]), pinned: false });
      }
      const rest = mine.length - seen.length;
      if (rest > 0) {
        const bubble = items.length;
        for (const i of mine) if (itemOf[i] < 0) itemOf[i] = bubble;
        items.push({ id: `group:${id}`, page: -1, group, count: rest, x: 0, y: 0, r: seen.length ? 17 : bubbleRadius(rest), pinned: false });
      }
    });

    const links = this.links(itemOf, items);
    this.place(settings, groups, items, links);
    return { groups, items, links, pages: groups.reduce((sum, g) => sum + g.count, 0) };
  }

  /** One line per pair of items, marked as main when it is among the few that show how things hang together. */
  private links(itemOf: Int32Array, items: SceneItem[]): SceneLink[] {
    const found = new Map<number, SceneLink>();
    this.ends.forEach(([a, b], edge) => {
      const source = a < 0 ? -1 : itemOf[a];
      const target = b < 0 ? -1 : itemOf[b];
      if (source < 0 || target < 0 || source === target) return;
      const conflict = this.input.edges[edge].has_conflict;
      const back = found.get(target * items.length + source);
      const line = back ?? found.get(source * items.length + target);
      if (line) {
        line.count++;
        line.both ||= Boolean(back);
        line.conflict = false;
        line.edge = -1;
      } else found.set(source * items.length + target, { source, target, count: 1, both: false, main: false, conflict, edge });
    });
    const links = [...found.values()];

    // Main links: the strongest tree inside each group, and between groups the strongest line of each group's
    // two closest ties, plus whatever it takes to join them all up
    const worth = (l: SceneLink) => l.count * 1000 + items[l.source].r + items[l.target].r;
    const root = items.map((_, i) => i);
    const find = (i: number): number => {
      while (root[i] !== i) i = root[i] = root[root[i]];
      return i;
    };
    const pairs = new Set<number>();
    const ties = new Map<number, number>();
    const between = new Map<number, number>();
    const top = (g: number): number => {
      const up = between.get(g) ?? g;
      return up === g ? g : top(up);
    };
    for (const l of [...links].sort((a, b) => worth(b) - worth(a) || a.source - b.source || a.target - b.target)) {
      const a = items[l.source].group;
      const b = items[l.target].group;
      if (a === b) {
        const x = find(l.source);
        const y = find(l.target);
        if (x !== y) {
          root[x] = y;
          l.main = true;
        }
      } else {
        const pair = Math.min(a, b) * 1000 + Math.max(a, b);
        if (pairs.has(pair)) continue;
        pairs.add(pair);
        const apart = top(a) !== top(b);
        if (apart || (ties.get(a) ?? 0) < 2 || (ties.get(b) ?? 0) < 2) {
          l.main = true;
          ties.set(a, (ties.get(a) ?? 0) + 1);
          ties.set(b, (ties.get(b) ?? 0) + 1);
          if (apart) between.set(top(a), top(b));
        }
      }
    }
    return links;
  }

  private place(settings: ArrangeSettings, groups: SceneGroup[], items: SceneItem[], links: SceneLink[]): void {
    const gap = settings.spacing * (items.length <= 80 ? 38 : items.length <= 400 ? 24 : items.length <= 2500 ? 14 : 8);
    const mine: number[][] = groups.map(() => []);
    items.forEach((item, i) => mine[item.group].push(i));
    const place = new Int32Array(items.length);
    for (const list of mine) list.forEach((i, at) => (place[i] = at));
    const inside: Array<Array<[number, number]>> = groups.map(() => []);
    const weights = new Map<string, number>();
    for (const l of links) {
      const a = items[l.source].group;
      const b = items[l.target].group;
      if (a === b) inside[a].push([place[l.source], place[l.target]]);
      else {
        const key = a < b ? `${a} ${b}` : `${b} ${a}`;
        weights.set(key, (weights.get(key) ?? 0) + l.count);
      }
    }
    // Fewer rounds for more pages: past a few thousand, only the shape of each group can be seen anyway
    const ticks = items.length <= 400 ? 200 : items.length <= 4000 ? 70 : 24;
    const locals = groups.map((group, g) => {
      const key = `${gap} ${ticks} ${mine[g].map((i) => items[i].id).join(" ")}`;
      const kept = this.insides.get(group.id);
      if (kept?.key === key) return kept.found;
      const found = arrangeInside(mine[g].map((i) => items[i].r), inside[g], gap, ticks);
      this.insides.set(group.id, { key, found });
      return found;
    });
    const pad = Math.min(gap, 26) + 10;
    groups.forEach((group, g) => (group.r = locals[g].r + pad));
    const centres = arrangeGroups(groups.map((g) => g.r), weights, groups.map((g) => settings.pinnedGroups[g.id]), 26 + gap);
    groups.forEach((group, g) => {
      group.x = centres[g].x;
      group.y = centres[g].y;
      mine[g].forEach((i, at) => {
        const pin = settings.pinnedPages[items[i].id];
        items[i].pinned = Boolean(pin);
        items[i].x = group.x + (pin ?? locals[g].at[at]).x;
        items[i].y = group.y + (pin ?? locals[g].at[at]).y;
      });
    });
  }
}
