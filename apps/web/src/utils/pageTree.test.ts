import { describe, expect, it } from "vitest";
import { buildPageTree, groupKinds, sectionIdForType } from "./pageTree";

const parents = new Map<string, string | null>([
  ["issuer", "organisation"],
  ["special_issuer", "issuer"],
  ["organisation", "party"],
  ["team", "org_unit"],
  ["firm", "org_unit"],
  ["business_unit", "org_unit"],
  ["loop_a", "loop_b"],
  ["loop_b", "loop_a"],
]);
const page = (entity_type: string, display_name: string) => ({
  entity_id: display_name,
  canonical_key: display_name,
  display_name,
  entity_type,
});

describe("page tree", () => {
  it("finds the section through the type tree, however deep", () => {
    expect(sectionIdForType("issuer", parents)).toBe("organisation");
    expect(sectionIdForType("special_issuer", parents)).toBe("organisation");
  });

  it("puts unknown types, and types in a loop, under Other", () => {
    expect(sectionIdForType("mystery", parents)).toBe("other");
    expect(sectionIdForType("loop_a", parents)).toBe("other");
  });

  it("orders teams from the firm down and other pages A to Z, leaving out empty sections", () => {
    const tree = buildPageTree(
      [page("issuer", "Verve"), page("team", "Alpha team"), page("issuer", "Apex"), page("firm", "Meridian"), page("business_unit", "Credit")],
      parents,
    );
    expect(tree.map((s) => s.title)).toEqual(["Organisation", "Companies and clients"]);
    expect(tree[0].pages.map((p) => p.display_name)).toEqual(["Meridian", "Credit", "Alpha team"]);
    expect(tree[1].pages.map((p) => p.display_name)).toEqual(["Apex", "Verve"]);
  });
});

describe("groupKinds", () => {
  it("puts kinds under the tree's headings and never drops one", () => {
    expect(groupKinds(["place", "issuer", "organisation"], parents)).toEqual([
      { id: "organisation", title: "Companies and clients", kinds: ["issuer", "organisation"] },
      { id: "other", title: "Other", kinds: ["place"] },
    ]);
    expect(groupKinds(["issuer"], new Map()).flatMap((g) => g.kinds)).toEqual(["issuer"]);
  });
});
