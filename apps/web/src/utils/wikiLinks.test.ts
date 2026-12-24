import { describe, expect, it } from "vitest";
import {
  buildLinkIndex,
  extractLinkKeys,
  pageHref,
  parseHash,
  plainText,
  routeHref,
  targetHref,
  tokenize,
} from "./wikiLinks";

const index = buildLinkIndex(
  [
    { entity_id: "ent:1", canonical_key: "org:acme", display_name: "Acme Holdings" },
    { entity_id: "ent:2", canonical_key: "unit:team-a", display_name: "Team A" },
  ],
  [{ slug: "pricing", pref_label: "Pricing" }],
);

describe("tokenize", () => {
  it("renders [[key]] and [[key|label]] as links", () => {
    const segs = tokenize("See [[org:acme]] and [[unit:team-a|the team]].", index, { autoLink: false });
    expect(segs).toEqual([
      { type: "text", text: "See " },
      { type: "link", target: { kind: "entity", key: "org:acme", title: "Acme Holdings" }, label: "Acme Holdings" },
      { type: "text", text: " and " },
      { type: "link", target: { kind: "entity", key: "unit:team-a", title: "Team A" }, label: "the team" },
      { type: "text", text: "." },
    ]);
  });

  it("marks unresolved links as missing and keeps the label", () => {
    const segs = tokenize("Owned by [[org:ghost|Ghost Co]] and [[org:nobody]]", index, { autoLink: false });
    expect(segs.filter((s) => s.type === "missing")).toEqual([
      { type: "missing", key: "org:ghost", label: "Ghost Co" },
      { type: "missing", key: "org:nobody", label: "org:nobody" },
    ]);
  });

  it("resolves topic links by slug and topic: prefix", () => {
    const segs = tokenize("[[topic:pricing]] [[pricing|rates]]", index, { autoLink: false });
    const links = segs.filter((s) => s.type === "link");
    expect(links).toHaveLength(2);
    expect(links[1]).toMatchObject({ label: "rates", target: { kind: "topic", key: "pricing" } });
  });

  it("keeps numbered citations separate from links", () => {
    const segs = tokenize("Renews yearly [1, 2] per [[org:acme]]", index, { autoLink: false });
    expect(segs.some((s) => s.type === "cite" && s.nums.join() === "1,2")).toBe(true);
    expect(segs.some((s) => s.type === "link")).toBe(true);
  });

  it("does not link a short title that is only part of a longer name", () => {
    const idx = buildLinkIndex(
      [
        { canonical_key: "unit:credit", display_name: "Credit" },
        { canonical_key: "veh:alpha", display_name: "Alpha Credit Offshore LP" },
      ],
      [],
    );
    const labels = (text: string, selfKey?: string) =>
      tokenize(text, idx, { selfKey }).flatMap((s) => (s.type === "link" ? [s.label] : []));
    expect(labels("Alpha Credit Offshore LP pays quarterly", "veh:alpha")).toEqual([]);
    expect(labels("Formerly Opportunistic Credit Fund")).toEqual([]);
    expect(labels("Credit & Multi-Strategy")).toEqual([]);
    expect(labels("owned by Credit since 2024")).toEqual(["Credit"]);
  });

  it("strips markup for one-line summaries", () => {
    expect(plainText("See [[org:acme|Acme]] and [[org:b]] [1, 2].")).toBe("See Acme and org:b.");
  });

  it("auto-links known page titles in plain text, but not the current page", () => {
    const segs = tokenize("Acme Holdings reports to Team A under Pricing rules", index, {
      selfKey: "org:acme",
    });
    const linked = segs.filter((s) => s.type === "link").map((s) => (s.type === "link" ? s.label : ""));
    expect(linked).toEqual(["Team A", "Pricing"]);
  });

  it("does not link inside larger words", () => {
    const segs = tokenize("Repricing is not Pricing", index);
    expect(segs.filter((s) => s.type === "link")).toHaveLength(1);
  });
});

describe("extractLinkKeys", () => {
  it("lists explicit link keys only", () => {
    expect(extractLinkKeys("a [[x:1]] b [[y:2|Why]] [3]")).toEqual(["x:1", "y:2"]);
  });
});

describe("routes", () => {
  it("round-trips page and topic hashes, including keys with colons and slashes", () => {
    const key = "unit:fund/eu";
    expect(parseHash(pageHref(key))).toEqual({ name: "page", key });
    expect(parseHash(routeHref({ name: "topic", slug: "pricing" }))).toEqual({ name: "topic", slug: "pricing" });
    expect(parseHash(targetHref({ kind: "topic", key: "pricing", title: "Pricing" }))).toEqual({
      name: "topic",
      slug: "pricing",
    });
  });

  it("falls back to home and parses top-level views", () => {
    expect(parseHash("")).toEqual({ name: "home" });
    expect(parseHash("#/nonsense")).toEqual({ name: "home" });
    expect(parseHash("#/inbox")).toEqual({ name: "inbox" });
    expect(parseHash("#/topics")).toEqual({ name: "topics" });
  });

  it("parses the links the backend emits (base path, unescaped colons, inbox items)", () => {
    // context_core/links.py: {ECL_PUBLIC_URL}{ECL_BASE_PATH}/#/page/<key> with ':' left as is
    expect(parseHash("#/page/unit:team-clo-analytics")).toEqual({ name: "page", key: "unit:team-clo-analytics" });
    expect(parseHash("#/inbox/cs-0123456789ab")).toEqual({ name: "inbox", item: "cs-0123456789ab" });
    expect(parseHash(routeHref({ name: "inbox", item: "sug-01" }))).toEqual({ name: "inbox", item: "sug-01" });
    expect(parseHash("#/context")).toEqual({ name: "context" });
  });
});
