import { describe, expect, it } from "vitest";
import { changeSourceLabel, formatAmount, formatDay, humanize, humanizeInline, initials, statusLabel, statusTone, typeLabel, withAcronyms } from "./labels";

describe("plain-English labels", () => {
  it("turns system keys into words", () => {
    expect(humanize("has_admin_code")).toBe("Admin code");
    expect(typeLabel("legal_vehicle")).toBe("Fund vehicle");
    expect(typeLabel("share_class")).toBe("Share class");
    expect(changeSourceLabel("harness")).toBe("through an assistant");
  });

  it("keeps finance shorthand in capitals, in labels and in sentences", () => {
    expect(humanize("management_ebitda_guidance_fy26")).toBe("Management EBITDA guidance FY26");
    expect(humanizeInline("has_nav_date")).toBe("NAV date");
    expect(humanizeInline("navigation")).toBe("navigation");
    expect(withAcronyms("[[sop:nav-check|Monthly nav check]], nav-packs@meridian.local")).toBe("[[sop:nav-check|Monthly NAV check]], nav-packs@meridian.local");
  });

  it("groups digits in amounts but leaves codes alone", () => {
    expect(formatAmount("415000000", "usd")).toBe("415,000,000 USD");
    expect(formatAmount("7.125", "pct")).toBe("7.125%");
    expect(formatAmount("ADM-904")).toBe("ADM-904");
  });

  it("names every status without underscores, and never paints an unknown one as approved", () => {
    expect(statusLabel("unverified_observation")).toBe("Not verified");
    expect(statusLabel("something_new")).toBe("Something new");
    expect(statusTone("something_new")).toBe("warn");
    expect(statusTone("disputed")).toBe("bad");
  });

  it("formats days and initials", () => {
    expect(formatDay("2026-03-14T16:45:00Z")).toBe("14 Mar 2026");
    expect(formatDay(null)).toBe("");
    expect(initials("Marcus Vance (PM — Credit)")).toBe("MV");
    expect(initials("")).toBe("?");
  });
});
