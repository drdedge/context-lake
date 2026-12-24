import { describe, expect, it } from "vitest";
import type { WikiSectionDTO } from "../types/api";
import { readContents } from "./contents";
import { buildLinkIndex, guideHref, pageHref, topicHref } from "./wikiLinks";

const index = buildLinkIndex(
  [
    { canonical_key: "unit:bu-credit", display_name: "Credit" },
    { canonical_key: "veh:a", display_name: "Alpha: Offshore" },
  ],
  [{ slug: "fees", pref_label: "Fees & Terms" }],
);
const section = (...statements: Array<[text: string, link: string | null]>) =>
  ({ id: "x", title: "X", kind: "contents", text: null, mermaid: null, statements: statements.map(([text, link]) => ({ text, link, cites: [], status: null })) }) as WikiSectionDTO;

describe("contents lists", () => {
  it("links pages and topics by their titles and hides the bracketed id", () => {
    const { entries } = readContents(
      section(["[[unit:bu-credit]] Credit: Business unit: Credit", "unit:bu-credit"], ["[[topic:fees]] Fees & Terms: 1 page", "topic:fees"], ["[[veh:a]] Alpha: Offshore: Cayman feeder", "veh:a"]),
      index,
    );
    expect(entries).toEqual([
      { title: "Credit", about: "Business unit", href: pageHref("unit:bu-credit") },
      { title: "Fees & Terms", about: "1 page", href: topicHref("fees") },
      { title: "Alpha: Offshore", about: "Cayman feeder", href: pageHref("veh:a") },
    ]);
  });

  it("links guides, and counts what was left out instead of quoting the assistant's wording", () => {
    const list = readContents(section(["[[kf:nav]] Guidance: Live NAV: data access guidance", "kf:nav"], ['12 more: read_wiki_structure(topic="fees")', null]), index);
    expect(list).toEqual({ entries: [{ title: "Guidance: Live NAV", about: "Data access guidance", href: null }], more: 12 });
    const guides = readContents({ ...section(["[[kf:nav]] Guidance: Live NAV: data access guidance", "kf:nav"]), id: "guides" }, index);
    expect(guides.entries).toEqual([{ title: "Guidance: Live NAV", about: "", href: guideHref("kf:nav") }]);
  });
});
