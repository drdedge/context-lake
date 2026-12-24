import { polygonHull } from "d3-polygon";
import type { Scene, SceneItem } from "./arrange";
import type { GraphNodeDTO } from "../types/api";

/** Draws the graph on a canvas. It keeps no state of its own: stage.ts decides where things are and what stands out. */

export interface View {
  x: number;
  y: number;
  k: number;
}

export interface Colours {
  dark: boolean;
  canvas: string;
  strong: string;
  text: string;
  muted: string;
  line: string;
  into: string;
  out: string;
  conflict: string;
  privateSide: string;
  groups: string[];
}

/* One hue per group, in this order. A group is also named and ringed, so the colour never has to be read by itself. */
const HUES = {
  light: ["37 125 224", "244 114 48", "0 160 130", "214 146 0", "214 84 140", "0 138 23", "106 76 226"],
  dark: ["51 140 237", "231 102 36", "0 168 136", "210 142 5", "226 77 139", "34 172 58", "152 135 239"],
};
const GREY = { light: "120 124 138", dark: "140 144 158" };

export function groupHue(colour: number, id: string, dark: boolean): string {
  const mode = dark ? "dark" : "light";
  return id === "none" || id === "small" ? GREY[mode] : HUES[mode][colour % HUES[mode].length];
}

export function readColours(scene: Scene): Colours {
  const root = document.documentElement;
  const style = getComputedStyle(root);
  const get = (name: string) => style.getPropertyValue(`--c-${name}`).trim();
  const dark = root.dataset.theme !== "light";
  return {
    dark,
    canvas: get("obsidian-canvas"),
    strong: get("ink-strong"),
    text: get("ink-primary"),
    muted: get("ink-secondary"),
    line: get("line"),
    into: get("diag-upstream"),
    out: get("diag-downstream"),
    conflict: get("diag-conflict"),
    privateSide: get("diag-downstream"),
    groups: scene.groups.map((g) => groupHue(g.colour, g.id, dark)),
  };
}

export const ink = (rgb: string, alpha = 1) => `rgb(${rgb} / ${alpha})`;

export interface Frame {
  scene: Scene;
  nodes: GraphNodeDTO[];
  colours: Colours;
  view: View;
  width: number;
  height: number;
  /** Where each item is now, and how big and how visible. */
  x: Float32Array;
  y: Float32Array;
  r: Float32Array;
  a: Float32Array;
  /** The item everything else is dimmed around, or -1. */
  root: number;
  selected: number;
  /** Items that stand out by themselves: search matches. */
  marked: Set<number> | null;
  /** Links to draw, and those that belong to what stands out. */
  lines: number[];
  lit: Set<number>;
  linkText: (link: number) => string;
  names: boolean;
  areas: boolean;
  /** Seconds, for the dots that run along lit links; null when nothing should move. */
  time: number | null;
  /** Leave out everything but the dots, while a very large graph is moving. */
  rough: boolean;
  /** Width on the left that a panel covers, where names would be cut off. */
  covered: number;
}

/** Where a group's name was drawn, for clicking and dragging it. */
export interface NameBox {
  group: number;
  x: number;
  y: number;
  w: number;
  h: number;
}

const FONT = "Inter, -apple-system, 'Segoe UI', Roboto, sans-serif";
const widths = new Map<string, number>();

function widthOf(ctx: CanvasRenderingContext2D, font: string, text: string): number {
  const key = `${font}|${text}`;
  let w = widths.get(key);
  if (w === undefined) {
    if (widths.size > 20000) widths.clear();
    ctx.font = font;
    w = ctx.measureText(text).width;
    widths.set(key, w);
  }
  return w;
}

export function shorten(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max - 1).trimEnd()}…` : text;
}

/** Remembers which parts of the screen hold text, so names never cover each other. */
class Room {
  private cells = new Map<number, Array<[number, number, number, number]>>();

  take(x: number, y: number, w: number, h: number, force = false): boolean {
    const box: [number, number, number, number] = [x, y, x + w, y + h];
    const keys: number[] = [];
    for (let cx = Math.floor(x / 120); cx <= Math.floor(box[2] / 120); cx++) {
      for (let cy = Math.floor(y / 40); cy <= Math.floor(box[3] / 40); cy++) keys.push(cx * 10007 + cy);
    }
    if (!force) {
      for (const k of keys) {
        for (const b of this.cells.get(k) ?? []) if (b[0] < box[2] && b[2] > box[0] && b[1] < box[3] && b[3] > box[1]) return false;
      }
    }
    for (const k of keys) this.cells.set(k, [...(this.cells.get(k) ?? []), box]);
    return true;
  }
}

function curve(f: Frame, link: number): { x1: number; y1: number; cx: number; cy: number; x2: number; y2: number } {
  const l = f.scene.links[link];
  const ax = f.x[l.source];
  const ay = f.y[l.source];
  const bx = f.x[l.target];
  const by = f.y[l.target];
  const dx = bx - ax;
  const dy = by - ay;
  const d = Math.hypot(dx, dy) || 1;
  const from = Math.min(f.r[l.source], d / 2);
  const to = Math.min(f.r[l.target] + 1.5, d / 2);
  const bend = Math.min(26, d * 0.1) * (l.source < l.target ? 1 : -1);
  return {
    x1: ax + (dx / d) * from,
    y1: ay + (dy / d) * from,
    cx: (ax + bx) / 2 - (dy / d) * bend,
    cy: (ay + by) / 2 + (dx / d) * bend,
    x2: bx - (dx / d) * to,
    y2: by - (dy / d) * to,
  };
}

/** The outline of a group: its items' hull, pushed out and rounded. */
function outline(points: Array<[number, number]>, pad: number): Path2D {
  const path = new Path2D();
  const hull = points.length > 2 ? polygonHull(points) : null;
  const ring = hull ?? points.slice(0, 2);
  if (ring.length < 2) {
    path.arc(points[0][0], points[0][1], pad, 0, Math.PI * 2);
    return path;
  }
  // d3's hull runs anticlockwise with y down, so the outside is to the right of each side's direction
  const n = ring.length;
  const side = (i: number) => {
    const a = ring[i % n];
    const b = ring[(i + 1) % n];
    return Math.atan2(b[1] - a[1], b[0] - a[0]);
  };
  const out = Math.PI / 2;
  for (let i = 0; i < n; i++) {
    const p = ring[i];
    path.arc(p[0], p[1], pad, side(i + n - 1) + out, side(i) + out, true);
  }
  path.closePath();
  return path;
}

function arrow(ctx: CanvasRenderingContext2D | Path2D, c: ReturnType<typeof curve>, size: number): void {
  const angle = Math.atan2(c.y2 - c.cy, c.x2 - c.cx);
  ctx.moveTo(c.x2, c.y2);
  ctx.lineTo(c.x2 - size * Math.cos(angle - 0.42), c.y2 - size * Math.sin(angle - 0.42));
  ctx.lineTo(c.x2 - size * Math.cos(angle + 0.42), c.y2 - size * Math.sin(angle + 0.42));
  ctx.closePath();
}

export function paint(ctx: CanvasRenderingContext2D, ratio: number, f: Frame): NameBox[] {
  const { scene, colours, view, x, y, r, a } = f;
  const { items, links, groups } = scene;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.fillStyle = ink(colours.canvas);
  ctx.fillRect(0, 0, f.width, f.height);
  if (items.length === 0) return [];
  const { k } = view;
  const sx = (v: number) => v * k + view.x;
  const sy = (v: number) => v * k + view.y;
  /** A size on screen, in the graph's units. Below 60% it shrinks with the graph instead. */
  const px = (size: number) => size / Math.max(k, 0.6);
  const world = () => ctx.setTransform(ratio * k, 0, 0, ratio * k, ratio * view.x, ratio * view.y);
  const left = -view.x / k;
  const top = -view.y / k;
  const right = left + f.width / k;
  const bottom = top + f.height / k;
  const seen = (i: number) => x[i] + r[i] > left && x[i] - r[i] < right && y[i] + r[i] > top && y[i] - r[i] < bottom;

  // Groups: a soft area behind their pages. The strongest item in it says how much of it stands out.
  const tops = groups.map(() => Infinity);
  const bottoms = groups.map(() => -Infinity);
  const middles = groups.map(() => [Infinity, -Infinity]);
  const strength = new Float32Array(groups.length);
  const members: Array<Array<[number, number]>> = groups.map(() => []);
  const widest = new Float32Array(groups.length);
  for (let i = 0; i < items.length; i++) {
    const g = items[i].group;
    members[g].push([x[i], y[i]]);
    widest[g] = Math.max(widest[g], r[i]);
    tops[g] = Math.min(tops[g], y[i] - r[i]);
    bottoms[g] = Math.max(bottoms[g], y[i] + r[i]);
    middles[g][0] = Math.min(middles[g][0], x[i] - r[i]);
    middles[g][1] = Math.max(middles[g][1], x[i] + r[i]);
    strength[g] = Math.max(strength[g], a[i]);
  }
  const roomy = items.length <= 400 ? 20 : 9;
  world();
  groups.forEach((group, g) => {
    if (group.detail === "groups" || !f.areas) return;
    const pad = widest[g] + roomy;
    tops[g] -= roomy;
    bottoms[g] += roomy;
    if (middles[g][1] + pad < left || middles[g][0] - pad > right) return;
    const path = outline(members[g], pad);
    const lit = 0.25 + 0.75 * strength[g];
    ctx.fillStyle = ink(colours.groups[g], (colours.dark ? 0.1 : 0.075) * lit);
    ctx.fill(path);
    ctx.lineWidth = 1.2 / k;
    ctx.strokeStyle = ink(colours.groups[g], 0.38 * lit);
    ctx.stroke(path);
  });

  // Links, batched by look so that tens of thousands stay quick
  if (!f.rough) {
    const batches = new Map<string, { path: Path2D; width: number; n: number; style: string }>();
      const curved = f.lines.length <= 2500;
    const many = Math.min(1, 260 / Math.max(1, f.lines.length)) * 0.55 + 0.45;
    for (const index of f.lines) {
      const l = links[index];
      if (f.lit.has(index)) continue;
      const visible = Math.min(a[l.source], a[l.target]);
      // Among thousands of links even faint ones hide what stands out
      if (visible < (curved ? 0.02 : 0.3)) continue;
      const x1 = x[l.source];
      const y1 = y[l.source];
      const x2 = x[l.target];
      const y2 = y[l.target];
      if ((x1 < left && x2 < left) || (x1 > right && x2 > right) || (y1 < top && y2 < top) || (y1 > bottom && y2 > bottom)) continue;
      const same = items[l.source].group === items[l.target].group;
      const colour = l.conflict ? colours.conflict : same ? colours.groups[items[l.source].group] : colours.line;
      const base = l.conflict ? 0.8 : same ? 0.5 : colours.dark ? 0.26 : 0.24;
      const alpha = Math.round(base * many * (visible > 0.9 ? 1 : visible * 0.6) * 20) / 20 || 0.03;
      const width = l.count > 1 ? Math.min(5, 1 + Math.log2(l.count) * 0.45) : 1.1;
      const key = `${colour}|${alpha}|${width.toFixed(1)}`;
      let batch = batches.get(key);
      if (!batch) batches.set(key, (batch = { path: new Path2D(), width, n: 0, style: ink(colour, alpha) }));
      if (curved) {
        const c = curve(f, index);
        batch.path.moveTo(c.x1, c.y1);
        batch.path.quadraticCurveTo(c.cx, c.cy, c.x2, c.y2);
      } else {
        batch.path.moveTo(x1, y1);
        batch.path.lineTo(x2, y2);
      }
      // One very long path is slow to stroke, so it goes out in pieces
      if (++batch.n >= 400) {
        ctx.strokeStyle = batch.style;
        ctx.lineWidth = px(batch.width);
        ctx.stroke(batch.path);
        batch.path = new Path2D();
        batch.n = 0;
      }
    }
    for (const b of batches.values()) {
      ctx.strokeStyle = b.style;
      ctx.lineWidth = px(b.width);
      ctx.stroke(b.path);
    }
    for (const index of f.lit) {
      const l = links[index];
      const c = curve(f, index);
      const rgb = l.conflict ? colours.conflict : l.both || f.root < 0 ? colours.muted : l.target === f.root ? colours.into : l.source === f.root ? colours.out : colours.muted;
      const direct = f.root < 0 || l.source === f.root || l.target === f.root;
      ctx.strokeStyle = ink(rgb, direct ? 0.95 : 0.4);
      ctx.fillStyle = ctx.strokeStyle;
      ctx.lineWidth = px(direct ? 1.8 : 1.1);
      ctx.beginPath();
      ctx.moveTo(c.x1, c.y1);
      ctx.quadraticCurveTo(c.cx, c.cy, c.x2, c.y2);
      ctx.stroke();
      if (!direct) continue;
      if (!l.both) {
        ctx.beginPath();
        arrow(ctx, c, px(8));
        ctx.fill();
      }
      if (f.time !== null && f.lit.size <= 200) {
        const t = (f.time * 0.45 + (index % 7) / 7) % 1;
        const u = 1 - t;
        ctx.beginPath();
        ctx.arc(u * u * c.x1 + 2 * u * t * c.cx + t * t * c.x2, u * u * c.y1 + 2 * u * t * c.cy + t * t * c.y2, px(2.6), 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }

  // Pages, batched by colour and visibility
  const dots = new Map<string, Path2D>();
  const special: number[] = [];
  for (let i = 0; i < items.length; i++) {
    if (!seen(i) || r[i] < 0.05) continue;
    const item = items[i];
    if (item.page < 0) {
      special.push(i);
      continue;
    }
    const node = f.nodes[item.page];
    if (node.has_conflict || node.wall_side === "private_side" || item.pinned || i === f.root || i === f.selected || f.marked?.has(i)) special.push(i);
    const key = `${item.group}|${Math.round(a[i] * 10)}|${node.is_orphan ? 1 : 0}`;
    let path = dots.get(key);
    if (!path) dots.set(key, (path = new Path2D()));
    const size = Math.max(r[i], 0.9 / k);
    if (size * k < 1.6) path.rect(x[i] - size, y[i] - size, size * 2, size * 2);
    else {
      path.moveTo(x[i] + size, y[i]);
      path.arc(x[i], y[i], size, 0, Math.PI * 2);
    }
  }
  const ringed = !f.rough && items.length <= 3000;
  for (const [key, path] of dots) {
    const [g, level, alone] = key.split("|").map(Number);
    const alpha = Math.max(0.12, level / 10);
    if (ringed) {
      ctx.strokeStyle = ink(colours.canvas);
      ctx.lineWidth = px(3);
      ctx.stroke(path);
    }
    if (alone && ringed) {
      ctx.fillStyle = ink(colours.canvas);
      ctx.fill(path);
      ctx.strokeStyle = ink(colours.groups[g], alpha * 0.8);
      ctx.lineWidth = px(1.4);
      ctx.stroke(path);
    } else {
      ctx.fillStyle = ink(colours.groups[g], alpha * (alone ? 0.55 : 1));
      ctx.fill(path);
    }
  }
  for (const i of special) {
    const item = items[i];
    if (item.page < 0) drawBubble(ctx, f, item, i);
    else {
      const node = f.nodes[item.page];
      const ring = (rgb: string, gap: number, width: number) => {
        ctx.beginPath();
        ctx.arc(x[i], y[i], r[i] + px(gap), 0, Math.PI * 2);
        ctx.strokeStyle = ink(rgb, Math.max(0.2, a[i]));
        ctx.lineWidth = px(width);
        ctx.stroke();
      };
      const thin = 1.8;
      if (node.has_conflict) ring(colours.conflict, 3.5, thin);
      else if (node.wall_side === "private_side") ring(colours.privateSide, 3.5, thin);
      if (i === f.root || i === f.selected || f.marked?.has(i)) ring(colours.strong, node.has_conflict ? 7 : 4, thin);
      if (item.pinned) {
        ctx.beginPath();
        ctx.arc(x[i], y[i], Math.min(2.4, r[i] * 0.4), 0, Math.PI * 2);
        ctx.fillStyle = ink(colours.canvas);
        ctx.fill();
      }
    }
  }

  // Text is drawn at the same size at any zoom, most important first, and only where there is room
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.lineJoin = "round";
  ctx.textBaseline = "middle";
  const room = new Room();
  if (f.covered > 0) room.take(0, 0, f.covered, f.height, true);
  const boxes: NameBox[] = [];
  const write = (text: string, font: string, cx: number, cy: number, rgb: string, alpha: number, force = false): number => {
    const w = widthOf(ctx, font, text);
    if (!force && (cx - w / 2 < 2 || cx + w / 2 > f.width - 2 || cy < 6 || cy > f.height - 6)) return 0;
    if (!room.take(cx - w / 2 - 3, cy - 8, w + 6, 16, force)) return 0;
    ctx.font = font;
    ctx.textAlign = "center";
    ctx.strokeStyle = ink(colours.canvas, 0.85);
    ctx.lineWidth = 3.5;
    ctx.strokeText(text, cx, cy);
    ctx.fillStyle = ink(rgb, alpha);
    ctx.fillText(text, cx, cy);
    return w;
  };
  const near = new Set<number>();
  if (f.root >= 0) {
    near.add(f.root);
    for (const l of f.lit) {
      if (links[l].source === f.root) near.add(links[l].target);
      if (links[l].target === f.root) near.add(links[l].source);
    }
  }
  const nameOf = (i: number) => (items[i].page < 0 ? "" : shorten(f.nodes[items[i].page].label, i === f.root ? 60 : 30));
  const below = (i: number) => sy(y[i] + r[i]) + 11;
  if (f.root >= 0 && items[f.root].page >= 0) write(nameOf(f.root), `600 12.5px ${FONT}`, sx(x[f.root]), below(f.root), colours.strong, 1, true);
  // With few pages in view, names keep off the dots too, and go above or beside when below is taken
  const spacious = !f.rough && items.length <= 400;
  if (spacious) {
    for (let i = 0; i < items.length; i++) {
      if (seen(i) && r[i] > 0.05) room.take(sx(x[i] - r[i]) + 1, sy(y[i] - r[i]) + 1, r[i] * 2 * k - 2, r[i] * 2 * k - 2, true);
    }
  }

  groups
    .map((_, g) => g)
    .sort((p, q) => groups[q].count - groups[p].count)
    .forEach((g) => {
      const group = groups[g];
      if (!Number.isFinite(tops[g]) || r[0] === 0) return;
      const cx = sx((middles[g][0] + middles[g][1]) / 2);
      const cy = sy(tops[g]) - 11;
      const text = `${shorten(group.label, 34)}  ${group.count.toLocaleString("en-GB")}`;
      const under = sy(bottoms[g]) + 11;
      for (const at of [cy, under]) {
        const w = write(text, `600 13px ${FONT}`, cx, at, colours.strong, Math.max(0.35, strength[g]));
        if (!w) continue;
        boxes.push({ group: g, x: cx - w / 2 - 4, y: at - 10, w: w + 8, h: 20 });
        break;
      }
    });

  if (f.rough) return boxes;
  if (f.names || f.root >= 0 || f.marked) {
    const candidates: number[] = [];
    for (let i = 0; i < items.length; i++) {
      if (items[i].page < 0 || i === f.root || !seen(i)) continue;
      const stands = near.has(i) || i === f.selected || (f.marked?.has(i) ?? false);
      if (!stands && (!f.names || r[i] * k < 3.2 || a[i] < 0.5)) continue;
      candidates.push(i);
    }
    const weight = (i: number) => (i === f.selected ? 4000 : 0) + (near.has(i) ? 2000 : 0) + (f.marked?.has(i) ? 1000 : 0) + (f.nodes[items[i].page].has_conflict ? 30 : 0) + r[i];
    candidates.sort((p, q) => weight(q) - weight(p) || p - q);
    let written = 0;
    for (const i of candidates) {
      if (written > 350) break;
      const strong = near.has(i) || i === f.selected;
      const font = `${strong ? 500 : 400} 11.5px ${FONT}`;
      const name = nameOf(i);
      const aside = r[i] * k + 7 + widthOf(ctx, font, name) / 2;
      const spots: Array<[number, number]> = [[sx(x[i]), below(i)]];
      if (spacious || strong) spots.push([sx(x[i]), sy(y[i] - r[i]) - 11], [sx(x[i]) + aside, sy(y[i])], [sx(x[i]) - aside, sy(y[i])]);
      if (spots.some(([cx, cy]) => write(name, font, cx, cy, colours.text, Math.max(0.3, a[i])) > 0)) written++;
    }
  }
  // What each lit link means, once there is room to read it
  if (f.root >= 0 && f.lit.size <= 40 && k > 0.6) {
    for (const index of f.lit) {
      const l = links[index];
      if (l.source !== f.root && l.target !== f.root) continue;
      const text = f.linkText(index);
      if (!text) continue;
      const c = curve(f, index);
      write(shorten(text, 28), `400 10.5px ${FONT}`, sx(0.25 * c.x1 + 0.5 * c.cx + 0.25 * c.x2), sy(0.25 * c.y1 + 0.5 * c.cy + 0.25 * c.y2), colours.muted, 1);
    }
  }
  return boxes;
}

/** A closed group: a bubble with a dot for each page in it, or a small "+12" beside the pages that do show. */
function drawBubble(ctx: CanvasRenderingContext2D, f: Frame, item: SceneItem, i: number): void {
  const { colours, x, y, r, a, view } = f;
  const rgb = colours.groups[item.group];
  const alpha = Math.max(0.15, a[i]);
  ctx.beginPath();
  ctx.arc(x[i], y[i], r[i], 0, Math.PI * 2);
  ctx.fillStyle = ink(colours.canvas);
  ctx.fill();
  ctx.fillStyle = ink(rgb, (colours.dark ? 0.2 : 0.13) * alpha);
  ctx.fill();
  ctx.lineWidth = (i === f.root ? 2.6 : 1.6) / Math.max(view.k, 0.6);
  ctx.strokeStyle = ink(rgb, 0.9 * alpha);
  ctx.stroke();
  if (f.scene.groups[item.group].detail !== "groups") {
    if (r[i] * view.k < 6) return;
    const text = item.count > 999 ? `+${Math.round(item.count / 1000)}k` : `+${item.count}`;
    ctx.font = `600 ${text.length > 3 ? 9.5 : 11}px ${FONT}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = ink(colours.text, alpha);
    ctx.fillText(text, x[i], y[i] + 0.5);
    return;
  }
  const n = Math.min(item.count, 140);
  const inner = r[i] * 0.8;
  const dot = Math.min(4, (inner / Math.sqrt(n)) * 0.42);
  ctx.beginPath();
  for (let d = 0; d < n; d++) {
    const angle = d * 2.399963;
    const away = n === 1 ? 0 : inner * Math.sqrt((d + 0.5) / n);
    const px = x[i] + away * Math.cos(angle);
    const py = y[i] + away * Math.sin(angle);
    ctx.moveTo(px + dot, py);
    ctx.arc(px, py, dot, 0, Math.PI * 2);
  }
  ctx.fillStyle = ink(rgb, 0.85 * alpha);
  ctx.fill();
}
