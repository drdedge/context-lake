import { describe, expect, it } from "vitest";
import { normalizeUnits, orderSections, promotionTargets } from "./layers";
import type { LayerSectionDTO, MeUnitDTO } from "../types/api";

const firm: MeUnitDTO = { unit_id: "firm", kind: "firm", name: "Firm", label: null };
const bu: MeUnitDTO = { unit_id: "bu1", kind: "bu", name: "Credit", label: "fund" };
const t1: MeUnitDTO = { unit_id: "t1", kind: "team", name: "Desk A", label: "desk" };
const t2: MeUnitDTO = { unit_id: "t2", kind: "team", name: "Desk B", label: "desk" };

describe("promotionTargets", () => {
  it("returns narrowest team(s)", () => {
    expect(promotionTargets([firm, bu, t1]).map((t) => t.scope_id)).toEqual(["t1"]);
    expect(promotionTargets([firm, bu, t1, t2])).toHaveLength(2);
  });
  it("falls back to bu then firm", () => {
    expect(promotionTargets([firm, bu])[0].scope_type).toBe("bu");
    expect(promotionTargets([firm])[0].scope_type).toBe("firm");
  });
  it("is empty without units", () => {
    expect(promotionTargets(undefined)).toEqual([]);
    expect(promotionTargets([])).toEqual([]);
  });
});

describe("normalizeUnits", () => {
  it("accepts legacy string units", () => {
    expect(normalizeUnits(["x"])[0]).toMatchObject({ unit_id: "x", kind: "team", name: "x" });
  });
});

describe("orderSections", () => {
  it("orders firm, bu, team, user", () => {
    const mk = (scope_type: LayerSectionDTO["scope_type"], scope_id: string): LayerSectionDTO => ({
      scope_type,
      scope_id,
      name: scope_id,
      directives: [],
    });
    const out = orderSections([mk("user", "u"), mk("team", "a"), mk("firm", "f"), mk("team", "b"), mk("bu", "x")]);
    expect(out.map((s) => s.scope_id)).toEqual(["f", "x", "a", "b", "u"]);
  });
});
