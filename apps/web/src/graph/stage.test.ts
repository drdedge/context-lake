import { describe, expect, it } from "vitest";
import type { SceneLink } from "./arrange";
import { stepsFrom, zoomLevel } from "./stage";

const line = (source: number, target: number, both = false): SceneLink => ({ source, target, both, count: 1, main: true, conflict: false, edge: 0 });

describe("what stands out around a page", () => {
  const links = [line(0, 1), line(1, 2), line(2, 3), line(4, 0)];

  it("follows links one way or both, two steps at most", () => {
    expect([...stepsFrom(0, links, "out")]).toEqual([[0, 0], [1, 1], [2, 2]]);
    expect([...stepsFrom(0, links, "in")]).toEqual([[0, 0], [4, 1]]);
    expect(new Map(stepsFrom(0, links, "both"))).toEqual(new Map([[0, 0], [1, 1], [4, 1], [2, 2]]));
  });

  it("follows a line that stands for links both ways in either direction", () => {
    expect(stepsFrom(1, [line(0, 1, true)], "out").get(0)).toBe(1);
    expect(stepsFrom(0, [line(0, 1, true)], "in").get(1)).toBe(1);
  });
});

it("names the zoom levels", () => {
  expect([0.4, 0.85, 1.25].map(zoomLevel)).toEqual(["cluster", "entity", "detail"]);
});
