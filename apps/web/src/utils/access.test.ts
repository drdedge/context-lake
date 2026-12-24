import { describe, expect, it } from "vitest";
import type { PrincipalMeDTO } from "../types/api";
import { canSuggest, isStewardOf, isViewer } from "./access";

const me = (over: Partial<PrincipalMeDTO>) => ({ access: "member", groups: ["firm-all", "unit:team-b"], viewing: [], ...over }) as PrincipalMeDTO;

describe("who may suggest a change", () => {
  it("never a viewer, and nobody before we know who they are", () => {
    const guest = me({ access: "viewer", groups: ["firm-all"], viewing: ["firm"] });
    expect(isViewer(guest)).toBe(true);
    expect(canSuggest(guest, ["firm-all"])).toBe(false);
    expect(canSuggest(null, ["firm-all"])).toBe(false);
  });

  it("a colleague on their own pages, but not on a team they only view", () => {
    const vic = me({ groups: ["firm-all", "unit:team-b", "unit:team-a"], viewing: ["team-a"] });
    expect(canSuggest(vic, ["unit:team-b"])).toBe(true);
    expect(canSuggest(vic, ["firm-all"])).toBe(true);
    expect(canSuggest(vic, ["unit:team-a"])).toBe(false);
    expect(canSuggest(vic, ["unit:team-a", "unit:team-b"])).toBe(true);
  });
});

describe("whose approval is enough", () => {
  it("the steward of the team that reads the page", () => {
    const steward = me({ steward_units: ["team-b", "firm"] });
    expect(isStewardOf(steward, ["unit:team-b"])).toBe(true);
    expect(isStewardOf(steward, ["firm-all"])).toBe(true);
    expect(isStewardOf(steward, ["unit:team-a"])).toBe(false);
    expect(isStewardOf(me({}), ["unit:team-b"])).toBe(false);
  });
});
