import { describe, expect, it } from "vitest";
import type { ProposalItemDTO } from "../types/api";
import { parseHash, proposalHref, routeHref } from "../utils/wikiLinks";
import { closedLine, decisionsFor, resultLabel, whatNext } from "./ProposalView";

const item = (key: string, more: Partial<ProposalItemDTO> = {}): ProposalItemDTO => ({ key, kind: "note", to: "personal", status: "ready", title: key, text: "Words", ...more });

describe("decisionsFor", () => {
  it("decides every open item and sends only the words that changed", () => {
    const items = [item("a"), item("b"), item("c"), item("d", { status: "refused" })];
    const edits = { a: { text: "Words", title: "New title" }, b: { text: "Edited, then left out" } };
    expect(decisionsFor(items, new Set(["a", "c"]), edits)).toEqual([
      { key: "a", include: true, title: "New title" },
      { key: "b", include: false },
      { key: "c", include: true },
    ]);
  });

  it("sends the fields of a record only when one changed", () => {
    const items = [item("r", { kind: "sop", is_record: true, fields: { summary: "Old", exceptions: ["One"] } })];
    expect(decisionsFor(items, new Set(["r"]), { r: { fields: { summary: "Old", exceptions: ["One"] } } })).toEqual([{ key: "r", include: true }]);
    const fields = { summary: "New", exceptions: ["One"] };
    expect(decisionsFor(items, new Set(["r"]), { r: { fields } })).toEqual([{ key: "r", include: true, fields }]);
  });
});

describe("reading a proposal", () => {
  it("says who decides before it says who reads", () => {
    expect(whatNext({ personal: false, readers: "Credit Research", next_step: "Then waits for a steward of Credit Research" })).toBe(
      "A steward of Credit Research decides first. Credit Research can read it after that.",
    );
    expect(whatNext({ personal: true, readers: "Only you", next_step: "Saved as soon as you approve" })).toBe("Only you can read it. Saved as soon as you approve.");
    expect(whatNext({ personal: false, readers: "everyone in the firm", next_step: "Saved as soon as you approve" })).toBe(
      "Read by everyone in the firm. Saved as soon as you approve.",
    );
  });

  it("says plainly what became of each item", () => {
    expect(resultLabel("waiting_for_steward").text).toBe("Waiting for a steward");
    expect(resultLabel("declined").text).toBe("Left out");
  });

  it("has an address that survives a round trip, and falls back to the inbox", () => {
    expect(parseHash(proposalHref("prop-1"))).toEqual({ name: "proposal", id: "prop-1" });
    expect(routeHref({ name: "proposal", id: "prop-1" })).toBe("#/proposal/prop-1");
    expect(parseHash("#/proposal")).toEqual({ name: "inbox" });
  });
});

describe("a proposal that is no longer open", () => {
  it("is called decided only when the person decided it", () => {
    expect(closedLine("decided")).toBe("You have decided.");
    for (const status of ["saving", "withdrawn", "replaced", "expired"]) expect(closedLine(status)).not.toMatch(/^You have decided/);
    expect(resultLabel("saving").text).toBe("Being saved");
  });
});
