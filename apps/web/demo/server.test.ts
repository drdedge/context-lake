import { existsSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { RecordFields } from "../src/utils/records";
import { DemoServer, movingFigure, OWEN, PRIYA, recordSections, type DemoData } from "./server";

const REFUSED = "This holds a figure that keeps changing (AUM), and the wiki does not keep those. Point to the source instead: Month-end administrator pack (src:month-end-pack)";

describe("movingFigure", () => {
  it("refuses figures that move and lets everything else through", () => {
    expect(movingFigure("Fund AUM is $2.4bn", REFUSED)).toBe(REFUSED);
    expect(movingFigure("Net IRR was 9.1% last quarter", REFUSED)).toContain("(IRR)");
    for (const fine of ["Take AUM from the pack, final by day 8", "Performance pack goes out within 5 days", "Management fee is 1.25%"]) expect(movingFigure(fine, REFUSED)).toBeNull();
  });
});

const file = new URL("./public/data.json", import.meta.url);
// The recording is made by build_data.py and not kept in the repository
describe.runIf(existsSync(file))("the demo's stand-in server", () => {
  const text = existsSync(file) ? readFileSync(file, "utf8") : "";
  const page = "src:attribution-report";
  const usedBy = (s: DemoServer) => JSON.stringify(s.answer("GET", `/api/v1/wiki/pages/${encodeURIComponent(page)}`).body);

  it("builds a record's page as the real server does", () => {
    const s = new DemoServer(text);
    const { items } = s.answer("GET", "/api/v1/entities?limit=500").body;
    const titles = new Map(items.map((e: { canonical_key: string; display_name: string }) => [e.display_name, e.canonical_key]));
    const link = (v: unknown) => {
      const ref = v as { ref?: string; name?: string } | string;
      if (typeof ref === "string") return ref;
      const key = ref.ref ?? titles.get(ref.name!);
      return key ? `[[${key}|${ref.name}]]` : ref.name!;
    };
    let compared = 0;
    for (const { canonical_key } of items) {
      const record = s.answer("GET", `/api/v1/entities/${encodeURIComponent(canonical_key)}`).body.entity.attributes?.record as RecordFields | undefined;
      if (!record) continue;
      const real = s.answer("GET", `/api/v1/wiki/pages/${encodeURIComponent(canonical_key)}`).body.page.sections;
      for (const mine of recordSections(record, link)) {
        const theirs = real.find((x: { title: string }) => x.title === mine.title);
        expect(theirs, `${canonical_key} ${mine.title}`).toBeTruthy();
        expect([theirs.id, theirs.kind, theirs.statements.map((x: { text: string }) => x.text)]).toEqual([mine.id, mine.kind, mine.statements.map((x) => x.text)]);
        compared++;
      }
    }
    expect(compared).toBeGreaterThan(20);
  });

  it("puts an assistant's proposal in the wiki only after the person and the steward approve", () => {
    const s = new DemoServer(text);
    const url = `/api/v1/proposals/${s.proposalId}`;
    const asked = s.answer("GET", url).body;
    const notes = () => s.answer("GET", "/api/v1/memory/notes").body.items.length;
    const had = notes();
    const items = asked.items.map((i: { key: string }) => ({ key: i.key, include: i.key !== "deadlines" }));
    s.user = OWEN;
    expect(s.answer("GET", url).status).toBe(404);
    s.user = PRIYA;
    const done = s.answer("POST", `${url}/approve`, { version: asked.version, items }).body;
    expect(done.items.map((i: { status: string }) => i.status).sort()).toEqual(["declined", "saved", "waiting_for_steward", "waiting_for_steward"]);
    expect(notes()).toBe(had + 1);
    expect(s.answer("POST", `${url}/approve`, { items }).status).toBe(409);
    expect(usedBy(s)).not.toContain("Check attribution before the letter");
    const id = done.items.find((i: { key: string }) => i.key === "attribution-check").change_set_id;
    expect(s.answer("POST", `/api/v1/change-sets/${id}/approve`).status).toBe(403);
    s.user = OWEN;
    expect(s.answer("GET", "/api/v1/curation/inbox?role=steward").body.awaiting_approval).toHaveLength(3);
    expect(s.answer("POST", `/api/v1/change-sets/${id}/approve`).status).toBe(200);
    s.user = PRIYA;
    expect(usedBy(s)).toContain("Check attribution before the letter");
    expect(s.answer("GET", url).body.items.find((i: { key: string }) => i.key === "attribution-check").status).toBe("saved");
  });

  it("puts a page someone asked for in the steward's inbox until it is closed", () => {
    const s = new DemoServer(text);
    const waiting = () => s.answer("GET", "/api/v1/inbox").body.items.filter((c: { predicate: string }) => c.predicate === "page_request");
    const ask = (words: string, unit_id = "team-client-reporting") => s.answer("POST", "/api/v1/page-requests", { words, unit_id }).status;
    expect(ask("How we onboard a new consultant")).toBe(201);
    expect(ask("how we onboard a new consultant")).toBe(201); // the same request again changes nothing
    expect(ask("Fund AUM is $2.4bn")).toBe(422);
    expect(ask("Credit memos", "team-credit-research")).toBe(403);
    const [asked, ...rest] = waiting();
    expect(rest).toEqual([]);
    expect(s.answer("POST", `/api/v1/inbox/${asked.claim_id}/reject`).status).toBe(403);
    s.user = OWEN;
    expect(waiting()[0].object_value).toBe("How we onboard a new consultant");
    expect(s.answer("POST", `/api/v1/inbox/${asked.claim_id}/reject`).status).toBe(200);
    expect(waiting()).toEqual([]);
  });

  it("holds only invented names and no address outside the invented firm", () => {
    const { bodies } = JSON.parse(text) as DemoData;
    const all = JSON.stringify(bodies);
    expect(all).not.toMatch(/Northern Trust|Wexcombe|Bloomberg|Tickmark|Citco|Ostrand|David Chen/i);
    expect((all.match(/[\w.+-]+@[\w.-]+/g) ?? []).filter((a) => !a.endsWith("tidewell.example"))).toEqual([]);
  });
});
