import { describe, expect, it } from "vitest";
import type { HierarchiesDTO, HierarchyTopicDTO } from "../types/api";
import { countLabel, flatten, matchedSynonym, matches } from "./hierarchies";

const topic = (id: string, over: Partial<HierarchyTopicDTO> = {}): HierarchyTopicDTO => ({
  id,
  topic_id: `topic:${id}`,
  label: id,
  description: "",
  synonyms: [],
  status: "active",
  from_file: true,
  pages: 0,
  guides: 0,
  children: [],
  ...over,
});

const data: HierarchiesDTO = {
  from_file: true,
  retired: [],
  hierarchies: [
    { id: "topics", label: "Topics", description: "", topics: [topic("credit", { children: [topic("covenants")] })] },
    { id: "regions", label: "Regions", description: "", topics: [topic("europe")] },
  ],
};

describe("hierarchies", () => {
  it("lists every topic in order with its path", () => {
    expect(flatten(data).map((f) => [f.hierarchyId, ...f.path.map((p) => p.id), f.topic.id])).toEqual([
      ["topics", "credit"],
      ["topics", "credit", "covenants"],
      ["regions", "europe"],
    ]);
    expect(flatten(null)).toEqual([]);
  });

  it("finds a topic by a synonym and says which one", () => {
    const t = topic("nav", { label: "NAV & Valuation", synonyms: ["Month-end marks", "Restatements"] });
    expect(matches(t, "marks month")).toBe(true);
    expect(matches(t, "marks restatements")).toBe(false);
    expect(matchedSynonym(t, "restate")).toBe("Restatements");
    expect(matchedSynonym(t, "nav")).toBeNull();
  });

  it("counts pages and guides in words", () => {
    expect(countLabel({ pages: 1, guides: 2 })).toBe("1 page, 2 guides");
    expect(countLabel({ pages: 0 })).toBe("");
  });
});
