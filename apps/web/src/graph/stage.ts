import type { LinkDetail, Offset, Scene, SceneItem } from "./arrange";
import { ink, paint, readColours, type Colours, type NameBox, type View } from "./paint";
import type { GraphDirection, GraphEdgeDTO, GraphNodeDTO } from "../types/api";

/** Moves, zooms and lights up the arranged graph, and turns the pointer into what the reader meant. */

export interface StageLook {
  links: LinkDetail;
  names: boolean;
  areas: boolean;
  motion: boolean;
}

/** What stands out while nothing is under the pointer. */
export interface StageFocus {
  /** The page in focus and which way to follow its links. */
  page: string | null;
  direction: GraphDirection;
  /** Pages found by the search box; null when it is empty. */
  matches: Set<string> | null;
  /** Everything that relies on the page in focus. */
  impact: { pages: Set<string>; edges: Set<string> } | null;
  selected: string | null;
}

export type Hit = { kind: "page"; item: SceneItem } | { kind: "bubble"; item: SceneItem } | { kind: "name"; group: number };

export interface StageEvents {
  onHover(hit: Hit | null): void;
  onOpenPage(node: GraphNodeDTO): void;
  onOpenGroup(groupId: string): void;
  onMenu(node: GraphNodeDTO, x: number, y: number): void;
  onMovePage(id: string, offset: Offset): void;
  onMoveGroup(id: string, offset: Offset): void;
  onUnpin(id: string): void;
  onZoom(scale: number): void;
  /** The picture has come to rest, so things laid over it can be placed. */
  onRest(): void;
  linkText(edge: GraphEdgeDTO): string;
}

export interface Target {
  id: string;
  index: number;
  x: number;
  y: number;
  size: number;
  /** How much it stands out: "0" in focus, "1" linked to it, "2" one step further, "dim" the rest, "none" no focus. */
  tier: string;
}

export interface Insets {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

const SECOND_STEP = 0.45;
const DIMMED = 0.13;
const HOVER_DELAY_MS = 70;
/** Past this many items, only dots are drawn while things move. */
const HEAVY = 4000;
/** Past this many items and links, a picture of the graph is slid about while it is dragged or zoomed. */
const SLIDE = 3000;
const EMPTY: Scene = { groups: [], items: [], links: [], pages: 0 };
const clamp = (v: number, low: number, high: number) => Math.max(low, Math.min(high, v));

export type ZoomLevel = "cluster" | "entity" | "detail";

export function zoomLevel(scale: number): ZoomLevel {
  return scale < 0.55 ? "cluster" : scale <= 1.1 ? "entity" : "detail";
}

/** Steps from one item to the others along the links, following them one way or both. At most two. */
export function stepsFrom(root: number, links: Scene["links"], direction: GraphDirection): Map<number, number> {
  const steps = new Map([[root, 0]]);
  for (let step = 1; step <= 2; step++) {
    const from = new Set(steps.keys());
    for (const l of links) {
      if ((direction !== "in" || l.both) && from.has(l.source) && !steps.has(l.target)) steps.set(l.target, step);
      if ((direction !== "out" || l.both) && from.has(l.target) && !steps.has(l.source)) steps.set(l.source, step);
    }
  }
  return steps;
}

type Drag =
  | { kind: "pan"; x: number; y: number; from: View; moved: boolean; trail: Array<[number, number, number]> }
  | { kind: "item"; index: number; x: number; y: number; moved: boolean; pull: Map<number, number>; dx: number; dy: number }
  | { kind: "group"; group: number; x: number; y: number; moved: boolean; dx: number; dy: number };

export class Stage {
  private ctx: CanvasRenderingContext2D;
  private scene = EMPTY;
  private nodes: GraphNodeDTO[] = [];
  private edges: GraphEdgeDTO[] = [];
  private look: StageLook = { links: "main", names: true, areas: true, motion: true };
  private focus: StageFocus = { page: null, direction: "both", matches: null, impact: null, selected: null };
  private colours: Colours;
  private indexOf = new Map<string, number>();
  private x = new Float32Array();
  private y = new Float32Array();
  private r = new Float32Array();
  private a = new Float32Array();
  private vx = new Float32Array();
  private vy = new Float32Array();
  private goalA = new Float32Array();
  private tiers: string[] = [];
  private lines: number[] = [];
  private lit = new Set<number>();
  private root = -1;
  private marked: Set<number> | null = null;
  private view: View = { x: 0, y: 0, k: 1 };
  private goal: View = { x: 0, y: 0, k: 1 };
  private smallest = 0.05;
  private width = 0;
  private height = 0;
  private ratio = 1;
  private insets: Insets = { left: 0, top: 0, right: 0, bottom: 0 };
  private names: NameBox[] = [];
  private hovered = -1;
  private hoverTimer = 0;
  private drag: Drag | null = null;
  private pointers = new Map<number, [number, number]>();
  private pinch = 0;
  private frame = 0;
  private last = 0;
  private resting = false;
  private dirty = true;
  private photo: { canvas: HTMLCanvasElement; view: View } | null = null;
  private fitted = true;
  private moving = false;
  private off: Array<() => void> = [];

  constructor(
    private canvas: HTMLCanvasElement,
    private box: HTMLElement,
    private events: StageEvents,
  ) {
    this.ctx = canvas.getContext("2d", { alpha: false })!;
    this.colours = readColours(this.scene);
    const on = <K extends keyof HTMLElementEventMap>(name: K, fn: (e: HTMLElementEventMap[K]) => void, options?: AddEventListenerOptions) => {
      box.addEventListener(name, fn, options);
      this.off.push(() => box.removeEventListener(name, fn, options));
    };
    on("pointerdown", this.onDown);
    on("pointermove", this.onMove);
    on("pointerup", this.onUp);
    on("pointercancel", this.onUp);
    on("pointerleave", () => !this.drag && this.hover(null));
    on("wheel", this.onWheel, { passive: false });
    on("contextmenu", this.onContext);
    on("dblclick", this.onDouble);
    const resize = new ResizeObserver(() => this.resize());
    resize.observe(box);
    const theme = new MutationObserver(() => {
      this.colours = readColours(this.scene);
      this.redraw();
    });
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    this.off.push(() => resize.disconnect(), () => theme.disconnect());
    this.resize();
  }

  destroy(): void {
    cancelAnimationFrame(this.frame);
    window.clearTimeout(this.hoverTimer);
    this.off.forEach((fn) => fn());
  }

  // -- what to show ------------------------------------------------------------------------------------------

  setScene(scene: Scene, nodes: GraphNodeDTO[], edges: GraphEdgeDTO[], fit: { group?: string } | false): void {
    const before = this.scene;
    const old = { x: this.x, y: this.y, r: this.r, a: this.a, index: this.indexOf };
    // Where a page comes out of, or goes back into: its group's bubble, or the middle of what showed of it
    const sources = new Map<string, [number, number, number]>();
    before.items.forEach((item, i) => {
      const id = before.groups[item.group].id;
      const s = sources.get(id) ?? [0, 0, 0];
      sources.set(id, [s[0] + old.x[i], s[1] + old.y[i], s[2] + 1]);
    });
    const n = scene.items.length;
    this.scene = scene;
    this.nodes = nodes;
    this.edges = edges;
    this.indexOf = new Map(scene.items.map((item, i) => [item.id, i]));
    this.x = new Float32Array(n);
    this.y = new Float32Array(n);
    this.r = new Float32Array(n);
    this.a = new Float32Array(n);
    this.vx = new Float32Array(n);
    this.vy = new Float32Array(n);
    this.goalA = new Float32Array(n).fill(1);
    scene.items.forEach((item, i) => {
      const was = old.index.get(item.id);
      if (was !== undefined) {
        this.x[i] = old.x[was];
        this.y[i] = old.y[was];
        this.r[i] = old.r[was];
        this.a[i] = old.a[was];
        return;
      }
      const group = scene.groups[item.group];
      const bubble = old.index.get(`group:${group.id}`);
      const s = sources.get(group.id);
      this.x[i] = bubble !== undefined ? old.x[bubble] : s ? s[0] / s[2] : group.x;
      this.y[i] = bubble !== undefined ? old.y[bubble] : s ? s[1] / s[2] : group.y;
    });
    this.hovered = -1;
    this.drag = this.drag?.kind === "pan" ? this.drag : null;
    this.colours = readColours(scene);
    this.chooseLines();
    this.light();
    const span = this.bounds(scene.items.map((_, i) => i));
    this.smallest = Math.min(0.3, 0.5 * Math.min(this.width / span.w, this.height / span.h)) || 0.05;
    if (!this.look.motion) this.jump();
    this.moving = true;
    this.redraw();
    if (fit) {
      this.fit(fit.group);
      if (before.items.length === 0) this.land();
    }
  }

  setLook(look: StageLook): void {
    this.look = look;
    this.chooseLines();
    this.light();
    this.redraw();
  }

  setFocus(focus: StageFocus): void {
    this.focus = focus;
    this.light();
    this.redraw();
  }

  setInsets(insets: Insets): void {
    this.insets = insets;
    if (this.fitted) this.fit();
  }

  private chooseLines(): void {
    const { links } = this.look;
    this.lines = [];
    if (links !== "none") this.scene.links.forEach((l, i) => (links === "all" || l.main) && this.lines.push(i));
  }

  /** Works out what stands out: the page under the pointer first, then the focus, then search matches. */
  private light(): void {
    const { items, links } = this.scene;
    const { focus } = this;
    const at = (id: string | null) => (id === null ? -1 : (this.indexOf.get(id) ?? -1));
    const dragged = this.drag?.kind === "item" ? this.drag.index : -1;
    const pointed = dragged >= 0 ? dragged : this.hovered;
    this.root = pointed >= 0 ? pointed : at(focus.page);
    this.lit = new Set();
    this.marked = focus.matches ? new Set(items.flatMap((item, i) => (focus.matches!.has(item.id) ? [i] : []))) : null;
    this.goalA.fill(1);
    this.tiers = new Array(items.length).fill("none");
    const paintAll = (tier: (i: number) => [string, number]) => {
      for (let i = 0; i < items.length; i++) {
        const [name, alpha] = tier(i);
        this.tiers[i] = name;
        this.goalA[i] = alpha;
      }
    };
    if (focus.impact && pointed < 0) {
      paintAll((i) => (i === this.root ? ["0", 1] : focus.impact!.pages.has(items[i].id) ? ["1", 1] : ["dim", DIMMED]));
      links.forEach((l, i) => {
        if (l.edge >= 0 ? focus.impact!.edges.has(this.edges[l.edge].id) : this.goalA[l.source] === 1 && this.goalA[l.target] === 1) this.lit.add(i);
      });
    } else if (this.root >= 0) {
      const direction = pointed >= 0 ? "both" : focus.direction;
      const steps = stepsFrom(this.root, links, direction);
      paintAll((i) => {
        const step = steps.get(i);
        return step === undefined ? ["dim", DIMMED] : [String(step), step === 2 ? SECOND_STEP : 1];
      });
      links.forEach((l, i) => {
        if ((l.target === this.root && (direction !== "out" || l.both)) || (l.source === this.root && (direction !== "in" || l.both))) this.lit.add(i);
      });
    } else if (this.marked) {
      const matched = this.marked;
      paintAll((i) => (matched.has(i) ? ["0", 1] : ["dim", DIMMED]));
    }
  }

  // -- view ----------------------------------------------------------------------------------------------------

  private resize(): void {
    const { width, height } = this.box.getBoundingClientRect();
    if (width === 0 || height === 0) return;
    this.width = width;
    this.height = height;
    this.ratio = Math.min(2, window.devicePixelRatio || 1);
    this.canvas.width = Math.round(width * this.ratio);
    this.canvas.height = Math.round(height * this.ratio);
    if (this.fitted) {
      this.fit();
      this.land();
    }
    this.redraw();
    this.draw(performance.now()); // now, not next frame, so a resized canvas never flashes empty
  }

  private bounds(indexes: number[]): { x: number; y: number; w: number; h: number } {
    const { items, groups } = this.scene;
    let [x1, y1, x2, y2] = [Infinity, Infinity, -Infinity, -Infinity];
    for (const i of indexes) {
      const item = items[i];
      const pad = item.r + (groups[item.group].detail === "groups" ? 6 : 22);
      x1 = Math.min(x1, item.x - pad);
      x2 = Math.max(x2, item.x + pad);
      y1 = Math.min(y1, item.y - pad);
      y2 = Math.max(y2, item.y + pad);
    }
    return x1 === Infinity ? { x: 0, y: 0, w: 100, h: 100 } : { x: (x1 + x2) / 2, y: (y1 + y2) / 2, w: Math.max(80, x2 - x1), h: Math.max(80, y2 - y1) };
  }

  /** Brings everything into view, or one group, or the given pages. */
  fit(target?: string | string[]): void {
    const { items, groups } = this.scene;
    let chosen = items.map((_, i) => i);
    if (Array.isArray(target)) chosen = target.flatMap((id) => this.indexOf.get(id) ?? []);
    else if (target !== undefined) chosen = chosen.filter((i) => groups[items[i].group].id === target);
    if (chosen.length === 0 || this.width === 0) return;
    this.fitted = target === undefined;
    const b = this.bounds(chosen);
    const { left, right, top, bottom } = this.insets;
    // Names sit above each group and below each page at a fixed size, so they need room of their own
    const w = Math.max(120, this.width - left - right - 120);
    const h = Math.max(120, this.height - top - bottom - 76);
    const k = clamp(Math.min(w / b.w, h / b.h), this.smallest, target === undefined ? 1.7 : 2);
    this.goal = { k, x: left + (this.width - left - right) / 2 - b.x * k, y: top + 8 + (this.height - top - bottom) / 2 - b.y * k };
    if (!this.look.motion) this.land();
    this.wake();
  }

  /** Goes straight to where the view was heading. */
  private land(): void {
    this.view = { ...this.goal };
    this.dirty = true;
    this.events.onZoom(this.view.k);
  }

  zoomBy(factor: number, cx = this.insets.left + (this.width - this.insets.left) / 2, cy = this.height / 2): void {
    const k = clamp(this.goal.k * factor, this.smallest, 3);
    const wx = (cx - this.goal.x) / this.goal.k;
    const wy = (cy - this.goal.y) / this.goal.k;
    this.goal = { k, x: cx - wx * k, y: cy - wy * k };
    if (!this.look.motion) this.land();
    this.fitted = false;
    this.wake();
  }

  /** Brings a page to where it can be seen, for someone moving through the pages with the keyboard. */
  reveal(id: string): void {
    const i = this.indexOf.get(id);
    if (i === undefined) return;
    const px = this.x[i] * this.goal.k + this.goal.x;
    const py = this.y[i] * this.goal.k + this.goal.y;
    if (px > this.insets.left + 20 && px < this.width - 20 && py > 20 && py < this.height - 20) return;
    this.goal = { ...this.goal, x: this.goal.x + this.width / 2 - px, y: this.goal.y + this.height / 2 - py };
    this.fitted = false;
    this.wake();
  }

  // -- pointer -------------------------------------------------------------------------------------------------

  private point(e: MouseEvent): [number, number] {
    const rect = this.box.getBoundingClientRect();
    return [e.clientX - rect.left, e.clientY - rect.top];
  }

  private hitAt(px: number, py: number): Hit | null {
    const { items } = this.scene;
    const { k } = this.view;
    const wx = (px - this.view.x) / k;
    const wy = (py - this.view.y) / k;
    let best = -1;
    let nearest = Infinity;
    for (let i = 0; i < items.length; i++) {
      const d = Math.hypot(this.x[i] - wx, this.y[i] - wy) - this.r[i];
      if (d < nearest && d <= Math.max(3, 7 / k)) {
        nearest = d;
        best = i;
      }
    }
    if (best >= 0) return { kind: items[best].page < 0 ? "bubble" : "page", item: items[best] };
    const name = this.names.find((b) => px >= b.x && px <= b.x + b.w && py >= b.y && py <= b.y + b.h);
    return name ? { kind: "name", group: name.group } : null;
  }

  /** Lights up a page as if the pointer were on it; for the keyboard. */
  hover(hit: Hit | null): void {
    const index = hit && hit.kind !== "name" ? (this.indexOf.get(hit.item.id) ?? -1) : -1;
    this.box.style.cursor = hit ? (hit.kind === "name" ? "grab" : "pointer") : "";
    if (index === this.hovered) return;
    this.hovered = index;
    window.clearTimeout(this.hoverTimer);
    this.hoverTimer = window.setTimeout(() => {
      if (this.drag) return;
      this.events.onHover(this.hovered >= 0 ? hit : null);
      this.light();
      this.redraw();
    }, HOVER_DELAY_MS);
  }

  hoverPage(id: string | null): void {
    const i = id === null ? undefined : this.indexOf.get(id);
    this.hover(i === undefined ? null : { kind: "page", item: this.scene.items[i] });
  }

  private onDown = (e: PointerEvent) => {
    if (e.button !== 0) return;
    const [x, y] = this.point(e);
    this.pointers.set(e.pointerId, [x, y]);
    if (this.pointers.size === 2) {
      const [a, b] = [...this.pointers.values()];
      this.pinch = Math.hypot(a[0] - b[0], a[1] - b[1]);
      this.drag = null;
      return;
    }
    const hit = this.hitAt(x, y);
    if (!hit) this.drag = { kind: "pan", x, y, from: { ...this.view }, moved: false, trail: [] };
    else if (hit.kind === "name") this.drag = { kind: "group", group: hit.group, x, y, moved: false, dx: 0, dy: 0 };
    else {
      const index = this.indexOf.get(hit.item.id)!;
      // Pages it links to are pulled along, less the further away they are
      const pull = new Map([...stepsFrom(index, this.scene.links, "both")].map(([i, step]) => [i, [1, 0.42, 0.14][step]] as const));
      this.drag = { kind: "item", index, x, y, moved: false, pull, dx: 0, dy: 0 };
    }
  };

  private onMove = (e: PointerEvent) => {
    const [x, y] = this.point(e);
    if (this.pointers.has(e.pointerId)) this.pointers.set(e.pointerId, [x, y]);
    if (this.pointers.size === 2) {
      const [a, b] = [...this.pointers.values()];
      const apart = Math.hypot(a[0] - b[0], a[1] - b[1]);
      if (this.pinch > 0) this.zoomBy(apart / this.pinch, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
      this.pinch = apart;
      return;
    }
    const { drag } = this;
    if (!drag) {
      this.hover(this.hitAt(x, y));
      return;
    }
    if (!drag.moved) {
      if (Math.hypot(x - drag.x, y - drag.y) < 5) return;
      drag.moved = true;
      this.box.setPointerCapture(e.pointerId);
      this.box.style.cursor = "grabbing";
      if (drag.kind === "item") this.light();
    }
    if (drag.kind === "pan") {
      this.view = { k: drag.from.k, x: drag.from.x + x - drag.x, y: drag.from.y + y - drag.y };
      this.goal = { ...this.view };
      this.fitted = false;
      drag.trail = [...drag.trail.slice(-4), [performance.now(), x, y]];
      this.wake();
    } else {
      drag.dx = (x - drag.x) / this.view.k;
      drag.dy = (y - drag.y) / this.view.k;
      this.moving = true;
      this.wake();
    }
  };

  private onUp = (e: PointerEvent) => {
    this.pointers.delete(e.pointerId);
    this.pinch = 0;
    const { drag } = this;
    this.drag = null;
    if (!drag || e.type === "pointercancel") return this.redraw();
    this.box.style.cursor = "";
    const { items, groups } = this.scene;
    if (drag.moved) {
      if (this.box.hasPointerCapture(e.pointerId)) this.box.releasePointerCapture(e.pointerId);
      if (drag.kind === "pan") {
        // A quick flick carries on a little
        const [first] = drag.trail;
        const age = first ? performance.now() - first[0] : 0;
        const [x, y] = this.point(e);
        if (this.look.motion && age > 0 && age < 120) {
          this.goal = { ...this.goal, x: this.goal.x + ((x - first[1]) / age) * 130, y: this.goal.y + ((y - first[2]) / age) * 130 };
          this.wake();
        }
      } else if (drag.kind === "item") {
        const item = items[drag.index];
        item.x += drag.dx;
        item.y += drag.dy;
        item.pinned = item.page >= 0;
        this.moving = true;
        const group = groups[item.group];
        if (item.page >= 0) this.events.onMovePage(item.id, { x: item.x - group.x, y: item.y - group.y });
        else if (group.detail === "groups") this.events.onMoveGroup(group.id, { x: item.x, y: item.y });
        this.light();
        this.redraw();
      } else {
        const group = groups[drag.group];
        this.events.onMoveGroup(group.id, { x: group.x + drag.dx, y: group.y + drag.dy });
        this.shift(drag.group, drag.dx, drag.dy);
      }
      return;
    }
    if (drag.kind === "item") {
      const item = items[drag.index];
      if (item.page < 0) this.events.onOpenGroup(groups[item.group].id);
      else this.events.onOpenPage(this.nodes[item.page]);
    } else if (drag.kind === "group") this.fit(groups[drag.group].id);
  };

  private shift(group: number, dx: number, dy: number): void {
    this.scene.groups[group].x += dx;
    this.scene.groups[group].y += dy;
    for (const item of this.scene.items) {
      if (item.group !== group) continue;
      item.x += dx;
      item.y += dy;
    }
    this.moving = true;
    this.wake();
  }

  private onWheel = (e: WheelEvent) => {
    e.preventDefault();
    const [x, y] = this.point(e);
    const lines = e.deltaMode === 1 ? 16 : 1;
    this.zoomBy(Math.exp(clamp(-e.deltaY * lines * (e.ctrlKey ? 0.01 : 0.0018), -0.5, 0.5)), x, y);
  };

  private onContext = (e: MouseEvent) => {
    const [x, y] = this.point(e);
    const hit = this.hitAt(x, y);
    if (hit?.kind !== "page") return;
    e.preventDefault();
    this.drag = null;
    this.events.onMenu(this.nodes[hit.item.page], x, y);
  };

  private onDouble = (e: MouseEvent) => {
    const [x, y] = this.point(e);
    const hit = this.hitAt(x, y);
    if (hit?.kind === "page" && hit.item.pinned) this.events.onUnpin(hit.item.id);
    else if (!hit) this.zoomBy(1.7, x, y);
  };

  // -- movement --------------------------------------------------------------------------------------------------

  private jump(): void {
    this.scene.items.forEach((item, i) => {
      this.x[i] = item.x;
      this.y[i] = item.y;
      this.r[i] = item.r;
      this.a[i] = this.goalA[i];
    });
  }

  private redraw(): void {
    this.dirty = true;
    this.photo = null;
    this.wake();
  }

  private wake(): void {
    this.resting = false;
    if (this.frame) return;
    this.last = performance.now();
    this.frame = requestAnimationFrame(this.tick);
  }

  private tick = (now: number) => {
    this.frame = 0;
    const seconds = clamp((now - this.last) / 1000, 0.001, 0.05);
    this.last = now;
    const moved = this.step(seconds);
    const panned = this.glide(seconds);
    const flowing = this.look.motion && this.root >= 0 && this.lit.size > 0 && this.lit.size <= 200;
    if (moved || panned || flowing || this.dirty) this.draw(now, moved, panned);
    if (moved || panned) {
      this.resting = false;
      this.frame = requestAnimationFrame(this.tick);
      return;
    }
    if (!this.resting) {
      this.resting = true;
      if (this.scene.items.length + this.lines.length > SLIDE) this.draw(now);
      this.events.onRest();
    }
    if (flowing && !this.frame) this.frame = requestAnimationFrame(this.tick);
  };

  /** Springs every item towards its place, a little past it and back. False once everything is there. */
  private step(seconds: number): boolean {
    const { items } = this.scene;
    const { drag } = this;
    const fade = 1 - Math.exp(-seconds * 14);
    let busy = false;
    const spring = this.moving && this.look.motion;
    if (!this.look.motion && !drag?.moved) this.jump();
    for (let i = 0; i < items.length; i++) {
      const da = this.goalA[i] - this.a[i];
      if (Math.abs(da) > 0.01) {
        this.a[i] += da * fade;
        busy = true;
      } else this.a[i] = this.goalA[i];
    }
    if (!this.moving) return busy;
    let far = 0;
    const steps = items.length > HEAVY ? 1 : 2;
    const dt = seconds / steps;
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      let gx = item.x;
      let gy = item.y;
      let held = false;
      if (drag?.moved && drag.kind === "item") {
        const pull = drag.pull.get(i) ?? 0;
        gx += drag.dx * pull;
        gy += drag.dy * pull;
        held = i === drag.index;
      } else if (drag?.moved && drag.kind === "group" && item.group === drag.group) {
        gx += drag.dx;
        gy += drag.dy;
        held = true;
      }
      if (held || !spring) {
        this.x[i] = gx;
        this.y[i] = gy;
        this.vx[i] = this.vy[i] = 0;
      } else {
        for (let s = 0; s < steps; s++) {
          this.vx[i] += ((gx - this.x[i]) * 150 - this.vx[i] * 19) * dt;
          this.vy[i] += ((gy - this.y[i]) * 150 - this.vy[i] * 19) * dt;
          this.x[i] += this.vx[i] * dt;
          this.y[i] += this.vy[i] * dt;
        }
      }
      this.r[i] += (item.r - this.r[i]) * (spring ? 1 - Math.exp(-seconds * 9) : 1);
      far = Math.max(far, Math.abs(gx - this.x[i]) + Math.abs(gy - this.y[i]) + (Math.abs(this.vx[i]) + Math.abs(this.vy[i])) * 0.05 + Math.abs(item.r - this.r[i]));
    }
    if (far * this.view.k < 0.25 && !drag?.moved) {
      items.forEach((item, i) => {
        this.x[i] = item.x;
        this.y[i] = item.y;
        this.r[i] = item.r;
      });
      this.moving = false;
      this.dirty = true;
      return busy;
    }
    return true;
  }

  private glide(seconds: number): boolean {
    const { view, goal } = this;
    if (view.x === goal.x && view.y === goal.y && view.k === goal.k) return false;
    const by = 1 - Math.exp(-seconds * 11);
    // The scale moves by ratio and the middle of the screen stays on a straight path, so zooming feels even
    const k = view.k * Math.pow(goal.k / view.k, by);
    const mx = this.width / 2;
    const my = this.height / 2;
    const from = [(mx - view.x) / view.k, (my - view.y) / view.k];
    const to = [(mx - goal.x) / goal.k, (my - goal.y) / goal.k];
    const along = Math.abs(goal.k - view.k) < 1e-6 ? by : clamp((1 / k - 1 / view.k) / (1 / goal.k - 1 / view.k), 0, 1);
    const wx = from[0] + (to[0] - from[0]) * along;
    const wy = from[1] + (to[1] - from[1]) * along;
    this.view = { k, x: mx - wx * k, y: my - wy * k };
    if (Math.abs(this.view.x - goal.x) + Math.abs(this.view.y - goal.y) < 0.4 && Math.abs(k / goal.k - 1) < 0.0015) this.view = { ...goal };
    this.events.onZoom(this.view.k);
    return true;
  }

  private draw(now: number, moved = false, panned = false): void {
    if (this.width === 0) return;
    this.dirty = false;
    const heavy = this.scene.items.length > HEAVY;
    const slide = this.scene.items.length + this.lines.length > SLIDE;
    if (slide && panned && !moved && this.photo) {
      // Slide a picture of the graph while it is dragged or zoomed, and draw it properly once it stops
      const { canvas, view } = this.photo;
      const s = this.view.k / view.k;
      this.ctx.setTransform(1, 0, 0, 1, 0, 0);
      this.ctx.fillStyle = ink(this.colours.canvas);
      this.ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);
      this.ctx.drawImage(canvas, (this.view.x - view.x * s) * this.ratio, (this.view.y - view.y * s) * this.ratio, canvas.width * s, canvas.height * s);
      return;
    }
    const selected = this.focus.selected === null ? -1 : (this.indexOf.get(this.focus.selected) ?? -1);
    this.names = paint(this.ctx, this.ratio, {
      scene: this.scene,
      nodes: this.nodes,
      colours: this.colours,
      view: this.view,
      width: this.width,
      height: this.height,
      x: this.x,
      y: this.y,
      r: this.r,
      a: this.a,
      root: this.root,
      selected,
      marked: this.marked,
      lines: this.lines,
      lit: this.lit,
      linkText: (i) => {
        const l = this.scene.links[i];
        return l.edge >= 0 ? this.events.linkText(this.edges[l.edge]) : "";
      },
      names: this.look.names,
      areas: this.look.areas,
      time: this.look.motion ? now / 1000 : null,
      rough: heavy && moved,
      covered: this.insets.left,
    });
    if (slide && !moved) {
      const canvas = document.createElement("canvas");
      canvas.width = this.canvas.width;
      canvas.height = this.canvas.height;
      canvas.getContext("2d")!.drawImage(this.canvas, 0, 0);
      this.photo = { canvas, view: { ...this.view } };
    }
  }

  // -- for what is laid over the canvas --------------------------------------------------------------------------

  /** Pages in view that are big enough and far enough apart to be buttons, disagreements and the most linked first. */
  targets(limit: number): Target[] {
    const { items } = this.scene;
    const taken: Target[] = [];
    const cells = new Map<string, Target[]>();
    const order = items.map((_, i) => i).filter((i) => {
      const px = this.x[i] * this.view.k + this.view.x;
      const py = this.y[i] * this.view.k + this.view.y;
      return px > 0 && py > 0 && px < this.width && py < this.height;
    });
    const first = (i: number) => (i === this.root ? 2 : this.nodes[items[i].page]?.has_conflict ? 1 : 0);
    order.sort((p, q) => first(q) - first(p) || items[q].r - items[p].r || p - q);
    for (const i of order) {
      if (taken.length >= limit) break;
      const x = this.x[i] * this.view.k + this.view.x;
      const y = this.y[i] * this.view.k + this.view.y;
      const size = Math.max(24, this.r[i] * this.view.k * 2);
      const cx = Math.floor(x / 320);
      const cy = Math.floor(y / 320);
      const near = [-1, 0, 1].flatMap((dx) => [-1, 0, 1].flatMap((dy) => cells.get(`${cx + dx} ${cy + dy}`) ?? []));
      if (near.some((t) => Math.abs(t.x - x) < (t.size + size) / 2 && Math.abs(t.y - y) < (t.size + size) / 2)) continue;
      const target = { id: items[i].id, index: i, x, y, size, tier: this.tiers[i] };
      taken.push(target);
      cells.set(`${cx} ${cy}`, [...(cells.get(`${cx} ${cy}`) ?? []), target]);
    }
    return taken;
  }
}
