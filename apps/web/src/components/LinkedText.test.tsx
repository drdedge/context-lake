import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { LinkIndexContext, LinkedText } from "./LinkedText";
import { groupBacklinks } from "./WikiPage";
import { acceptNotice, corroborationText } from "./InboxView";
import { buildLinkIndex } from "../utils/wikiLinks";

const index = buildLinkIndex(
  [
    { entity_id: "ent:1", canonical_key: "org:acme", display_name: "Acme Holdings" },
    { entity_id: "ent:2", canonical_key: "unit:team-a", display_name: "Team A" },
  ],
  [{ slug: "pricing", pref_label: "Pricing" }],
);

function html(text: string, selfKey?: string): string {
  return renderToStaticMarkup(
    <LinkIndexContext.Provider value={index}>
      <LinkedText text={text} selfKey={selfKey} />
    </LinkIndexContext.Provider>,
  );
}

describe("LinkedText", () => {
  it("renders [[key|label]] as an anchor to the page route", () => {
    const out = html("Owned by [[unit:team-a|our team]].");
    expect(out).toContain('href="#/page/unit%3Ateam-a"');
    expect(out).toContain(">our team</a>");
  });

  it("links topics to the topic route", () => {
    expect(html("See [[topic:pricing]]")).toContain('href="#/topic/pricing"');
  });

  it("styles unresolved links as missing instead of linking them", () => {
    const out = html("Waiting on [[org:ghost|Ghost Co]]");
    expect(out).toContain('data-testid="wiki-link-missing"');
    expect(out).not.toContain("<a ");
  });

  it("auto-links page titles but not the page's own title", () => {
    const out = html("Acme Holdings follows Pricing rules", "org:acme");
    expect(out).toContain('href="#/topic/pricing"');
    expect(out).not.toContain("org%3Aacme");
  });
});

describe("backlinks", () => {
  it("groups several claims from one page into a single line", () => {
    const groups = groupBacklinks([
      { entity_id: "e1", canonical_key: "org:acme", display_name: "Acme Holdings", entity_type: "organisation", predicate: "owns" },
      { entity_id: "e1", canonical_key: "org:acme", display_name: "Acme Holdings", entity_type: "organisation", predicate: "owns" },
      { entity_id: "e1", canonical_key: "org:acme", display_name: "Acme Holdings", entity_type: "organisation", predicate: "funds" },
      { entity_id: "e2", canonical_key: "unit:team-a", display_name: "Team A", entity_type: "team" },
    ]);
    expect(groups).toHaveLength(2);
    expect(groups[0].predicates).toEqual(["owns", "funds"]);
  });
});

describe("corroborationText", () => {
  it("shows counts only", () => {
    // the backend sends the count as a reason code (curation.py promote_corroborated)
    expect(corroborationText({ reason_codes: ["corroborated", "corroborators:3"] })).toBe("3 teammates hold a similar note");
    expect(corroborationText({ reason_codes: ["corroborators:1"] })).toBe("1 teammate holds a similar note");
    expect(corroborationText({ reason_codes: ["durable"] })).toBeNull();
    expect(corroborationText({})).toBeNull();
  });

  it("describes what accepting did", () => {
    expect(acceptNotice({ outcome: "auto_merged" })).toMatch(/merged/);
    expect(acceptNotice({ outcome: "awaiting" })).toMatch(/stewards/);
    expect(acceptNotice(undefined)).toBe("Suggestion accepted");
  });
});
