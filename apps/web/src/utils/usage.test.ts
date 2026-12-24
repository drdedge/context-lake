import { describe, expect, it } from "vitest";
import type { UsagePageDTO } from "../types/api";
import { coverage, daysCounted, whyHardToFind } from "./usage";

describe("usage words", () => {
  it("counts the whole days so far", () => {
    const now = new Date("2026-12-23T09:00:00Z");
    expect(daysCounted(null, now)).toBe(0);
    expect(daysCounted("2026-12-22", now)).toBe(1);
    expect(daysCounted("2026-12-09", now)).toBe(14);
  });

  it("says why a page is hard to find", () => {
    expect(whyHardToFind({ why: "passed_over", seen: 1 } as UsagePageDTO)).toContain("Came up in 1 search but");
    expect(whyHardToFind({ why: "passed_over", seen: 4 } as UsagePageDTO)).toContain("4 searches");
    expect(whyHardToFind({ why: "no_way_in", seen: 0 } as UsagePageDTO)).toContain("Not filed");
  });

  it("tells the public side nothing about the other side", () => {
    expect(coverage("public_side")).not.toContain("private");
  });
});
