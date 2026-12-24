import { describe, expect, it } from "vitest";
import type { GraphEdgeDTO, GraphNodeDTO } from "../types/api";
import { Arranger, KEY_PAGES, MAX_GROUPS, bestGrouping, type ArrangeInput, type ArrangeSettings, type GroupTopic, type Scene } from "./arrange";

const page = (id: string, topics: string[] = [], more: Partial<GraphNodeDTO> = {}): GraphNodeDTO => ({
  id,
  canonical_key: `key:${id}`,
  label: `Page ${id}`,
  entity_type: "issuer",
  wall_side: "public_side",
  degree_in: 0,
  degree_out: 0,
  is_orphan: false,
  has_conflict: false,
  open_conflict_count: 0,
  topics,
  ...more,
});
const link = (source: string, target: string, has_conflict = false): GraphEdgeDTO => ({ id: `${source}>${target}`, source, target, predicate: "uses", label: "uses", has_conflict });
const topic = (slug: string, parent: string | null = null, hierarchy = "topics"): GroupTopic => ({ id: `topic:${slug}`, slug, label: slug.toUpperCase(), parent: parent && `topic:${parent}`, hierarchy });
const settings = (more: Partial<ArrangeSettings> = {}): ArrangeSettings => ({
  groupBy: "links", detail: "all", overrides: {}, hidden: [], show: [], spacing: 1, pinnedPages: {}, pinnedGroups: {}, ...more,
});

/** Three stars of twelve pages, each around its first page, joined in a row; and two pages with no links. */
function stars(): ArrangeInput {
  const nodes: GraphNodeDTO[] = [];
  const edges: GraphEdgeDTO[] = [];
  for (const s of ["a", "b", "c"]) {
    for (let i = 0; i < 12; i++) {
      nodes.push(page(`${s}${i}`, [s]));
      if (i) edges.push(link(`${s}${i}`, `${s}0`));
    }
  }
  edges.push(link("a0", "b0"), link("b0", "c0"));
  nodes.push(page("x", [], { is_orphan: true }), page("y", [], { is_orphan: true }));
  return { nodes, edges, topics: [topic("a"), topic("b"), topic("c")] };
}

const groupOf = (scene: Scene, id: string) => scene.groups[scene.items.find((i) => i.id === id)!.group];
const pages = (scene: Scene) => scene.items.filter((i) => i.page >= 0);

describe("grouping", () => {
  it("finds pages that link to each other, and names each group after its most linked page", () => {
    const scene = new Arranger(stars()).scene(settings());
    expect(scene.groups.map((g) => [g.label, g.count])).toEqual([["Page a0", 12], ["Page b0", 12], ["Page c0", 12], ["No links", 2]]);
    expect(groupOf(scene, "b7").label).toBe("Page b0");
  });

  it("uses the topic hierarchy when it files most pages, and links when it does not", () => {
    const input = stars();
    expect(bestGrouping(input)).toBe("topics");
    expect(bestGrouping({ ...input, nodes: input.nodes.map((n) => ({ ...n, topics: [] })) })).toBe("links");
    const scene = new Arranger(input).scene(settings({ groupBy: "topics" }));
    expect(scene.groups.map((g) => g.label)).toEqual(["A", "B", "C", "No topic yet"]);
  });

  it("keeps each hierarchy apart and rolls small topics up to their parent", () => {
    const topics = [topic("money"), topic("fees", "money"), topic("cash", "money"), topic("people"), topic("rules"), topic("europe", null, "regions")];
    const nodes = [page("1", ["fees", "europe"]), page("2", ["cash"]), page("3", ["people"]), page("4", ["rules"])];
    const arranger = new Arranger({ nodes, edges: [], topics });
    expect(arranger.scene(settings({ groupBy: "topics" })).groups.map((g) => [g.label, g.count])).toEqual([["MONEY", 2], ["PEOPLE", 1], ["RULES", 1]]);
    expect(arranger.scene(settings({ groupBy: "regions" })).groups.map((g) => [g.label, g.count])).toEqual([["EUROPE", 1], ["No topic yet", 3]]);
  });

  it("survives a topic that is its own ancestor", () => {
    const loop = [{ ...topic("p"), parent: "topic:q" }, { ...topic("q"), parent: "topic:p" }];
    expect(new Arranger({ nodes: [page("1", ["p"])], edges: [], topics: loop }).scene(settings({ groupBy: "topics" })).pages).toBe(1);
  });

  it("joins the smallest groups once there are too many to read, without losing a page", () => {
    const nodes = Array.from({ length: 200 }, (_, i) => page(`p${i}`, i < 190 ? [`t${i % 70}`] : []));
    const topics = Array.from({ length: 70 }, (_, i) => topic(`t${i}`));
    const scene = new Arranger({ nodes, edges: [], topics }).scene(settings({ groupBy: "topics" }));
    expect(scene.groups).toHaveLength(MAX_GROUPS);
    expect(scene.groups.slice(-2).map((g) => g.label)).toEqual(["32 smaller groups", "No topic yet"]);
    expect(scene.groups.reduce((sum, g) => sum + g.count, 0)).toBe(200);
    expect(pages(scene)).toHaveLength(200);
  });

  it("keeps a group's colour when other pages are filtered away", () => {
    const arranger = new Arranger(stars());
    const before = arranger.scene(settings()).groups.find((g) => g.label === "Page c0")!.colour;
    const after = arranger.scene(settings({ hidden: Array.from({ length: 12 }, (_, i) => `a${i}`) }));
    expect(after.groups.map((g) => g.label)).not.toContain("Page a0");
    expect(after.groups.find((g) => g.label === "Page c0")!.colour).toBe(before);
  });
});

describe("level of detail", () => {
  it("shows every page and every link when asked", () => {
    const input = stars();
    const scene = new Arranger(input).scene(settings());
    expect(pages(scene)).toHaveLength(input.nodes.length);
    expect(scene.links.reduce((sum, l) => sum + l.count, 0)).toBe(input.edges.length);
  });

  it("folds the rest of each group into a bubble that keeps its links", () => {
    const input = stars();
    const scene = new Arranger(input).scene(settings({ detail: "key" }));
    const a = scene.items.filter((i) => scene.groups[i.group].label === "Page a0");
    expect(a.filter((i) => i.page >= 0)).toHaveLength(KEY_PAGES);
    expect(a.some((i) => i.id === "a0")).toBe(true);
    expect(a.find((i) => i.page < 0)!.count).toBe(12 - KEY_PAGES);
    // Only links between two folded pages of one group disappear, and these stars have none
    expect(scene.links.reduce((sum, l) => sum + l.count, 0)).toBe(input.edges.length);
  });

  it("shows one bubble per group, and opens one group by itself", () => {
    const arranger = new Arranger(stars());
    const closed = arranger.scene(settings({ detail: "groups" }));
    expect(closed.items.map((i) => i.count)).toEqual([12, 12, 12, 2]);
    expect(closed.links).toHaveLength(2);
    const open = arranger.scene(settings({ detail: "groups", overrides: { "around:b0": "all" } }));
    expect(pages(open)).toHaveLength(12);
    expect(open.groups.map((g) => g.shown)).toEqual([0, 12, 0, 0]);
  });

  it("brings a page out of its bubble when it is asked for, but never one that is hidden", () => {
    const scene = new Arranger(stars()).scene(settings({ detail: "groups", show: ["c5", "a3"], hidden: ["a3"] }));
    expect(pages(scene).map((i) => i.id)).toEqual(["c5"]);
    expect(scene.pages).toBe(37);
  });

  it("marks few links as main, yet enough to hold every linked page together", () => {
    const input = stars();
    for (let i = 1; i < 11; i++) input.edges.push(link(`a${i}`, `a${i + 1}`));
    const scene = new Arranger(input).scene(settings());
    const main = scene.links.filter((l) => l.main);
    expect(main).toHaveLength(35); // a tree over 36 linked pages
    expect(main.length).toBeLessThan(scene.links.length);
  });

  it("draws one line for links both ways and drops a page's link to itself", () => {
    const input = { nodes: [page("1"), page("2")], edges: [link("1", "2"), link("2", "1", true), link("1", "1")], topics: [] };
    const { links } = new Arranger(input).scene(settings());
    expect(links).toHaveLength(1);
    expect(links[0]).toMatchObject({ count: 2, both: true, conflict: false, edge: -1 });
  });
});

describe("places", () => {
  it("puts everything in the same place every time, whatever order the pages arrive in", () => {
    const input = stars();
    const spots = (i: ArrangeInput) => new Map(new Arranger(i).scene(settings({ detail: "key" })).items.map((item) => [item.id, [item.x, item.y]]));
    expect(spots(input)).toEqual(spots(input));
    const shuffled = spots({ ...input, nodes: [...input.nodes].reverse() });
    expect(shuffled).toEqual(spots(input));
  });

  it("never lets groups or pages overlap, at any level of detail", () => {
    const input = stars();
    for (const detail of ["groups", "key", "all"] as const) {
      const { groups, items } = new Arranger(input).scene(settings({ detail }));
      const clash = (a: { x: number; y: number; r: number }, b: { x: number; y: number; r: number }) => Math.hypot(a.x - b.x, a.y - b.y) < a.r + b.r;
      expect(groups.flatMap((a, i) => groups.slice(i + 1).filter((b) => clash(a, b)))).toEqual([]);
      expect(items.flatMap((a, i) => items.slice(i + 1).filter((b) => clash(a, b)))).toEqual([]);
    }
  });

  it("sets pages with no links outside the linked ones", () => {
    const input = stars();
    input.nodes.push(page("lone", ["a"], { is_orphan: true }));
    const scene = new Arranger(input).scene(settings({ groupBy: "topics" }));
    const group = groupOf(scene, "lone");
    const away = (id: string) => {
      const item = scene.items.find((i) => i.id === id)!;
      return Math.hypot(item.x - group.x, item.y - group.y);
    };
    expect(away("lone")).toBeGreaterThan(Math.max(...Array.from({ length: 12 }, (_, i) => away(`a${i}`))));
  });

  it("keeps moved pages beside their group and moved groups where they were put", () => {
    const scene = new Arranger(stars()).scene(settings({ pinnedPages: { a4: { x: 90, y: -40 } }, pinnedGroups: { "around:a0": { x: 500, y: 300 } } }));
    expect(groupOf(scene, "a4")).toMatchObject({ x: 500, y: 300 });
    expect(scene.items.find((i) => i.id === "a4")).toMatchObject({ x: 590, y: 260, pinned: true });
  });

  it("gives an empty picture for an empty lake", () => {
    expect(new Arranger({ nodes: [], edges: [], topics: [] }).scene(settings())).toEqual({ groups: [], items: [], links: [], pages: 0 });
  });
});
