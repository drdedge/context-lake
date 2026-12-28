import { describe, expect, it } from "vitest";
import type { WikiStatementDTO } from "../types/api";
import { datedRows, relatedRows } from "./related";
import { buildLinkIndex } from "./wikiLinks";

const index = buildLinkIndex(
  [
    { canonical_key: "veh:birch", display_name: "Birch Fund LP" },
    { canonical_key: "cls:birch-a", display_name: "Birch Fund LP — Class A" },
    { canonical_key: "commit:oak", display_name: "Oak — $10M Birch Fund LP Commitment" },
  ],
  [],
);
const st = (text: string): WikiStatementDTO => ({ text, cites: [1], status: "approved_fact", link: null });

describe("relatedRows", () => {
  it("names the other page and keeps which way the relation runs", () => {
    const rows = relatedRows([st("Share class Birch Fund LP — Class A"), st("Oak — $10M Birch Fund LP Commitment committed to vehicle Birch Fund LP")], "veh:birch", index);
    expect(rows?.map((r) => [r.target.key, r.relation, r.direction])).toEqual([
      ["cls:birch-a", "share class", "out"],
      ["commit:oak", "committed to vehicle", "in"],
    ]);
  });

  it("gives up when a sentence names no known page, so nothing is lost", () => {
    expect(relatedRows([st("Share class Birch Fund LP — Class A"), st("Advised by someone unknown")], "veh:birch", index)).toBeNull();
  });
});

describe("datedRows", () => {
  it("splits the day from the words", () => {
    expect(datedRows([st("2026-03-14: Admin code recorded as B: 2")])?.[0]).toMatchObject({ day: "2026-03-14", text: "Admin code recorded as B: 2" });
    expect(datedRows([st("Recorded last year")])).toBeNull();
  });
});
